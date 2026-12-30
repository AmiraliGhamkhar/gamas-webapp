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
import logging
from pathlib import Path
from typing import Any, Callable

from aiohttp import (
    ClientConnectionError,
    ClientError,
    ClientTimeout,
    FormData,
    ServerDisconnectedError,
)

from ..config import Settings
from ..fileio import run_file_io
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
from .routing import PROVIDER_MAX_UPLOAD_BYTES, deepgram_model_supports

logger = logging.getLogger(__name__)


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
                safe_message="تشخیص محلی گفتار روی این سرور پیکربندی نشده است.",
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


#: Ceiling on a provider's JSON response body. A two-hour Persian transcript
#: with per-word timings is a few MB; anything beyond this is refused rather
#: than buffered without bound.
MAX_PROVIDER_RESPONSE_BYTES = 64 * 1024 * 1024
_RESPONSE_CHUNK_BYTES = 256 * 1024
#: Speechmatics status polling cadence (seconds) and per-call timeouts.
SPEECHMATICS_POLL_SECONDS = 5.0
_SPEECHMATICS_POLL_SCHEDULE: tuple[float, ...] = (3.0, 5.0, 8.0, 12.0, 15.0)
_SPEECHMATICS_STATUS_TIMEOUT = 60.0
_SPEECHMATICS_TRANSCRIPT_TIMEOUT = 120.0
#: Ceiling of the best-effort ``DELETE /v2/jobs/{id}`` after a job ends.
_SPEECHMATICS_DELETE_TIMEOUT = 15.0
#: Strong references to cleanup deletes started while a job was being cancelled.
_PENDING_DELETES: set[asyncio.Task[Any]] = set()

_AUDIO_CONTENT_TYPES = {
    ".wav": "audio/wav",
    ".opus": "audio/ogg",
    ".ogg": "audio/ogg",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
}


def audio_content_type(path: Path) -> str:
    """The MIME type of a prepared audio file, from its extension."""
    return _AUDIO_CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream")


