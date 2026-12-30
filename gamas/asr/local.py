"""The local model: availability, its single cross-process slot, and inference."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from contextlib import suppress
from pathlib import Path
from typing import Any

from ..config import Settings
from ..media import TINYASR_MEMORY_BYTES, run_command, worker_env
from .errors import AsrError
from .tinyasr_runner import MODEL, RUNTIMES, VAD

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX development hosts
    fcntl = None  # type: ignore[assignment]


def local_available(settings: Settings) -> bool:
    """TinyASR is enabled and its runtime and model files are on this host."""
    if "tinyasr" not in settings.asr_providers:
        return False
    if importlib.util.find_spec("wasmtime") is None:
        return False
    root = settings.tinyasr_model_dir
    return all((root / name).is_file() for name in (*RUNTIMES, MODEL, VAD))


class LocalSlot:
    """At most one local transcription per host; released if the process dies."""

    def __init__(self, media_dir: Path) -> None:
        self._path = media_dir / "local_asr.lock"
        self._fd: int | None = None

    def try_acquire(self) -> bool:
        if self._fd is not None:
            return True
        fd = os.open(self._path, os.O_RDWR | os.O_CREAT, 0o600)
        if fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                return False
        self._fd = fd
        return True

    def release(self) -> None:
        if self._fd is not None:
            with suppress(OSError):
                os.close(self._fd)
            self._fd = None


async def tinyasr_inference(
    audio_path: Path, *, language: str, model: str, settings: Settings, model_dir: Path
) -> dict[str, Any]:
    code, stdout, stderr = await run_command(
        [sys.executable, "-m", "gamas.asr.tinyasr_runner",
         str(audio_path), str(model_dir), language],
        settings.asr_external_request_timeout,
        label="tinyasr",
        env=worker_env(),
        memory_limit_bytes=TINYASR_MEMORY_BYTES,
    )
    if code != 0:
        raise AsrError(
            f"TinyASR exited {code}: {stderr.strip()[-300:]}",
            error_code="transcription_failed",
            transient=False,
            safe_message="تبدیل گفتار به متن روی سرور ناموفق بود.",
        )
    result: dict[str, Any] = json.loads(stdout)
    if not result.get("words"):
        raise AsrError(
            "no speech recognised",
            error_code="no_speech",
            transient=False,
            safe_message="گفتاری در این فایل تشخیص داده نشد.",
        )
    return result
