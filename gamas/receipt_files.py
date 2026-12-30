"""Private payment-receipt file validation and image normalization."""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import stat
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

MAX_RECEIPT_IMAGE_PIXELS = 12_000_000


def _is_safe_receipt_path(receipt_dir: Path, receipt_path: str | Path) -> bool:
    """True when *receipt_path* is a single-link regular file in *receipt_dir*."""
    try:
        base = receipt_dir.resolve(strict=True)
        raw = Path(receipt_path)
        raw_stat = raw.lstat()
        if not stat.S_ISREG(raw_stat.st_mode) or raw_stat.st_nlink != 1:
            return False
        target = raw.resolve(strict=True)
        target.relative_to(base)
        resolved_stat = target.stat()
    except (OSError, RuntimeError, ValueError):
        return False
    return stat.S_ISREG(resolved_stat.st_mode) and resolved_stat.st_nlink == 1

def _receipt_image_signature(path: Path, *, max_bytes: int) -> bool:
    """Check a stored receipt's size and image signature without modifying it."""
    try:
        size = path.stat().st_size
        if size < 8 or size > max_bytes:
            return False
        with path.open("rb") as source:
            header = source.read(16)
        return (
            header.startswith(b"\xff\xd8\xff")
            or header.startswith(b"\x89PNG\r\n\x1a\n")
            or (header.startswith(b"RIFF") and len(header) >= 12 and header[8:12] == b"WEBP")
        )
    except OSError:
        return False

def _normalize_receipt_image(path: Path, *, max_bytes: int) -> bool:
    """Validate and re-encode a JPEG/PNG/WebP receipt as a clean JPEG."""
    temp_path: Path | None = None
    try:
        if not _receipt_image_signature(path, max_bytes=max_bytes):
            return False

        from PIL import Image

        with Image.open(path) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                return False
            width, height = image.size
            if width <= 0 or height <= 0 or width * height > MAX_RECEIPT_IMAGE_PIXELS:
                return False
            image.verify()
        with Image.open(path) as image:
            width, height = image.size
            if width <= 0 or height <= 0 or width * height > MAX_RECEIPT_IMAGE_PIXELS:
                return False
            image.load()
            if image.mode in {"RGBA", "LA"} or "transparency" in image.info:
                rgba = image.convert("RGBA")
                clean = Image.new("RGB", rgba.size, "white")
                clean.paste(rgba, mask=rgba.getchannel("A"))
            else:
                clean = image.convert("RGB")
            fd, temp_name = tempfile.mkstemp(
                prefix=f".{path.name}.", suffix=".jpg.tmp", dir=path.parent
            )
            os.close(fd)
            temp_path = Path(temp_name)
            clean.save(temp_path, format="JPEG", quality=90, optimize=True)
            os.chmod(temp_path, 0o600)
        if temp_path.stat().st_size > max_bytes:
            return False
        os.replace(temp_path, path)
        temp_path = None
        os.chmod(path, 0o600)
        return True
    except ImportError:
        logger.error("receipt image normalization failed: Pillow unavailable")
        return False
    except (OSError, ValueError, SyntaxError) as exc:
        logger.warning("receipt image normalization rejected: %s", type(exc).__name__)
        return False
    except Exception as exc:
        logger.warning("receipt image normalization unexpected error: %s", type(exc).__name__)
        return False
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _receipt_name(payment_id: int) -> str:
    """``receipt-<payment>-<random>.jpg``: the shape the retention sweep owns."""
    if isinstance(payment_id, bool) or int(payment_id) <= 0:
        raise ValueError("payment_id must be a positive integer")
    return f"receipt-{int(payment_id)}-{secrets.token_hex(8)}.jpg"


def ensure_private_receipt_dir(receipt_dir: Path) -> Path:
    """Create the private receipt root (``0700``) and return it resolved."""
    receipt_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(receipt_dir, 0o700)
    except OSError:
        pass
    return receipt_dir.resolve(strict=True)


def store_receipt_upload(
    receipt_dir: Path, payment_id: int, data: bytes, *, max_bytes: int
) -> tuple[Path, str] | None:
    """Validate, canonically re-encode and privately store one uploaded receipt.

    Returns ``(stored_path, sha256_of_upload)`` or ``None`` when the bytes are
    not a bounded JPEG/PNG/WebP image. The file is created exclusively with
    ``0600`` inside the private receipt root and removed again on any failure,
    so a refused upload never leaves a partial file behind. Blocking work: call
    it from a WSGI worker thread or ``fileio.run_file_io``, never an event loop.
    """
    if not data or len(data) > max_bytes:
        return None
    digest = hashlib.sha256(data).hexdigest()
    base = ensure_private_receipt_dir(receipt_dir)
    # Keep the configured spelling of the root (not the resolved one) so the
    # stored path matches what the retention sweep's ``glob`` yields.
    path = receipt_dir / _receipt_name(payment_id)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        if _normalize_receipt_image(path, max_bytes=max_bytes) and _is_safe_receipt_path(base, path):
            return path, digest
    except OSError:
        pass
    discard_receipt(path)
    return None


def discard_receipt(path: Path | str) -> None:
    """Best-effort removal of a stored receipt that will not be referenced."""
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


def read_receipt_for_review(
    receipt_dir: Path, receipt_path: str | None, *, max_bytes: int
) -> bytes | None:
    """The stored receipt's bytes for an authorized reviewer, or ``None``.

    Only a single-link regular file inside the private root whose signature is
    still an image is ever read; anything else (moved, expired, swapped for a
    link) answers ``None`` instead of following the stored path.
    """
    if not receipt_path:
        return None
    path = Path(receipt_path)
    if not path.is_absolute():
        path = receipt_dir / path
    try:
        if not receipt_dir.is_dir() or not _is_safe_receipt_path(receipt_dir, path):
            return None
        if not _receipt_image_signature(path, max_bytes=max_bytes):
            return None
        return path.read_bytes()
    except OSError:
        return None