async def read_json_bounded(resp: Any, *, limit: int = MAX_PROVIDER_RESPONSE_BYTES) -> Any:
    """Read and decode a JSON body, refusing (never truncating) an oversized one."""
    content = getattr(resp, "content", None)
    if content is None or not hasattr(content, "read"):
        # Test doubles and minimal clients: fall back to the client decoder.
        return await resp.json()
    declared = getattr(resp, "content_length", None)
    if isinstance(declared, int) and declared > limit:
        raise _oversized_response()
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await content.read(_RESPONSE_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise _oversized_response()
        chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise TranscriptionFailedError(
            "provider returned invalid JSON",
            safe_message="پاسخ ارائه‌دهندهٔ تشخیص قابل خواندن نبود.",
        ) from exc


def _oversized_response() -> TranscriptionFailedError:
    return TranscriptionFailedError(
        "provider response exceeds the response size limit",
        error_code="provider_response_too_large",
        safe_message="پاسخ ارائه‌دهندهٔ تشخیص از سقف مجاز بزرگ‌تر بود.",
    )


async def _checked_size(audio_path: Path, provider: str, label: str) -> int:
    """The prepared file's size, refused when it exceeds the provider's cap."""
    size = (await run_file_io(audio_path.stat)).st_size
    cap = PROVIDER_MAX_UPLOAD_BYTES.get(provider)
    if cap is not None and size > cap:
        raise TranscriptionFailedError(
            f"{label} upload limit exceeded ({size} bytes)",
            error_code="provider_file_too_large",
            safe_message="حجم فایل صوتی از سقف ارائه‌دهندهٔ تشخیص بیشتر است.",
        )
    return size


def _missing_key(label: str) -> ProviderNotConfiguredError:
    return ProviderNotConfiguredError(
        f"{label} API key missing",
        safe_message="کلید ارائه‌دهندهٔ تشخیص روی سرور تنظیم نشده است.",
    )


def _status_error(label: str, status: int, *, fetching: bool = False) -> AsrError:
    """Classify a non-success HTTP status into a typed, secret-free error."""
    if status in (401, 403):
        return TranscriptionFailedError(
            f"{label} auth rejected",
            error_code="provider_auth",
            safe_message="احراز هویت ارائه‌دهندهٔ تشخیص رد شد.",
        )
    if status == 429:
        return TranscriptionFailedError(
            f"{label} quota exceeded",
            error_code="provider_quota",
            safe_message="سهمیهٔ ارائه‌دهندهٔ تشخیص به پایان رسیده است.",
        )
    if status == 413:
        return TranscriptionFailedError(
            f"{label} rejected the file size",
            error_code="provider_file_too_large",
            safe_message="حجم فایل صوتی از سقف ارائه‌دهندهٔ تشخیص بیشتر است.",
        )
    if status == 504:
        # Deepgram answers 504 when processing exceeds its 10-minute window;
        # resubmitting the same file hits the same wall.
        return TranscriptionFailedError(
            f"{label} processing timeout (504)",
            error_code="provider_timeout",
            safe_message="پردازش فایل نزد ارائه‌دهندهٔ تشخیص بیش از حد طول کشید.",
        )
    if 400 <= status < 500:
        return TranscriptionFailedError(
            f"{label} client error {status}",
            error_code="provider_client_error",
            safe_message=(
                "دریافت نتیجهٔ تشخیص ناموفق بود."
                if fetching else "درخواست تشخیص توسط ارائه‌دهنده پذیرفته نشد."
            ),
        )
    # 5xx: transient upstream failure; safe to retry.
    return AsrError(
        f"{label} server error {status}",
        error_code="http_transport",
        safe_message="سرور ارائه‌دهندهٔ تشخیص پاسخی ناموفق داد.",
    )


class DeepgramAdapter(BaseProviderAdapter):
    """Deepgram pre-recorded REST API: ``POST /v1/listen`` with a binary body.

    Persian needs ``language=fa`` on a model that serves it (Nova-3/Whisper;
    Nova-2 has no Persian). Auth is ``Authorization: Token <key>``.
    https://developers.deepgram.com/reference/speech-to-text/listen-pre-recorded
    """

    name = "deepgram"
    is_external = True

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _headers(self, request_id: str, audio_path: Path | None = None) -> dict[str, str]:
        return {
            "Authorization": f"Token {self._settings.deepgram_api_key}",
            "Content-Type": audio_content_type(audio_path) if audio_path else "audio/wav",
            "X-Request-Id": request_id,
        }

    @staticmethod
    def build_params(model: str, language_code: str) -> dict[str, str]:
        params: dict[str, str] = {
            "model": model,
            "language": language_code,
            "smart_format": "true",
            "mip_opt_out": "true",
        }
        # ``diarize_model=latest`` replaces deprecated ``diarize=true`` (v1) and
        # selects the v2 batch diarizer; Whisper models do not support diarization.
        if not (model or "").strip().lower().startswith("whisper"):
            params["diarize_model"] = "latest"
        return params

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
        if not settings.deepgram_api_key:
            raise _missing_key("Deepgram")
        code = provider_language_code(language, "deepgram")
        model = model or settings.deepgram_model
        if not deepgram_model_supports(model, language):
            raise TranscriptionFailedError(
                f"Deepgram model {model} does not support {language}",
                error_code="provider_language_unsupported",
                safe_message="مدل تنظیم‌شدهٔ ارائه‌دهندهٔ تشخیص از این زبان پشتیبانی نمی‌کند.",
            )
        await _checked_size(audio_path, self.name, "Deepgram")
        url = f"{settings.deepgram_base_url.rstrip('/')}/v1/listen"
        params = self.build_params(model, code)
        headers = self._headers(request_id, audio_path)
        try:
            fileobj = await run_file_io(audio_path.open, "rb")
            try:
                async with session.post(
                    url,
                    params=params,
                    headers=headers,
                    data=fileobj,
                    timeout=ClientTimeout(total=timeout),
                ) as resp:
                    if resp.status != 200:
                        raise _status_error("Deepgram", resp.status)
                    data = await read_json_bounded(resp)
            finally:
                await run_file_io(fileobj.close)
        except (asyncio.TimeoutError, ServerDisconnectedError) as exc:
            # We may have sent the audio; outcome is unknown -> do NOT resubmit.
            raise AmbiguousOutcomeError("deepgram", request_id=request_id) from exc
        except (ClientConnectionError, ClientError) as exc:
            # Connection never established / refused before any send: safe retry.
            raise AsrError(
                f"Deepgram connection error: {type(exc).__name__}",
                error_code="connection_error",
                safe_message="ارتباط با ارائه‌دهندهٔ تشخیص برقرار نشد.",
            ) from exc

        if not isinstance(data, dict):
            raise TranscriptionFailedError(
                "Deepgram response is not an object",
                safe_message="پاسخ ارائه‌دهندهٔ تشخیص ناقص بود.",
            )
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
            external_job_id=str(external),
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
        for w in alt.get("words", []) or []:
            if not isinstance(w, dict):
                continue
            # ``punctuated_word`` carries smart-format punctuation; ``word``
            # is the bare token.
            text = w.get("punctuated_word") or w.get("word") or ""
            words.append(
                Word(
                    text=str(text),
                    start=w.get("start"),
                    end=w.get("end"),
                    speaker=str(w["speaker"]) if w.get("speaker") is not None else None,
                    confidence=w.get("confidence"),
                )
            )
        if not words and str(alt.get("transcript") or "").strip():
            words.append(Word(text=str(alt["transcript"]).strip()))
        return words

    @staticmethod
    async def _raise_for_status(resp: Any) -> None:
        if resp.status != 200:
            raise _status_error("Deepgram", resp.status)


class SpeechmaticsAdapter(BaseProviderAdapter):
    """Speechmatics Batch SaaS jobs API (``language: fa`` for Persian).

    ``POST /v2/jobs`` (multipart ``config`` JSON + ``data_file``), poll
    ``GET /v2/jobs/{id}`` until ``job.status`` is terminal, then
    ``GET /v2/jobs/{id}/transcript?format=json-v2``. Auth is a bearer key.
    https://docs.speechmatics.com/api-ref/batch/create-a-new-job

    Once a job id exists the remote job (with the uploaded audio and its
    transcript) is deleted with ``DELETE /v2/jobs/{id}``: after the transcript
    is fetched, and best-effort with ``force=true`` when polling or fetching
    fails or times out. The delete is an async request with its own short
    timeout; a failed delete is logged (job id and status only) and never
    changes the transcription outcome.
    https://docs.speechmatics.com/api-ref/batch/delete-a-job
    """

    name = "speechmatics"
    is_external = True

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _config(self, language: str, model: str | None) -> dict[str, Any]:
        code = provider_language_code(language, "speechmatics")
        selected = (model or self._settings.speechmatics_operating_point or "enhanced").strip().lower()
        transcription_config: dict[str, Any] = {
            "model": selected,
            "diarization": "speaker",
        }
        if selected in ("melia-1", "oak-1"):
            transcription_config["language"] = "multi"
            transcription_config["language_hints"] = ["fa", "en"] if code == "fa" else [code]
        else:
            transcription_config["language"] = code
            transcription_config["speaker_diarization_config"] = {
                "prefer_current_speaker": True,
            }
        return {
            "type": "transcription",
            "transcription_config": transcription_config,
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
        if not settings.speechmatics_api_key:
            raise _missing_key("Speechmatics")
        await _checked_size(audio_path, self.name, "Speechmatics")
        base = settings.speechmatics_base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {settings.speechmatics_api_key}"}
        config = self._config(language, model)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        try:
            fileobj = await run_file_io(audio_path.open, "rb")
            try:
                form = FormData()
                form.add_field(
                    "config", json.dumps(config), content_type="application/json"
                )
                form.add_field(
                    "data_file",
                    fileobj,
                    filename=audio_path.name,
                    content_type=audio_content_type(audio_path),
                )
                async with session.post(
                    f"{base}/jobs",
                    headers=headers,
                    data=form,
                    timeout=ClientTimeout(total=timeout),
                ) as resp:
                    if not 200 <= resp.status < 300:
                        raise _status_error("Speechmatics", resp.status)
                    submitted = await read_json_bounded(resp, limit=1024 * 1024)
            finally:
                await run_file_io(fileobj.close)
        except (asyncio.TimeoutError, ServerDisconnectedError) as exc:
            raise AmbiguousOutcomeError("speechmatics", request_id=request_id) from exc
        except (ClientConnectionError, ClientError) as exc:
            raise AsrError(
                f"Speechmatics connection error: {type(exc).__name__}",
                error_code="connection_error",
                safe_message="ارتباط با ارائه‌دهندهٔ تشخیص برقرار نشد.",
            ) from exc

        job_id = str((submitted or {}).get("id") or "") if isinstance(submitted, dict) else ""
        if not job_id:
            raise TranscriptionFailedError(
                "Speechmatics did not return a job id",
                safe_message="ثبت درخواست تشخیص ناموفق بود.",
            )
        try:
            data = await self._poll_and_fetch(session, base, job_id, headers, deadline)
        except asyncio.CancelledError:
            # Never delay a cancellation: the cleanup runs on its own.
            self._delete_in_background(session, base, job_id, headers)
            raise
        except (asyncio.TimeoutError, ServerDisconnectedError) as exc:
            await self._delete_job(session, base, job_id, headers, force=True)
            raise AmbiguousOutcomeError("speechmatics", request_id=request_id) from exc
        except (ClientConnectionError, ClientError) as exc:
            await self._delete_job(session, base, job_id, headers, force=True)
            raise AsrError(
                f"Speechmatics result fetch error: {type(exc).__name__}",
                error_code="connection_error",
                safe_message="دریافت نتیجهٔ تشخیص ناموفق بود.",
            ) from exc
        except Exception:
            await self._delete_job(session, base, job_id, headers, force=True)
            raise
        # The transcript is in hand: the remote copy is no longer needed.
        await self._delete_job(session, base, job_id, headers, force=False)

        words = self._parse(data)
        transcript = transcript_from_words(
            words,
            language=language,
            provider=self.name,
            model=model or settings.speechmatics_operating_point,
            diarization_attempted=any(w.speaker is not None for w in words),
        )
        return ProviderResult(
            transcript=transcript,
            external_job_id=job_id,
            request_id=request_id,
        )

    @staticmethod
    async def _delete_job(
        session: Any, base: str, job_id: str, headers: dict[str, str], *, force: bool,
    ) -> bool:
        """Best-effort ``DELETE /v2/jobs/{id}``; ``True`` when the job is gone.

        ``force`` also deletes a job that is still running (without it a
        running job answers 423). 404/410 mean it is already gone. Every
        failure is logged and swallowed.
        """
        try:
            async with session.delete(
                f"{base}/jobs/{job_id}",
                headers=headers,
                params={"force": "true"} if force else None,
                timeout=ClientTimeout(total=_SPEECHMATICS_DELETE_TIMEOUT),
            ) as resp:
                if 200 <= resp.status < 300 or resp.status in (404, 410):
                    return True
                logger.warning(
                    "speechmatics_job_delete_failed job_id=%s status=%s", job_id, resp.status
                )
        except (asyncio.TimeoutError, ClientError, OSError, ValueError) as exc:
            logger.warning(
                "speechmatics_job_delete_failed job_id=%s error=%s", job_id, type(exc).__name__
            )
        return False

    def _delete_in_background(
        self, session: Any, base: str, job_id: str, headers: dict[str, str]
    ) -> None:
        try:
            task = asyncio.get_running_loop().create_task(
                self._delete_job(session, base, job_id, headers, force=True)
            )
        except RuntimeError:  # pragma: no cover - the loop is closing
            logger.warning("speechmatics_job_delete_skipped job_id=%s", job_id)
            return
        _PENDING_DELETES.add(task)
        task.add_done_callback(_PENDING_DELETES.discard)

    async def _poll_and_fetch(
        self, session: Any, base: str, job_id: str, headers: dict[str, str], deadline: float,
    ) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        poll_attempt = 0
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise asyncio.TimeoutError()
            async with session.get(
                f"{base}/jobs/{job_id}",
                headers=headers,
                timeout=ClientTimeout(total=min(_SPEECHMATICS_STATUS_TIMEOUT, remaining)),
            ) as resp:
                if not 200 <= resp.status < 300:
                    raise _status_error("Speechmatics", resp.status, fetching=True)
                payload = await read_json_bounded(resp, limit=4 * 1024 * 1024)
            job = payload.get("job") if isinstance(payload, dict) else None
            status = str((job or {}).get("status") or "").lower() if isinstance(job, dict) else ""
            if status == "done":
                break
            if status in ("rejected", "deleted", "expired"):
                raise TranscriptionFailedError(
                    f"Speechmatics job {status}",
                    safe_message="پردازش درخواست تشخیص ناموفق بود.",
                )
            if SPEECHMATICS_POLL_SECONDS != 5.0:
                delay = SPEECHMATICS_POLL_SECONDS
            else:
                delay = _SPEECHMATICS_POLL_SCHEDULE[min(poll_attempt, len(_SPEECHMATICS_POLL_SCHEDULE) - 1)]
            poll_attempt += 1
            await asyncio.sleep(min(delay, max(0.0, deadline - loop.time())))
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise asyncio.TimeoutError()
        async with session.get(
            f"{base}/jobs/{job_id}/transcript",
            params={"format": "json-v2"},
            headers=headers,
            timeout=ClientTimeout(total=min(_SPEECHMATICS_TRANSCRIPT_TIMEOUT, remaining)),
        ) as resp:
            if not 200 <= resp.status < 300:
                raise _status_error("Speechmatics", resp.status, fetching=True)
            data = await read_json_bounded(resp)
        if not isinstance(data, dict):
            raise TranscriptionFailedError(
                "Speechmatics transcript is not an object",
                safe_message="پاسخ ارائه‌دهندهٔ تشخیص ناقص بود.",
            )
        return data

    @staticmethod
    def _parse(data: dict[str, Any]) -> list[Word]:
        """Normalize JSON-v2 ``results``: words, with punctuation attached.

        Each item's text lives in ``alternatives[0].content`` (with the speaker
        label there too). Punctuation is glued to the previous word unless it
        attaches to the next one; other item types (entities) are ignored.
        """
        results = data.get("results") or []
        if not isinstance(results, list) or not results:
            raise TranscriptionFailedError(
                "Speechmatics returned no results",
                safe_message="پاسخ ارائه‌دهندهٔ تشخیص خالی بود.",
            )
        words: list[Word] = []
        pending_prefix = ""
        for item in results:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            alternatives = item.get("alternatives") or []
            best = alternatives[0] if alternatives and isinstance(alternatives[0], dict) else {}
            content = str(best.get("content", "")).strip()
            if not content:
                continue
            if kind == "punctuation":
                attaches = item.get("attaches_to") or "previous"
                if attaches in ("previous", "both") and words:
                    words[-1].text += content
                else:
                    pending_prefix += content
                continue
            if kind != "word":
                continue
            speaker = best.get("speaker")
            words.append(
                Word(
                    text=pending_prefix + content,
                    start=item.get("start_time"),
                    end=item.get("end_time"),
                    speaker=str(speaker) if speaker is not None else None,
                    confidence=best.get("confidence"),
                )
            )
            pending_prefix = ""
        return words

    @staticmethod
    async def _raise_for_status(resp: Any) -> None:
        if not 200 <= resp.status < 300:
            raise _status_error("Speechmatics", resp.status, fetching=True)


def build_adapter(name: str, settings: Settings, *, tinyasr_inference_fn: Callable[..., Any] | None = None) -> BaseProviderAdapter:
    """Construct the adapter for *name* from server-only settings."""
    if name == "tinyasr":
        return LocalTinyASRAdapter(settings, inference_fn=tinyasr_inference_fn)
    if name == "deepgram":
        if not settings.deepgram_api_key:
            raise _missing_key("Deepgram")
        return DeepgramAdapter(settings)
    if name == "speechmatics":
        if not settings.speechmatics_api_key:
            raise _missing_key("Speechmatics")
        return SpeechmaticsAdapter(settings)
    raise ProviderNotConfiguredError(
        f"unknown provider {name}",
        safe_message="ارائه‌دهندهٔ تشخیص ناشناخته است.",
    )
