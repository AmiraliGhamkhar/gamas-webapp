"""Audio preparation for server-side transcription.

Prepares the uploaded media into a 16 kHz mono WAV that the local model and the
cloud providers all accept. For video, the audio track is extracted (the video
original is *not* deleted here — retention policy owns that). Runs ``ffmpeg`` via
the project's shell-free :func:`gamas.media.run_command`, which kills the process
group on timeout so a huge/transcoded job can never hang the worker.

Memory is bounded: ``ffmpeg`` streams the conversion; nothing here loads the
whole recording into RAM.
"""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

from ..config import Settings
from ..media import MediaToolError, probe_media_many, run_command
from .errors import AsrError, MediaStorageError  # noqa: F401  (re-exported from errors)
from .models import normalize_language


def _build_ffmpeg_command(input_path: Path, output_path: Path) -> list[str]:
    # -y overwrite, -vn drop video, -ac 1 mono, -ar 16000 16k, -f wav.
    return [
        "ffmpeg",
        "-y",
        "-nostdin",
        "-i",
        str(input_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "wav",
        str(output_path),
    ]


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
    info = probed.get(input_path)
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
    command = _build_ffmpeg_command(input_path, target)
    try:
        returncode, _stdout, stderr = await run_command(
            command,
            settings.media_timeout,
            label="ffmpeg-asr-prep",
        )
    except MediaToolError as exc:
        if target.exists():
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
            f"ffmpeg exited {returncode}: {snippet}",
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
