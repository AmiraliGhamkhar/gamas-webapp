"""Speech-to-text provider selection, adapters and status (mocked HTTP only).

The Deepgram and Speechmatics request shapes asserted here follow the
providers' current public references:

* Deepgram pre-recorded: ``POST /v1/listen?model=nova-3&language=fa`` with
  ``Authorization: Token <key>`` and a binary body; Nova-2 has no Persian.
  https://developers.deepgram.com/docs/models-languages-overview
* Speechmatics Batch: ``POST /v2/jobs`` multipart ``config`` + ``data_file``
  with ``transcription_config.language = "fa"``; poll ``GET /v2/jobs/{id}``
  (``job.status``); ``GET /v2/jobs/{id}/transcript?format=json-v2`` whose
  items carry text in ``alternatives[0].content``.
  https://docs.speechmatics.com/api-ref/batch/create-a-new-job
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import random
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import aiohttp
import pytest

from gamas.asr import adapters as asr_adapters
from gamas.asr.adapters import (
    DeepgramAdapter,
    SpeechmaticsAdapter,
    build_adapter,
    read_json_bounded,
)
from gamas.asr.errors import (
    AmbiguousOutcomeError,
    AsrError,
    ProviderIneligibleError,
    ProviderNotConfiguredError,
    TranscriptionFailedError,
)
from gamas.asr.jobs import _EXTERNAL, _LOCAL_TRY, _LOCAL_WAIT, _attempt_plan
from gamas.asr.routing import (
    ProviderCandidate,
    asr_config_problems,
    check_provider_eligibility,
    deepgram_model_supports,
    provider_status,
    provider_timeout,
)
from gamas.config import check_diagnostics, from_env
from gamas.provider_status import provider_overview
from tests.support import make_settings

DG_KEY = "dg-secret-key-0123456789"
SM_KEY = "sm-secret-key-0123456789"


def load(env: dict[str, str]):
    with mock.patch.dict(os.environ, env, clear=True):
        return from_env(env_file="/nonexistent")


def asr_settings(**overrides):
    base = {
        "asr_providers": ("deepgram", "speechmatics"),
        "deepgram_enabled": True,
        "speechmatics_enabled": True,
        "deepgram_api_key": DG_KEY,
        "speechmatics_api_key": SM_KEY,
        "deepgram_model": "nova-3",
        "deepgram_base_url": "https://api.deepgram.com",
        "speechmatics_base_url": "https://eu1.asr.api.speechmatics.com/v2",
        "asr_allow_external_transfer": True,
    }
    base.update(overrides)
    return make_settings(**base)


class FakeResponse:
    def __init__(self, status=200, payload=None):
        self.status = status
        self._payload = payload if payload is not None else {}

    async def json(self, content_type=None):
        return self._payload


class _CM:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        if isinstance(self.value, BaseException):
            raise self.value
        return self.value

    async def __aexit__(self, *_exc):
        return False


class FakeSession:
    def __init__(self, responses, delete_responses=None):
        self.responses = list(responses)
        self.delete_responses = list(delete_responses or [])
        self.calls: list[dict] = []
        self.deletes: list[dict] = []

    def _next(self, method, url, kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        return _CM(self.responses.pop(0))

    def post(self, url, **kwargs):
        return self._next("POST", url, kwargs)

    def get(self, url, **kwargs):
        return self._next("GET", url, kwargs)

    def delete(self, url, **kwargs):
        # Recorded apart from ``calls`` so request-order assertions stay readable.
        self.deletes.append({"method": "DELETE", "url": url, **kwargs})
        return _CM(self.delete_responses.pop(0) if self.delete_responses else FakeResponse(200))


def audio_file(tmp: Path, size: int = 64) -> Path:
    path = tmp / "prep.wav"
    path.write_bytes(b"RIFF" + b"\0" * (size - 4))
    return path


# ----------------------------------------------------------------- settings
def test_asr_provider_selects_exact_order_and_enables_it():
    settings = load({
        "ASR_PROVIDER": "speechmatics",
        "ASR_FALLBACK": "deepgram, tinyasr, bogus, speechmatics",
        "SPEECHMATICS_API_KEY": "Bearer sm-key",
        "DEEPGRAM_API_KEY": "Token dg-key",
    })
    assert settings.asr_provider == "speechmatics"
    assert settings.asr_fallback == ("deepgram", "tinyasr")
    assert settings.asr_providers == ("speechmatics", "deepgram", "tinyasr")
    assert settings.speechmatics_enabled and settings.deepgram_enabled and settings.tinyasr_enabled
    assert settings.speechmatics_api_key == "sm-key" and settings.deepgram_api_key == "dg-key"


def test_unset_asr_provider_keeps_enabled_flag_policy():
    settings = load({"ASR_PROVIDERS": "deepgram,tinyasr", "TINYASR_ENABLED": "1"})
    assert settings.asr_provider == ""
    assert settings.asr_providers == ("tinyasr",)


def test_defaults_are_persian_capable_and_current():
    settings = load({})
    assert settings.deepgram_model == "nova-3"
    assert settings.speechmatics_base_url == "https://eu1.asr.api.speechmatics.com/v2"
    assert settings.speechmatics_operating_point == "enhanced"


def test_unknown_asr_values_warn_by_name_only(caplog):
    with caplog.at_level(logging.WARNING, logger="gamas.config"):
        settings = load({"ASR_PROVIDER": "whisper-secret"})
    assert settings.asr_provider == ""
    assert "Unsupported ASR_PROVIDER ignored" in caplog.text
    assert "whisper-secret" not in caplog.text


def test_per_provider_timeouts_fall_back_to_shared_deadline():
    settings = asr_settings(deepgram_timeout=600.0, asr_external_request_timeout=1800.0)
    assert provider_timeout(settings, "deepgram") == 600.0
    assert provider_timeout(settings, "speechmatics") == 1800.0


# ------------------------------------------------------------------ routing
@pytest.mark.parametrize(
    ("model", "ok"),
    [("nova-3", True), ("nova-3-general", True), ("whisper-large", True),
     ("nova-2", False), ("nova-2-general", False), ("nova-3-medical", False)],
)
def test_deepgram_persian_model_support(model, ok):
    assert deepgram_model_supports(model, "fa") is ok


def eligibility(settings, provider, **kw):
    params = {"language": "fa", "media_type": "audio", "file_size": 1000,
              "duration_seconds": 60.0, "external_transfer_authorized": True}
    params.update(kw)
    return check_provider_eligibility(settings, provider, **params)


def test_nova2_is_ineligible_for_persian_with_a_clear_reason():
    settings = asr_settings(deepgram_model="nova-2")
    with pytest.raises(ProviderIneligibleError, match="does not support fa"):
        eligibility(settings, "deepgram")
    eligibility(settings, "deepgram", language="en")


def test_missing_key_and_provider_upload_cap_make_a_provider_ineligible():
    with pytest.raises(ProviderIneligibleError, match="missing credentials"):
        eligibility(asr_settings(deepgram_api_key=""), "deepgram")
    big = asr_settings(asr_max_file_size_bytes=4 * 1024**3)
    with pytest.raises(ProviderIneligibleError, match="provider upload limit"):
        eligibility(big, "speechmatics", file_size=1024**3)
    eligibility(big, "deepgram", file_size=1024**3)


def test_status_view_and_diagnostics_never_carry_secrets():
    settings = asr_settings(asr_provider="deepgram", asr_fallback=("speechmatics",),
                            speechmatics_api_key="", asr_allow_external_transfer=False)
    rows = {row["name"]: row for row in provider_status(settings)}
    assert rows["deepgram"]["selected"] and rows["deepgram"]["position"] == 1
    assert rows["speechmatics"]["credentials_configured"] is False
    assert "missing_credentials" in rows["speechmatics"]["problems"]
    problems = asr_config_problems(settings)
    assert any("SPEECHMATICS_API_KEY is empty" in p for p in problems)
    assert any("ASR_ALLOW_EXTERNAL_TRANSFER is off" in p for p in problems)
    assert all(d.advisory for d in check_diagnostics(settings) if d.message.startswith("ASR provider"))
    dumped = json.dumps(provider_overview(settings, {"deepgram": {"healthy": 0, "consecutive_failures": 3}}))
    assert DG_KEY not in dumped
    assert '"consecutive_failures": 3' in dumped


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize(
    ("model", "warns"),
    [("nova-3", False), ("nova-3-general", False), ("whisper-medium", False),
     ("nova-2", True), ("nova-2-general", True), ("nova-3-medical", True), ("enhanced", True)],
)
def test_deepgram_model_without_persian_is_an_advisory_warning(model, warns, explicit):
    settings = asr_settings(deepgram_model=model, asr_provider="deepgram" if explicit else "")
    problems = [p for p in asr_config_problems(settings) if "DEEPGRAM_MODEL" in p]
    assert bool(problems) is warns
    assert len(problems) <= 1  # one message, not one per mode
    if warns:
        assert f"DEEPGRAM_MODEL={model} has no Persian (fa) support" in problems[0]
        diagnostics = [d for d in check_diagnostics(settings) if "DEEPGRAM_MODEL" in d.message]
        assert diagnostics and all(d.advisory for d in diagnostics)
        assert DG_KEY not in " ".join(d.message for d in diagnostics)


def test_deepgram_checks_only_when_deepgram_is_configured():
    settings = asr_settings(deepgram_model="nova-2", asr_providers=("speechmatics",),
                            deepgram_enabled=False)
    assert asr_config_problems(settings) == []


def test_persian_must_reach_deepgram_as_language_fa():
    from gamas.asr import models as asr_models
    from gamas.asr.routing import deepgram_config_problems

    settings = asr_settings()
    assert deepgram_config_problems(settings) == []
    params = DeepgramAdapter.build_params(settings.deepgram_model,
                                          asr_models.provider_language_code("fa", "deepgram"))
    assert params["language"] == "fa"
    broken = {**asr_models._LANGUAGE_TO_PROVIDER, "fa": {"deepgram": "ar"}}
    with mock.patch.object(asr_models, "_LANGUAGE_TO_PROVIDER", broken):
        [problem] = deepgram_config_problems(settings)
    assert "language=ar, not language=fa" in problem
    baked = asr_settings(deepgram_base_url="https://api.deepgram.com/?language=en&model=nova-2")
    [problem] = deepgram_config_problems(baked)
    assert "DEEPGRAM_BASE_URL carries language, model" in problem


# -------------------------------------------------------------- attempt plan
def _candidates(*names):
    return [ProviderCandidate(name=n, is_external=True, weight=1.0) for n in names]


def test_explicit_plan_follows_configured_order():
    settings = SimpleNamespace(asr_provider="speechmatics", asr_providers=("speechmatics", "tinyasr", "deepgram"))
    plan = _attempt_plan(settings, local=True, external=_candidates("deepgram", "speechmatics"),
                         rng=random.Random(1))
    assert plan == [(_EXTERNAL, "speechmatics"), (_LOCAL_TRY, "tinyasr"), (_EXTERNAL, "deepgram"),
                    (_LOCAL_WAIT, "tinyasr")]
    # An external provider without consent/eligibility is skipped, not attempted.
    plan = _attempt_plan(settings, local=False, external=_candidates("deepgram"), rng=random.Random(1))
    assert plan == [(_EXTERNAL, "deepgram")]


def test_policy_plan_is_local_first_then_weighted_then_wait():
    settings = SimpleNamespace(asr_provider="", asr_providers=("tinyasr", "deepgram", "speechmatics"))
    plan = _attempt_plan(settings, local=True, external=_candidates("deepgram", "speechmatics"),
                         rng=random.Random(7))
    assert plan[0] == (_LOCAL_TRY, "tinyasr") and plan[-1] == (_LOCAL_WAIT, "tinyasr")
    assert {name for _step, name in plan[1:-1]} == {"deepgram", "speechmatics"}


# ----------------------------------------------------------------- adapters
class DeepgramAdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.audio = audio_file(Path(self.tmp.name))
        self.settings = asr_settings()

    def tearDown(self):
        self.tmp.cleanup()

    async def transcribe(self, session, settings=None, **kw):
        settings = settings or self.settings
        return await DeepgramAdapter(settings).transcribe(
            self.audio, language=kw.pop("language", "fa"), model=None, request_id="job:0",
            timeout=30.0, session=session, settings=settings,
        )

    async def test_request_format_and_parse(self):
        session = FakeSession([FakeResponse(200, {
            "metadata": {"request_id": "dg-req-1"},
            "results": {"channels": [{"alternatives": [{"transcript": "سلام دنیا", "words": [
                {"word": "سلام", "punctuated_word": "سلام،", "start": 0.0, "end": 0.4, "speaker": 0,
                 "confidence": 0.9},
                {"word": "دنیا", "start": 0.5, "end": 0.9, "speaker": 0, "confidence": 0.8},
            ]}]}]},
        })])
        result = await self.transcribe(session)
        call = session.calls[0]
        self.assertEqual(call["url"], "https://api.deepgram.com/v1/listen")
        self.assertEqual(call["params"]["language"], "fa")
        self.assertEqual(call["params"]["model"], "nova-3")
        self.assertEqual(call["params"]["diarize_model"], "latest")
        self.assertEqual(call["params"]["mip_opt_out"], "true")
        self.assertEqual(call["params"]["smart_format"], "true")
        self.assertNotIn("diarize", call["params"])
        self.assertNotIn("punctuate", call["params"])
        self.assertEqual(call["headers"]["Authorization"], f"Token {DG_KEY}")
        self.assertEqual(call["headers"]["Content-Type"], "audio/wav")
        self.assertEqual(call["timeout"].total, 30.0)
        self.assertEqual(result.transcript.to_text(), "سلام، دنیا")
        self.assertEqual(result.external_job_id, "dg-req-1")
        self.assertEqual(result.transcript.speaker_turns[0].speaker, "0")

    async def test_status_classification(self):
        cases = {401: "provider_auth", 429: "provider_quota", 413: "provider_file_too_large",
                 504: "provider_timeout", 400: "provider_client_error"}
        for status, code in cases.items():
            with self.assertRaises(TranscriptionFailedError) as caught:
                await self.transcribe(FakeSession([FakeResponse(status, {"err": DG_KEY})]))
            self.assertEqual(caught.exception.error_code, code)
            self.assertFalse(caught.exception.transient)
            self.assertNotIn(DG_KEY, str(caught.exception))
        with self.assertRaises(AsrError) as caught:
            await self.transcribe(FakeSession([FakeResponse(503)]))
        self.assertTrue(caught.exception.transient)

    async def test_transport_outcomes(self):
        with self.assertRaises(AmbiguousOutcomeError):
            await self.transcribe(FakeSession([asyncio.TimeoutError()]))
        with self.assertRaises(AmbiguousOutcomeError):
            await self.transcribe(FakeSession([aiohttp.ServerDisconnectedError()]))
        with self.assertRaises(AsrError) as caught:
            await self.transcribe(FakeSession([aiohttp.ClientConnectionError()]))
        self.assertEqual(caught.exception.error_code, "connection_error")

    async def test_missing_key_unsupported_model_and_size_cap_fail_before_upload(self):
        session = FakeSession([])
        with self.assertRaises(ProviderNotConfiguredError):
            await self.transcribe(session, asr_settings(deepgram_api_key=""))
        with self.assertRaises(TranscriptionFailedError) as caught:
            await self.transcribe(session, asr_settings(deepgram_model="nova-2"))
        self.assertEqual(caught.exception.error_code, "provider_language_unsupported")
        with mock.patch.dict(asr_adapters.PROVIDER_MAX_UPLOAD_BYTES, {"deepgram": 10}):
            with self.assertRaises(TranscriptionFailedError) as caught:
                await self.transcribe(session)
        self.assertEqual(caught.exception.error_code, "provider_file_too_large")
        self.assertEqual(session.calls, [])

    def test_whisper_omits_diarize_model(self):
        params = DeepgramAdapter.build_params("whisper-large", "fa")
        self.assertEqual(params["model"], "whisper-large")
        self.assertEqual(params["language"], "fa")
        self.assertEqual(params["mip_opt_out"], "true")
        self.assertNotIn("diarize_model", params)
        self.assertNotIn("diarize", params)

    def test_build_adapter_requires_key(self):
        with self.assertRaises(ProviderNotConfiguredError):
            build_adapter("deepgram", asr_settings(deepgram_api_key=""))
        with self.assertRaises(ProviderNotConfiguredError):
            build_adapter("speechmatics", asr_settings(speechmatics_api_key=""))
        self.assertIsInstance(build_adapter("speechmatics", self.settings), SpeechmaticsAdapter)


def _form_fields(form: aiohttp.FormData) -> dict[str, object]:
    fields = {}
    for options, _headers, value in form._fields:
        fields[options["name"]] = value
    return fields


SM_TRANSCRIPT = {
    "format": "2.9",
    "results": [
        {"type": "word", "start_time": 0.1, "end_time": 0.5,
         "alternatives": [{"content": "سلام", "confidence": 0.95, "language": "fa", "speaker": "S1"}]},
        {"type": "punctuation", "start_time": 0.5, "end_time": 0.5, "attaches_to": "previous",
         "alternatives": [{"content": "،", "confidence": 1.0, "speaker": "S1"}]},
        {"type": "word", "start_time": 0.6, "end_time": 1.0,
         "alternatives": [{"content": "دنیا", "confidence": 0.9, "speaker": "S2"}]},
        {"type": "entity", "alternatives": [{"content": "ignored"}]},
    ],
}


class SpeechmaticsAdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.audio = audio_file(Path(self.tmp.name))
        self.settings = asr_settings()
        self.sleep = mock.patch("gamas.asr.adapters.asyncio.sleep", new=mock.AsyncMock())
        self.sleep.start()

    def tearDown(self):
        self.sleep.stop()
        self.tmp.cleanup()

    async def transcribe(self, session, settings=None):
        settings = settings or self.settings
        return await SpeechmaticsAdapter(settings).transcribe(
            self.audio, language="fa", model=None, request_id="job:1",
            timeout=60.0, session=session, settings=settings,
        )

    async def test_submit_poll_fetch_and_parse(self):
        session = FakeSession([
            FakeResponse(201, {"id": "sm-job-1"}),
            FakeResponse(200, {"job": {"id": "sm-job-1", "status": "running"}}),
            FakeResponse(200, {"job": {"id": "sm-job-1", "status": "done"}}),
            FakeResponse(200, SM_TRANSCRIPT),
        ])
        result = await self.transcribe(session)
        submit, poll, _poll2, fetch = session.calls
        base = "https://eu1.asr.api.speechmatics.com/v2"
        self.assertEqual(submit["url"], f"{base}/jobs")
        self.assertEqual(submit["headers"]["Authorization"], f"Bearer {SM_KEY}")
        fields = _form_fields(submit["data"])
        self.assertEqual(set(fields), {"config", "data_file"})
        config = json.loads(fields["config"])
        self.assertEqual(config["type"], "transcription")
        self.assertEqual(config["transcription_config"]["language"], "fa")
        self.assertEqual(config["transcription_config"]["model"], "enhanced")
        self.assertNotIn("operating_point", config["transcription_config"])
        self.assertEqual(config["transcription_config"]["diarization"], "speaker")
        self.assertEqual(
            config["transcription_config"]["speaker_diarization_config"],
            {"prefer_current_speaker": True},
        )
        self.assertNotIn("language_code", config["transcription_config"])
        self.assertEqual(poll["url"], f"{base}/jobs/sm-job-1")
        self.assertEqual(fetch["url"], f"{base}/jobs/sm-job-1/transcript")
        self.assertEqual(fetch["params"], {"format": "json-v2"})
        self.assertEqual(result.transcript.to_text(), "سلام، دنیا")
        self.assertEqual([w.speaker for w in result.transcript.words], ["S1", "S2"])
        self.assertEqual(result.external_job_id, "sm-job-1")

    async def test_rejected_job_and_missing_id_fail_permanently(self):
        session = FakeSession([
            FakeResponse(201, {"id": "sm-job-2"}),
            FakeResponse(200, {"job": {"id": "sm-job-2", "status": "rejected"}}),
        ])
        with self.assertRaises(TranscriptionFailedError):
            await self.transcribe(session)
        with self.assertRaises(TranscriptionFailedError):
            await self.transcribe(FakeSession([FakeResponse(201, {})]))

    async def test_submit_errors_and_ambiguous_outcomes(self):
        with self.assertRaises(TranscriptionFailedError) as caught:
            await self.transcribe(FakeSession([FakeResponse(401, {"code": 401})]))
        self.assertEqual(caught.exception.error_code, "provider_auth")
        with self.assertRaises(AmbiguousOutcomeError):
            await self.transcribe(FakeSession([asyncio.TimeoutError()]))
        session = FakeSession([FakeResponse(201, {"id": "sm-job-3"}), asyncio.TimeoutError()])
        with self.assertRaises(AmbiguousOutcomeError):
            await self.transcribe(session)

    async def test_remote_job_is_deleted_after_the_transcript_is_fetched(self):
        session = FakeSession([
            FakeResponse(201, {"id": "sm-job-5"}),
            FakeResponse(200, {"job": {"status": "done"}}),
            FakeResponse(200, SM_TRANSCRIPT),
        ])
        result = await self.transcribe(session)
        self.assertEqual(result.transcript.to_text(), "سلام، دنیا")
        [delete] = session.deletes
        self.assertEqual(delete["url"], "https://eu1.asr.api.speechmatics.com/v2/jobs/sm-job-5")
        self.assertEqual(delete["headers"]["Authorization"], f"Bearer {SM_KEY}")
        self.assertIsNone(delete["params"])  # a finished job needs no force
        self.assertLessEqual(delete["timeout"].total, 15.0)

    async def test_failed_and_timed_out_jobs_are_force_deleted(self):
        cases = [
            ([FakeResponse(201, {"id": "a"}), asyncio.TimeoutError()], AmbiguousOutcomeError),
            ([FakeResponse(201, {"id": "b"}), aiohttp.ClientConnectionError()], AsrError),
            ([FakeResponse(201, {"id": "c"}), FakeResponse(200, {"job": {"status": "rejected"}})],
             TranscriptionFailedError),
            ([FakeResponse(201, {"id": "d"}), FakeResponse(500)], AsrError),
        ]
        for responses, error in cases:
            with self.subTest(job=responses[0]._payload["id"]):
                session = FakeSession(responses)
                with self.assertRaises(error):
                    await self.transcribe(session)
                [delete] = session.deletes
                self.assertTrue(delete["url"].endswith("/jobs/" + responses[0]._payload["id"]))
                self.assertEqual(delete["params"], {"force": "true"})

    async def test_delete_failures_are_logged_never_fatal(self):
        for failure in (FakeResponse(500), FakeResponse(401), asyncio.TimeoutError(),
                        aiohttp.ClientConnectionError()):
            with self.subTest(failure=type(failure).__name__):
                session = FakeSession([
                    FakeResponse(201, {"id": "sm-job-6"}),
                    FakeResponse(200, {"job": {"status": "done"}}),
                    FakeResponse(200, SM_TRANSCRIPT),
                ], delete_responses=[failure])
                with self.assertLogs("gamas.asr.adapters", level="WARNING") as logs:
                    result = await self.transcribe(session)
                self.assertEqual(result.external_job_id, "sm-job-6")
                self.assertIn("speechmatics_job_delete_failed job_id=sm-job-6", logs.output[0])
                self.assertNotIn(SM_KEY, "".join(logs.output))
        # Already gone (404 not found, 410 expired) is fine and silent.
        for status in (404, 410):
            session = FakeSession([
                FakeResponse(201, {"id": "sm-job-7"}),
                FakeResponse(200, {"job": {"status": "done"}}),
                FakeResponse(200, SM_TRANSCRIPT),
            ], delete_responses=[FakeResponse(status)])
            with self.assertNoLogs("gamas.asr.adapters", level="WARNING"):
                await self.transcribe(session)

    async def test_no_delete_without_a_job_id(self):
        for responses in ([FakeResponse(201, {})], [asyncio.TimeoutError()], [FakeResponse(401)]):
            session = FakeSession(responses)
            with self.assertRaises(AsrError):
                await self.transcribe(session)
            self.assertEqual(session.deletes, [])

    async def test_cancellation_is_not_delayed_by_the_cleanup_delete(self):
        gate = asyncio.Event()

        class SlowDelete(FakeSession):
            def delete(self, url, **kwargs):
                self.deletes.append({"url": url, **kwargs})

                class _Slow:
                    async def __aenter__(self_inner):
                        await gate.wait()
                        return FakeResponse(200)

                    async def __aexit__(self_inner, *_):
                        return False

                return _Slow()

        session = SlowDelete([FakeResponse(201, {"id": "sm-job-8"}), asyncio.CancelledError()])
        with self.assertRaises(asyncio.CancelledError):
            await self.transcribe(session)
        # The cancellation propagated while the delete is still pending on its own.
        pending = list(asr_adapters._PENDING_DELETES)
        self.assertEqual(len(pending), 1)
        self.assertFalse(pending[0].done())
        gate.set()
        self.assertTrue(await asyncio.gather(*pending))
        self.assertEqual(session.deletes[0]["params"], {"force": "true"})
        self.assertEqual(asr_adapters._PENDING_DELETES, set())

    async def test_poll_deadline_is_bounded(self):
        session = FakeSession([FakeResponse(201, {"id": "sm-job-4"})] + [
            FakeResponse(200, {"job": {"status": "running"}}) for _ in range(5)
        ])
        clock = itertools.count(0.0, 25.0)
        loop = asyncio.get_running_loop()
        with mock.patch.object(loop, "time", side_effect=lambda: next(clock)):
            with self.assertRaises(AmbiguousOutcomeError):
                await self.transcribe(session)

    def test_model_override_and_melia_multilingual_config(self):
        adapter = SpeechmaticsAdapter(self.settings)
        std_cfg = adapter._config("fa", "standard")["transcription_config"]
        self.assertEqual(std_cfg["model"], "standard")
        self.assertEqual(std_cfg["language"], "fa")
        self.assertEqual(std_cfg["speaker_diarization_config"], {"prefer_current_speaker": True})

        melia_cfg = adapter._config("fa", "melia-1")["transcription_config"]
        self.assertEqual(melia_cfg["model"], "melia-1")
        self.assertEqual(melia_cfg["language"], "multi")
        self.assertEqual(melia_cfg["language_hints"], ["fa", "en"])
        self.assertEqual(melia_cfg["diarization"], "speaker")
        self.assertNotIn("speaker_diarization_config", melia_cfg)

    async def test_missing_key_refused_before_any_request(self):
        session = FakeSession([])
        with self.assertRaises(ProviderNotConfiguredError):
            await self.transcribe(session, asr_settings(speechmatics_api_key=""))
        self.assertEqual(session.calls, [])


class BoundedResponseTests(unittest.IsolatedAsyncioTestCase):
    async def test_oversized_body_is_refused_not_truncated(self):
        class Content:
            def __init__(self, data):
                self.data = data

            async def read(self, n):
                chunk, self.data = self.data[:n], self.data[n:]
                return chunk

        resp = SimpleNamespace(content=Content(b'{"a": "' + b"x" * 100 + b'"}'), content_length=None)
        with self.assertRaises(TranscriptionFailedError) as caught:
            await read_json_bounded(resp, limit=50)
        self.assertEqual(caught.exception.error_code, "provider_response_too_large")
        ok = SimpleNamespace(content=Content(b'{"a": 1}'), content_length=8)
        self.assertEqual(await read_json_bounded(ok, limit=50), {"a": 1})


class SilenceTrimTests(unittest.TestCase):
    @staticmethod
    def _write_wav(path, segments, rate=16000):
        import struct
        import wave

        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(rate)
            for amp, seconds in segments:
                count = int(rate * seconds)
                frame = struct.pack("<h", amp) * count
                wf.writeframes(frame)

    def test_collapses_long_silence_and_preserves_speech(self):
        import tempfile
        from pathlib import Path
        from gamas.asr.prep import trim_long_silences

        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "lecture.wav"
            # 1s speech + 4s dead silence + 1s speech = 6.0s -> ~2.3s
            self._write_wav(wav, [(4000, 1.0), (0, 4.0), (4000, 1.0)])
            trimmed, new_dur = trim_long_silences(wav)
            self.assertTrue(trimmed)
            self.assertIsNotNone(new_dur)
            self.assertLess(new_dur, 3.0)
            self.assertGreater(new_dur, 2.0)

    def test_leaves_all_silence_and_short_pauses_untouched(self):
        import tempfile
        from pathlib import Path
        from gamas.asr.prep import trim_long_silences

        with tempfile.TemporaryDirectory() as tmp:
            quiet = Path(tmp) / "quiet.wav"
            self._write_wav(quiet, [(0, 5.0)])
            self.assertEqual(trim_long_silences(quiet), (False, None))

            normal = Path(tmp) / "normal.wav"
            self._write_wav(normal, [(4000, 1.5), (0, 0.8), (4000, 1.5)])
            self.assertEqual(trim_long_silences(normal), (False, None))

    def test_speechmatics_progressive_poll_schedule_increases(self):
        from gamas.asr import adapters

        schedule = adapters._SPEECHMATICS_POLL_SCHEDULE
        self.assertEqual(schedule, (3.0, 5.0, 8.0, 12.0, 15.0))
        self.assertEqual(list(schedule), sorted(schedule))
