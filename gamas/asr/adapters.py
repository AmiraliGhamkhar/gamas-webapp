"""Provider adapters that normalize each response into a :class:`Transcript`.

Every adapter:

* reads its secret from :class:`gamas.config.Settings` (never the request),
* never logs secrets, raw audio, or full transcript text,
* raises a typed :mod:`gamas.asr.errors` error so the workflow can classify the
  outcome (transient vs permanent vs ambiguous), and
* preserves timestamps and speaker data exactly as received (no invention).

Cloud adapters stream the prepared audio file to the provider so the whole
recording is never buffered in memory at the web layer.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Callable

from aiohttp import (
    ClientConnectionError,
    ClientError,
    ClientResponseError,
    ClientTimeout,
    ServerDisconnectedError,
)

from ..config import Settings
from .errors import (
    AmbiguousOutcomeError,
    AsrError,
    ProviderNotConfiguredError,
    TranscriptionFailedError,
)
from .models import (
    ProviderResult,
    Transcript,
    Word,
    provider_language_code,
    transcript_from_words,
)


class BaseProviderAdapter:
    """Common shape shared by every adapter."""

    name: str = ""
    is_external: bool = False

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str,
        model: str | None,
        request_id: str,
        timeout: float,
        session: Any,
        settings: Settings,
    ) -> ProviderResult:  # pragma: no cover - interface
        raise NotImplementedError


class LocalTinyASRAdapter(BaseProviderAdapter):
    """Runs the pinned TinyASR model on the server (no external transfer).

    The actual inference callable is injected by the worker (which knows whether
    the pinned commit, the model weights, and the runtime are present). When it
    is not supplied, the adapter reports a clear, safe configuration error rather
    than silently failing or fabricating a transcript.
    """

    name = "tinyasr"
    is_external = False

    def __init__(
        self,
        settings: Settings,
        inference_fn: Callable[..., Any] | None = None,
    ) -> None:
        self._settings = settings
        self._inference_fn = inference_fn

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str,
        model: str | None,
        request_id: str,
        timeout: float,
        session: Any,
        settings: Settings,
    ) -> ProviderResult:
        if self._inference_fn is None:
            raise ProviderNotConfiguredError(
                "TinyASR local inference is not wired on this host",
                safe_message="تشخیص محلی TinyASR روی این سرور پیکربندی نشده است.",
            )
        try:
            result = await asyncio.wait_for(
                self._inference_fn(
                    audio_path,
                    language=language,
                    model=model or "tinyasr",
                    settings=settings,
                    model_dir=settings.tinyasr_model_dir,
                ),
                timeout=timeout,
            )
        except asyncio.TimeoutError as exc:
            raise AsrError(
                "TinyASR inference timed out",
                error_code="timeout",
                safe_message="زمان پردازش صوت محلی به پایان رسید.",
            ) from exc
        except ProviderNotConfiguredError:
            raise
        except Exception as exc:  # noqa: BLE001 - normalize anything else
            raise AsrError(
                f"TinyASR inference failed: {type(exc).__name__}",
                error_code="transcription_failed",
                transient=False,
                safe_message="پردازش صوت محلی ناموفق بود.",
            ) from exc
        if isinstance(result, Transcript):
            transcript = result
        elif isinstance(result, dict) and "words" in result:
            transcript = transcript_from_words(
                [Word(**w) for w in result["words"]],
                language=language,
                provider=self.name,
                model=model or "tinyasr",
                diarization_attempted=bool(result.get("diarization_attempted")),
            )
        else:
            raise AsrError(
                "TinyASR returned an unsupported result shape",
                error_code="transcription_failed",
                transient=False,
                safe_message="خروجی تشخیص محلی قابل استفاده نیست.",
            )
        return ProviderResult(
            transcript=transcript,
            external_job_id=None,
            request_id=request_id,
        )


class DeepgramAdapter(BaseProviderAdapter):
    """Deepgram Nova streaming/listen API (``language=fa`` for Persian)."""

    name = "deepgram"
    is_external = True

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _headers(self, request_id: str) -> dict[str, str]:
        return {
            "Authorization": f"Token {self._settings.deepgram_api_key}",
            "Content-Type": "audio/wav",
            "X-Request-Id": request_id,
        }

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str,
        model: str | None,
        request_id: str,
        timeout: float,
        session: Any,
        settings: Settings,
    ) -> ProviderResult:
        code = provider_language_code(language, "deepgram")
        model = model or settings.deepgram_model
        url = f"{settings.deepgram_base_url.rstrip('/')}/v1/listen"
        params = {
            "model": model,
            "language": code,
            "diarize": "true",
            "smart_format": "true",
            "punctuate": "true",
        }
        headers = self._headers(request_id)
        try:
            fileobj = audio_path.open("rb")
            try:
                async with session.post(
                    url,
                    params=params,
                    headers=headers,
                    data=fileobj,
                    timeout=ClientTimeout(total=timeout),
                ) as resp:
                    await self._raise_for_status(resp)
                    data = await resp.json()
            finally:
                fileobj.close()
        except (ClientConnectionError, ClientError) as exc:
            # Connection never established / refused before any send: safe retry.
            raise AsrError(
                f"Deepgram connection error: {type(exc).__name__}",
                error_code="connection_error",
                safe_message="ارتباط با ارائه‌دهندهٔ تشخیص برقرار نشد.",
            ) from exc
        except (asyncio.TimeoutError, ServerDisconnectedError) as exc:
            # We may have sent the audio; outcome is unknown -> do NOT resubmit.
            raise AmbiguousOutcomeError("deepgram", request_id=request_id) from exc

        words = self._parse(data)
        transcript = transcript_from_words(
            words,
            language=language,
            provider=self.name,
            model=model,
            diarization_attempted=any(w.speaker is not None for w in words),
        )
        external = (data.get("metadata") or {}).get("request_id") or request_id
        return ProviderResult(
            transcript=transcript,
            external_job_id=external,
            request_id=request_id,
        )

    @staticmethod
    def _parse(data: dict[str, Any]) -> list[Word]:
        try:
            alt = data["results"]["channels"][0]["alternatives"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise TranscriptionFailedError(
                "Deepgram response missing results",
                safe_message="پاسخ ارائه‌دهندهٔ تشخیص ناقص بود.",
            ) from exc
        words: list[Word] = []
        for w in alt.get("words", []):
            words.append(
                Word(
                    text=str(w.get("word", "")),
                    start=w.get("start"),
                    end=w.get("end"),
                    speaker=str(w["speaker"]) if w.get("speaker") is not None else None,
                    confidence=w.get("confidence"),
                )
            )
        return words

    @staticmethod
    async def _raise_for_status(resp: Any) -> None:
        if resp.status == 200:
            return
        if resp.status in (401, 403):
            raise TranscriptionFailedError(
                "Deepgram auth rejected",
                error_code="provider_auth",
                safe_message="احراز هویت ارائه‌دهندهٔ تشخیص رد شد.",
            )
        if resp.status == 429:
            raise TranscriptionFailedError(
                "Deepgram quota exceeded",
                error_code="provider_quota",
                safe_message="سهمیهٔ ارائه‌دهندهٔ تشخیص به پایان رسیده است.",
            )
        if 400 <= resp.status < 500:
            raise TranscriptionFailedError(
                f"Deepgram client error {resp.status}",
                error_code="provider_client_error",
                safe_message="درخواست تشخیص توسط ارائه‌دهنده پذیرفته نشد.",
            )
        # 5xx: transient upstream failure; safe to retry.
        raise AsrError(
            f"Deepgram server error {resp.status}",
            error_code="http_transport",
            safe_message="سرور ارائه‌دهندهٔ تشخیص پاسخی ناموفق داد.",
        )


class SpeechmaticsAdapter(BaseProviderAdapter):
    """Speechmatics Batch REST API (``language_code: fa`` for Persian)."""

    name = "speechmatics"
    is_external = True

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _config(self, language: str, model: str | None) -> dict[str, Any]:
        code = provider_language_code(language, "speechmatics")
        op = self._settings.speechmatics_operating_point
        return {
            "type": "transcription",
            "transcription_config": {
                "language_code": code,
                "operating_point": op,
                "diarization": "speaker",
                "punctuation": True,
            },
        }

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str,
        model: str | None,
        request_id: str,
        timeout: float,
        session: Any,
        settings: Settings,
    ) -> ProviderResult:
        base = settings.speechmatics_base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {settings.speechmatics_api_key}"}
        config = self._config(language, model)
        try:
            fileobj = audio_path.open("rb")
            try:
                async with session.post(
                    f"{base}/jobs/",
                    headers=headers,
                    data={
                        "transcription_config": json.dumps(config),
                        "audio": fileobj,
                    },
                    timeout=ClientTimeout(total=timeout),
                ) as resp:
                    await self._raise_for_submit(resp)
                    submitted = await resp.json()
            finally:
                fileobj.close()
        except (ClientConnectionError, ClientError) as exc:
            raise AsrError(
                f"Speechmatics connection error: {type(exc).__name__}",
                error_code="connection_error",
                safe_message="ارتباط با ارائه‌دهندهٔ تشخیص برقرار نشد.",
            ) from exc
        except (asyncio.TimeoutError, ServerDisconnectedError) as exc:
            raise AmbiguousOutcomeError("speechmatics", request_id=request_id) from exc

        job_id = str(submitted.get("id") or submitted.get("job_id") or "")
        if not job_id:
            raise TranscriptionFailedError(
                "Speechmatics did not return a job id",
                safe_message="ثبت درخواست تشخیص ناموفق بود.",
            )
        try:
            data = await self._poll_and_fetch(
                session, base, job_id, headers, request_id, timeout
            )
        except (asyncio.TimeoutError, ServerDisconnectedError) as exc:
            raise AmbiguousOutcomeError("speechmatics", request_id=request_id) from exc
        except (ClientConnectionError, ClientError) as exc:
            raise AsrError(
                f"Speechmatics result fetch error: {type(exc).__name__}",
                error_code="connection_error",
                safe_message="دریافت نتیجهٔ تشخیص ناموفق بود.",
            ) from exc

        words = self._parse(data)
        transcript = transcript_from_words(
            words,
            language=language,
            provider=self.name,
            model=model or "speechmatics",
            diarization_attempted=any(w.speaker is not None for w in words),
        )
        return ProviderResult(
            transcript=transcript,
            external_job_id=job_id,
            request_id=request_id,
        )

    async def _poll_and_fetch(
        self, session: Any, base: str, job_id: str, headers: dict[str, str],
        request_id: str, timeout: float,
    ) -> dict[str, Any]:
        deadline = asyncio.get_event_loop().time() + timeout
        status = "running"
        while status in ("running", "submitted", "waiting"):
            if asyncio.get_event_loop().time() > deadline:
                raise asyncio.TimeoutError()
            async with session.get(
                f"{base}/jobs/{job_id}/",
                headers=headers,
                timeout=ClientTimeout(total=min(60.0, timeout)),
            ) as resp:
                await self._raise_for_status(resp)
                job = await resp.json()
            status = (job.get("status") or "").lower()
            if status in ("done", "transcribed"):
                break
            if status in ("expired", "rejected", "failed", "error"):
                raise TranscriptionFailedError(
                    f"Speechmatics job {status}",
                    safe_message="پردازش درخواست تشخیص ناموفق بود.",
                )
            await asyncio.sleep(5.0)
        async with session.get(
            f"{base}/jobs/{job_id}/transcript",
            headers=headers,
            timeout=ClientTimeout(total=min(120.0, timeout)),
        ) as resp:
            await self._raise_for_status(resp)
            return await resp.json()

    @staticmethod
    def _parse(data: dict[str, Any]) -> list[Word]:
        results = data.get("results") or []
        if not results:
            raise TranscriptionFailedError(
                "Speechmatics returned no results",
                safe_message="پاسخ ارائه‌دهندهٔ تشخیص خالی بود.",
            )
        words: list[Word] = []
        for item in results:
            start = item.get("start_time")
            end = item.get("end_time")
            sp = item.get("speaker") if item.get("speaker") is not None else None
            words.append(
                Word(
                    text=str(item.get("content", "")).strip(),
                    start=start,
                    end=end,
                    speaker=str(sp) if sp is not None else None,
                    confidence=item.get("confidence"),
                )
            )
        return words

    @staticmethod
    async def _raise_for_submit(resp: Any) -> None:
        if 200 <= resp.status < 300:
            return
        if resp.status in (401, 403):
            raise TranscriptionFailedError(
                "Speechmatics auth rejected",
                error_code="provider_auth",
                safe_message="احراز هویت ارائه‌دهندهٔ تشخیص رد شد.",
            )
        if resp.status == 429:
            raise TranscriptionFailedError(
                "Speechmatics quota exceeded",
                error_code="provider_quota",
                safe_message="سهمیهٔ ارائه‌دهندهٔ تشخیص به پایان رسیده است.",
            )
        if 400 <= resp.status < 500:
            raise TranscriptionFailedError(
                f"Speechmatics client error {resp.status}",
                error_code="provider_client_error",
                safe_message="درخواست تشخیص توسط ارائه‌دهنده پذیرفته نشد.",
            )
        raise AsrError(
            f"Speechmatics server error {resp.status}",
            error_code="http_transport",
            safe_message="سرور ارائه‌دهندهٔ تشخیص پاسخی ناموفق داد.",
        )

    @staticmethod
    async def _raise_for_status(resp: Any) -> None:
        if 200 <= resp.status < 300:
            return
        if resp.status in (401, 403):
            raise TranscriptionFailedError(
                "Speechmatics auth rejected",
                error_code="provider_auth",
                safe_message="احراز هویت ارائه‌دهندهٔ تشخیص رد شد.",
            )
        if resp.status == 429:
            raise TranscriptionFailedError(
                "Speechmatics quota exceeded",
                error_code="provider_quota",
                safe_message="سهمیهٔ ارائه‌دهندهٔ تشخیص به پایان رسیده است.",
            )
        if 400 <= resp.status < 500:
            raise TranscriptionFailedError(
                f"Speechmatics client error {resp.status}",
                error_code="provider_client_error",
                safe_message="دریافت نتیجهٔ تشخیص ناموفق بود.",
            )
        raise AsrError(
            f"Speechmatics server error {resp.status}",
            error_code="http_transport",
            safe_message="سرور ارائه‌دهندهٔ تشخیص پاسخی ناموفق داد.",
        )


def build_adapter(name: str, settings: Settings, *, tinyasr_inference_fn: Callable[..., Any] | None = None) -> BaseProviderAdapter:
    """Construct the adapter for *name* from server-only settings."""
    if name == "tinyasr":
        return LocalTinyASRAdapter(settings, inference_fn=tinyasr_inference_fn)
    if name == "deepgram":
        if not settings.deepgram_api_key:
            raise ProviderNotConfiguredError(
                "Deepgram API key missing",
                safe_message="ارائه‌دهندهٔ تشخیص پیکربندی نشده است.",
            )
        return DeepgramAdapter(settings)
    if name == "speechmatics":
        if not settings.speechmatics_api_key:
            raise ProviderNotConfiguredError(
                "Speechmatics API key missing",
                safe_message="ارائه‌دهندهٔ تشخیص پیکربندی نشده است.",
            )
        return SpeechmaticsAdapter(settings)
    raise ProviderNotConfiguredError(
        f"unknown provider {name}",
        safe_message="ارائه‌دهندهٔ تشخیص ناشناخته است.",
    )
