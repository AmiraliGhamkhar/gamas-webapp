"""Owner-scoped private media storage: resumable assembly + safe retention.

All media lives under a single ``root`` that is configured to sit *outside* the
web root. Every path is resolved and traversal-checked against ``root``; files
are written with restrictive permissions (``0o600``/``0o700``). Chunks are never
buffered into a single in-memory blob during upload — they are appended to
per-chunk part files and streamed/concutt together on commit.

Retention rules (see task req. 6):
* Audio is kept privately and indefinitely by default.
* For video, the original is deleted only *after* the audio has been extracted
  and its durable retention verified; the original is never deleted while it is
  the only valid copy.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Iterable

from .errors import MediaStorageError

#: Subdirectories under the storage root. None of these is ever served directly.
_UPLOADS = "uploads"
_COMMITTED = "committed"
_AUDIO = "audio"


def _require_inside(root: Path, candidate: Path) -> Path:
    """Resolve ``candidate`` and ensure it stays within ``root``."""
    root_resolved = root.resolve()
    resolved = (root_resolved / candidate).resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError as exc:  # pragma: no cover - defensive
        raise MediaStorageError(
            "path escapes storage root",
            safe_message="مسیر ذخیره‌سازی نامعتبر است.",
        ) from exc
    return resolved


def _safe_mkdir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Best-effort: some filesystems ignore mkdir mode with umask.
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _safe_write_file(target: Path, data: bytes, *, mode: int = 0o600) -> None:
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = target.with_name(f".{target.name}.{os.urandom(6).hex()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


class MediaStorage:
    """Filesystem operations for private media and retained audio."""

    def __init__(self, root: Path) -> None:
        self._root = Path(root).resolve()
        _safe_mkdir(self._root)

    @property
    def root(self) -> Path:
        return self._root

    # -- resumable upload ------------------------------------------------
    def upload_dir(self, user_id: int, upload_id: str) -> Path:
        return _require_inside(self._root, Path(_UPLOADS) / str(user_id) / upload_id)

    def chunk_part_path(self, user_id: int, upload_id: str, index: int) -> Path:
        return self.upload_dir(user_id, upload_id) / f"{int(index)}.part"

    def meta_path(self, user_id: int, upload_id: str) -> Path:
        return self.upload_dir(user_id, upload_id) / ".meta.json"

    def committed_path(self, user_id: int, upload_id: str, filename: str) -> Path:
        safe = self._safe_filename(filename) or "media"
        return _require_inside(
            self._root, Path(_COMMITTED) / str(user_id) / f"{upload_id}__{safe}"
        )

    def ingest_report_path(self, user_id: int, upload_id: str) -> Path:
        """Private sidecar with what ingestion could not read (see ingest_warnings).

        It sits beside the committed file under the ``<upload_id>__`` prefix, so
        :meth:`remove_upload` deletes it with the upload. Accepted uploads never
        carry a ``.json`` extension, so the name cannot collide with one.
        """
        return _require_inside(
            self._root, Path(_COMMITTED) / str(user_id) / f"{upload_id}__ingest-report.json"
        )

    def write_ingest_report(self, user_id: int, upload_id: str, data: bytes) -> None:
        target = self.ingest_report_path(user_id, upload_id)
        _safe_mkdir(target.parent)
        _safe_write_file(target, data)

    def read_ingest_report(self, user_id: int, upload_id: str, limit: int) -> bytes:
        target = self.ingest_report_path(user_id, upload_id)
        try:
            with target.open("rb") as handle:
                return handle.read(limit + 1)
        except FileNotFoundError:
            return b""

    def audio_path(self, user_id: int, asset_id: int, ext: str) -> Path:
        ext = (ext or "wav").strip().lstrip(".").lower()
        if ext not in {"wav", "opus", "ogg", "mp3", "m4a", "flac"}:
            ext = "wav"
        return _require_inside(
            self._root, Path(_AUDIO) / str(user_id) / f"{int(asset_id)}.{ext}"
        )

    @staticmethod
    def _safe_filename(name: str) -> str:
        name = (name or "").strip()
        # Strip directory components and control characters; keep a short base.
        base = name.split("/")[-1].split("\\")[-1]
        allowed = []
        for ch in base:
            if ch.isalnum() or ch in "._-":
                allowed.append(ch)
        out = "".join(allowed)[:120]
        return out

    def write_chunk_part(
        self, user_id: int, upload_id: str, index: int, data: bytes
    ) -> int:
        """Write one chunk part atomically; return number of bytes written."""
        directory = self.upload_dir(user_id, upload_id)
        _safe_mkdir(directory)
        _safe_write_file(self.chunk_part_path(user_id, upload_id, index), data)
        return len(data)

    def list_chunk_parts(self, user_id: int, upload_id: str) -> set[int]:
        directory = self.upload_dir(user_id, upload_id)
        if not directory.is_dir():
            return set()
        parts: set[int] = set()
        for entry in directory.iterdir():
            if entry.name.endswith(".part") and entry.name[:-5].isdigit():
                parts.add(int(entry.name[:-5]))
        return parts

    def received_bytes(self, user_id: int, upload_id: str) -> int:
        return sum(
            self.chunk_part_path(user_id, upload_id, i).stat().st_size
            for i in self.list_chunk_parts(user_id, upload_id)
        )

    def commit_upload(
        self,
        user_id: int,
        upload_id: str,
        *,
        total_chunks: int,
        filename: str,
        expected_size: int | None = None,
        expected_sha256: str | None = None,
    ) -> Path:
        """Concatenate chunk parts into the committed media file (streamed).

        Verifies chunk count, optional total size and SHA-256. Never loads the
        whole file into memory: parts are copied into the target in order.
        """
        self.upload_dir(user_id, upload_id)  # rejects ids that escape the storage root
        present = self.list_chunk_parts(user_id, upload_id)
        expected = set(range(total_chunks))
        missing = expected - present
        if missing:
            raise MediaStorageError(
                f"missing chunks {sorted(missing)[:20]}",
                safe_message="بخش‌هایی از بارگذاری دریافت نشده‌اند.",
            )
        target = self.committed_path(user_id, upload_id, filename)
        _safe_mkdir(target.parent)
        tmp = target.with_name(f".{target.name}.{os.urandom(6).hex()}.tmp")
        digest = hashlib.sha256()
        total = 0
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as fh:
                for i in range(total_chunks):
                    part = self.chunk_part_path(user_id, upload_id, i)
                    with part.open("rb") as src:
                        while True:
                            buf = src.read(1024 * 1024)
                            if not buf:
                                break
                            fh.write(buf)
                            digest.update(buf)
                            total += len(buf)
        except BaseException:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        if expected_size is not None and total != expected_size:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise MediaStorageError(
                f"size mismatch: got {total}, expected {expected_size}",
                safe_message="حجم فایل نهایی با مقدار انتظار‌رفته مطابقت ندارد.",
            )
        if expected_sha256 is not None and digest.hexdigest() != expected_sha256:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise MediaStorageError(
                "checksum mismatch on commit",
                safe_message="بررسی یکپارچگی فایل ناموفق بود.",
            )
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
        return target

    def remove_upload(self, user_id: int, upload_id: str) -> None:
        """Delete all on-disk artifacts for an upload (temp + committed)."""
        for base in (Path(_UPLOADS) / str(user_id) / upload_id,):
            directory = _require_inside(self._root, base)
            if directory.is_dir():
                for entry in directory.iterdir():
                    try:
                        entry.unlink()
                    except OSError:
                        pass
                try:
                    directory.rmdir()
                except OSError:
                    pass
        committed_dir = _require_inside(self._root, Path(_COMMITTED) / str(user_id))
        if committed_dir.is_dir():
            for entry in committed_dir.iterdir():
                if entry.name.startswith(f"{upload_id}__"):
                    try:
                        entry.unlink()
                    except OSError:
                        pass

    def delete_committed_original(self, path: Path) -> None:
        """Delete a committed *original* media file (video original only).

        The caller MUST have already verified that the retained audio copy
        exists and is intact. This guard is the second line of defence.
        """
        resolved = _require_inside(self._root, path)
        if not resolved.is_file():
            return
        try:
            os.chmod(resolved, 0o600)
            resolved.unlink()
        except OSError as exc:
            raise MediaStorageError(
                f"cannot delete original: {exc}",
                safe_message="حذف نسخهٔ اصلی فایل امکان‌پذیر نیست.",
            ) from exc

    def write_audio_asset(
        self, user_id: int, asset_id: int, data: bytes, *, ext: str = "wav"
    ) -> Path:
        """Persist the retained audio copy with restrictive permissions."""
        target = self.audio_path(user_id, asset_id, ext)
        _safe_mkdir(target.parent)
        _safe_write_file(target, data, mode=0o600)
        return target

    def place_audio_asset_from_file(
        self, user_id: int, asset_id: int, src_path: Path, *, ext: str = "wav"
    ) -> tuple[Path, str, int]:
        """Stream *src_path* into the retained audio location (no full load).

        Returns ``(target_path, sha256_hex, byte_size)`` computed in a single
        streaming pass so the prepared audio is never buffered entirely in RAM.
        """
        target = self.audio_path(user_id, asset_id, ext)
        _safe_mkdir(target.parent)
        tmp = target.with_name(f".{target.name}.{os.urandom(6).hex()}.tmp")
        digest = hashlib.sha256()
        total = 0
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as out, src_path.open("rb") as src:
                while True:
                    buf = src.read(1024 * 1024)
                    if not buf:
                        break
                    out.write(buf)
                    digest.update(buf)
                    total += len(buf)
            os.chmod(tmp, 0o600)
            os.replace(tmp, target)
        except BaseException:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return target, digest.hexdigest(), total

    def read_audio_asset(self, path: Path) -> bytes:
        resolved = _require_inside(self._root, path)
        if not resolved.is_file():
            raise MediaStorageError(
                "audio asset missing", safe_message="فایل صوتی یافت نشد."
            )
        return resolved.read_bytes()

    def delete_audio_asset(self, path: Path) -> None:
        resolved = _require_inside(self._root, path)
        if resolved.is_file():
            try:
                resolved.unlink()
            except OSError as exc:  # pragma: no cover - defensive
                raise MediaStorageError(
                    f"cannot delete audio: {exc}",
                    safe_message="حذف فایل صوتی امکان‌پذیر نیست.",
                ) from exc

    def free_bytes(self) -> int:
        try:
            st = os.statvfs(self._root)
            return st.f_bavail * st.f_frsize
        except OSError:
            return 0

    def iter_user_files(self, user_id: int) -> Iterable[Path]:
        for base in (_UPLOADS, _COMMITTED, _AUDIO):
            directory = _require_inside(self._root, Path(base) / str(user_id))
            if directory.is_dir():
                for entry in directory.iterdir():
                    if entry.is_file():
                        yield entry
