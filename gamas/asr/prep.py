"""Audio preparation for server-side transcription.

Prepares the uploaded media into a 16 kHz mono WAV that the local model and the
cloud providers all accept. For video, the audio track is extracted (the video
original is *not* deleted here — retention policy owns that). Uses the project's
PyAV media worker, so the host needs no ``ffmpeg`` binary, and the worker process
group is killed on timeout.
"""

from __future__ import annotations

import array
import asyncio
import logging
from typing import Any
import math
import os
import secrets
import sys
import warnings
import wave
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

logger = logging.getLogger("gamas.asr.prep")

_audioop: Any
try:  # Python 3.11/3.12 stdlib C-accelerated RMS; safe fallback on 3.13+
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        import audioop as _audioop_module  # type: ignore[import-not-found,unused-ignore]
    _audioop = _audioop_module
except ImportError:  # pragma: no cover
    _audioop = None


def _window_rms_16bit(raw: bytes) -> float:
    """Compute RMS amplitude of 16-bit signed little-endian PCM bytes."""
    if not raw:
        return 0.0
    if _audioop is not None:
        return float(_audioop.rms(raw, 2))
    samples = array.array("h")
    samples.frombytes(raw)
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


def trim_long_silences(
    wav_path: Path,
    *,
    min_silence_sec: float = 2.0,
    keep_silence_sec: float = 0.3,
    rms_threshold: int = 300,
) -> tuple[bool, float | None]:
    """Collapse contiguous dead silences (>= *min_silence_sec*) in a 16-bit mono WAV.

    Pure-Python (no ``ffmpeg`` binary). Preserves *keep_silence_sec* of natural
    padding around every speech boundary and leaves the file untouched when less
    than 1.0 s would be removed or when the audio is mostly silent.
    Returns ``(trimmed, new_duration_seconds)``.
    """
    with wave.open(str(wav_path), "rb") as src:
        nchannels = src.getnchannels()
        sampwidth = src.getsampwidth()
        framerate = src.getframerate()
        nframes = src.getnframes()
        if nchannels != 1 or sampwidth != 2 or framerate < 8000 or nframes == 0:
            return False, None
        window_frames = max(1, framerate // 20)  # 50 ms windows
        min_silent_windows = max(2, int(round(min_silence_sec / 0.05)))
        keep_windows = max(2, int(round(keep_silence_sec / 0.05)))
        half_keep = keep_windows // 2
        if nframes < window_frames * (min_silent_windows + 2):
            return False, None

        windows: list[bytes] = []
        is_silent: list[bool] = []
        while True:
            chunk = src.readframes(window_frames)
            if not chunk:
                break
            windows.append(chunk)
            is_silent.append(_window_rms_16bit(chunk) < rms_threshold)

    total_windows = len(windows)
    if not any(not flag for flag in is_silent):
        return False, None
    keep_mask = [True] * total_windows
    idx = 0
    while idx < total_windows:
        if not is_silent[idx]:
            idx += 1
            continue
        end = idx
        while end < total_windows and is_silent[end]:
            end += 1
        run_len = end - idx
        if run_len >= min_silent_windows:
            trim_start = idx + half_keep
            trim_end = end - (keep_windows - half_keep)
            for pos in range(trim_start, trim_end):
                keep_mask[pos] = False
        idx = end

    kept_windows = sum(1 for keep in keep_mask if keep)
    removed_sec = (total_windows - kept_windows) * (window_frames / framerate)
    # Only rewrite when savings are meaningful and we aren't wiping out quiet audio.
    if removed_sec < 1.0 or kept_windows == 0 or (kept_windows / total_windows) < 0.05:
        return False, None

    tmp_path = wav_path.with_name(f"{wav_path.stem}_trim.wav")
    kept_frames = 0
    try:
        with wave.open(str(tmp_path), "wb") as dst:
            dst.setnchannels(1)
            dst.setsampwidth(2)
            dst.setframerate(framerate)
            for chunk, keep in zip(windows, keep_mask, strict=True):
                if keep:
                    dst.writeframesraw(chunk)
                    kept_frames += len(chunk) // 2
        os.replace(tmp_path, wav_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    new_duration = kept_frames / framerate
    logger.info(
        "asr_silence_trimmed original_sec=%.1f trimmed_sec=%.1f saved_sec=%.1f",
        nframes / framerate,
        new_duration,
        (nframes - kept_frames) / framerate,
    )
    return True, new_duration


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
    try:
        trimmed, new_duration = await asyncio.to_thread(trim_long_silences, target)
        if trimmed and new_duration is not None:
            duration = new_duration
    except Exception as exc:  # noqa: BLE001 - silence trimming is strictly best-effort
        logger.warning("asr_silence_trim_skipped error=%s", type(exc).__name__)
    return target, duration
