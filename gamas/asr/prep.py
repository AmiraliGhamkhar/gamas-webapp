"""Audio preparation for server-side transcription.

Prepares the uploaded media into a 16 kHz mono WAV that the local model and the
cloud providers all accept. For video, the audio track is extracted (the video
original is *not* deleted here — retention policy owns that). Uses the project's
PyAV media worker, so the host needs no ``ffmpeg`` binary, and the worker process
group is killed on timeout.
"""

from __future__ import annotations

import secrets
from pathlib import Path

from ..config import Settings
from ..media import (
    MediaToolError,
    build_extract_command,
    probe_media_many,
    run_command,
    worker_env,
)
from .errors import AsrError, MediaStorageError  # noqa: F401  (re-exported from errors)


async def prepare_audio(
    input_path: Path,
    *,
    settings: Settings,
    work_dir: Path,
    media_type: str = "audio",
) -> tuple[Path, float | None]:
    """Convert *input_path* to a 16k mono WAV; return (path, duration_seconds).

    Raises :class:`AsrError` (permanent, safe message) when the media cannot be
    decoded or exceeds the configured maximum duration.
    """
    if not input_path.is_file():
        raise MediaStorageError(
            "input media missing", safe_message="فایل رسانه‌ای یافت نشد."
        )
    try:
        probed = await probe_media_many([input_path], settings)
    except MediaToolError as exc:
        raise AsrError(
            f"media probe failed: {exc}",
            error_code="media_probe_failed",
            transient=False,
            safe_message="بررسی فایل رسانه‌ای ناموفق بود؛ فرمت پشتیبانی نمی‌شود.",
        ) from exc
    info = probed.get(str(input_path))  # results are keyed by path string
    duration = info.duration if info is not None else None
    if duration is not None and duration > settings.max_media_duration_seconds:
        raise AsrError(
            "media exceeds max duration",
            error_code="media_too_long",
            transient=False,
            safe_message="مدت زمان فایل بیش از حد مجاز است.",
        )
    if info is not None and not info.has_audio:
        raise AsrError(
            "media has no audio track",
            error_code="media_no_audio",
            transient=False,
            safe_message="فایل رسانه‌ای فاقد صدا است.",
        )
    work_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = work_dir / f"prep_{secrets.token_hex(8)}.wav"
    command = build_extract_command(input_path, target, output_format="wav")
    try:
        returncode, _stdout, stderr = await run_command(
            command,
            settings.media_timeout,
            label="media_worker:asr-prep",
            env=worker_env(),
        )
    except MediaToolError as exc:
        target.unlink(missing_ok=True)
        raise AsrError(
            f"audio preparation failed: {exc}",
            error_code="media_prepare_failed",
            transient=False,
            safe_message="آماده‌سازی صوت برای تشخیص ناموفق بود.",
        ) from exc
    if returncode != 0:
        if target.exists():
            target.unlink(missing_ok=True)
        snippet = (stderr or "")[:300].replace("\n", " ")
        raise AsrError(
            f"audio extraction exited {returncode}: {snippet}",
            error_code="media_prepare_failed",
            transient=False,
            safe_message="آماده‌سازی صوت برای تشخیص ناموفق بود.",
        )
    if not target.is_file() or target.stat().st_size == 0:
        raise AsrError(
            "audio preparation produced no output",
            error_code="media_prepare_failed",
            transient=False,
            safe_message="آماده‌سازی صوت خروجی معتبری نداشت.",
        )
    return target, duration
