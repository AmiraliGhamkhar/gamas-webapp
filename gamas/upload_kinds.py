"""Any-input booklet uploads: what a file is, decided by its bytes.

The upload area accepts four kinds of study material:

* ``audio``        — a recording (mp3, m4a, wav, ogg, opus, flac, aac).
* ``video``        — a recorded lecture (mp4, mkv, mov, webm, avi, m4v).
* ``document``     — PDF (text layer), DOCX, TXT, MD, ODT, RTF, HTML, EPUB.
* ``presentation`` — PowerPoint pptx (legacy ppt is converted by ppt2pptx).

The extension only picks the *claimed* kind. Media is validated by decoding it
(PyAV probe in the media worker); documents and decks are validated here by
magic bytes and, for ZIP packages (OOXML, ODF, EPUB), by a bounded scan of the
central directory that refuses archive bombs (entry count, total unpacked size
and compression ratio) before any parser opens the package. A file whose bytes
do not match its extension is refused, never "fixed up".

Everything here is blocking and bounded (a few KiB of the head plus the ZIP
central directory); callers run it through :func:`gamas.fileio.run_file_io`.
"""

from __future__ import annotations

import posixpath
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

KIND_AUDIO = "audio"
KIND_VIDEO = "video"
KIND_DOCUMENT = "document"
KIND_PRESENTATION = "presentation"
MEDIA_KINDS = frozenset({KIND_AUDIO, KIND_VIDEO})
ALL_KINDS = (KIND_AUDIO, KIND_VIDEO, KIND_DOCUMENT, KIND_PRESENTATION)

#: extension -> (kind, format). The format of a document is confirmed by
#: :func:`sniff_upload`; media formats are confirmed by decoding.
EXTENSIONS: dict[str, tuple[str, str]] = {
    ".mp3": (KIND_AUDIO, "mp3"), ".wav": (KIND_AUDIO, "wav"), ".m4a": (KIND_AUDIO, "m4a"),
    ".aac": (KIND_AUDIO, "aac"), ".ogg": (KIND_AUDIO, "ogg"), ".oga": (KIND_AUDIO, "ogg"),
    ".opus": (KIND_AUDIO, "opus"), ".flac": (KIND_AUDIO, "flac"),
    ".mp4": (KIND_VIDEO, "mp4"), ".m4v": (KIND_VIDEO, "mp4"), ".mov": (KIND_VIDEO, "mov"),
    ".mkv": (KIND_VIDEO, "mkv"), ".webm": (KIND_VIDEO, "webm"), ".avi": (KIND_VIDEO, "avi"),
    ".pdf": (KIND_DOCUMENT, "pdf"), ".docx": (KIND_DOCUMENT, "docx"),
    ".txt": (KIND_DOCUMENT, "txt"), ".md": (KIND_DOCUMENT, "md"),
    ".markdown": (KIND_DOCUMENT, "md"), ".odt": (KIND_DOCUMENT, "odt"),
    ".rtf": (KIND_DOCUMENT, "rtf"), ".html": (KIND_DOCUMENT, "html"),
    ".htm": (KIND_DOCUMENT, "html"), ".epub": (KIND_DOCUMENT, "epub"),
    ".pptx": (KIND_PRESENTATION, "pptx"), ".ppt": (KIND_PRESENTATION, "ppt"),
}

#: Known formats that are refused with a specific "convert it" message.
REFUSED_EXTENSIONS: dict[str, tuple[str, str]] = {
    ".doc": ("legacy_word", "قالب قدیمی Word (doc) پشتیبانی نمی‌شود؛ فایل را در Word با قالب docx ذخیره کنید."),
    ".odp": ("unsupported_presentation", "قالب ODP پشتیبانی نمی‌شود؛ ارائه را با قالب pptx ذخیره کنید."),
    ".pps": ("unsupported_presentation", "این قالب ارائه پشتیبانی نمی‌شود؛ ارائه را با قالب pptx ذخیره کنید."),
    ".ppsx": ("unsupported_presentation", "این قالب ارائه پشتیبانی نمی‌شود؛ ارائه را با قالب pptx ذخیره کنید."),
}

#: ZIP package bounds for documents (OOXML/ODF/EPUB). Decks reuse the entry cap
#: and ratio, with the operator's PRESENTATION_MAX_UNPACKED_BYTES as the size.
MAX_PACKAGE_ENTRIES = 10_000
MAX_DOCUMENT_UNPACKED_BYTES = 256 * 1024 * 1024
#: Highest accepted uncompressed:compressed ratio. Real XML compresses ~10-30x;
#: crafted bombs reach 1000x+. Small members are exempt (tiny files can have
#: extreme ratios legitimately), the package total is not.
MAX_COMPRESSION_RATIO = 200
RATIO_EXEMPT_BYTES = 1024 * 1024

_HEAD_BYTES = 8192
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ODT_MIMETYPE = b"application/vnd.oasis.opendocument.text"
_EPUB_MIMETYPE = b"application/epub+zip"


class UploadRejected(ValueError):
    """A file the any-input flow refuses; ``message`` is safe Persian text."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class PackageLimits:
    max_entries: int = MAX_PACKAGE_ENTRIES
    max_unpacked_bytes: int = MAX_DOCUMENT_UNPACKED_BYTES
    max_ratio: int = MAX_COMPRESSION_RATIO


def classify_extension(filename: str) -> tuple[str, str]:
    """``(kind, format)`` claimed by the file name, or :class:`UploadRejected`."""
    suffix = Path(filename or "").suffix.lower()
    refused = REFUSED_EXTENSIONS.get(suffix)
    if refused is not None:
        raise UploadRejected(*refused)
    claimed = EXTENSIONS.get(suffix)
    if claimed is None:
        raise UploadRejected("unsupported_media_type", "این نوع فایل پشتیبانی نمی‌شود.")
    return claimed


def extensions_by_kind() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {kind: [] for kind in ALL_KINDS}
    for suffix, (kind, _fmt) in EXTENSIONS.items():
        out[kind].append(suffix)
    return {kind: sorted(values) for kind, values in out.items()}


def _mismatch() -> UploadRejected:
    return UploadRejected(
        "content_mismatch",
        "محتوای فایل با پسوند آن هم‌خوانی ندارد؛ فایل اصلی را بدون تغییر پسوند بارگذاری کنید.",
    )


def check_zip_package(path: Path, limits: PackageLimits) -> list[str]:
    """Refuse a malformed or bomb-shaped ZIP; return its member names.

    Only the central directory is read. The advertised entry count and
    directory size are bounded before :class:`zipfile.ZipFile` builds its index.
    """
    from .presentations import PresentationError, _preflight_zip_directory

    bomb = UploadRejected("archive_too_large", "حجم بازشدهٔ این فایل بیش از حد مجاز است و پردازش نشد.")
    try:
        _preflight_zip_directory(path)
    except PresentationError as exc:
        raise bomb from exc
    if not zipfile.is_zipfile(path):
        raise _mismatch()
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, EOFError) as exc:
        raise UploadRejected("unreadable_document", "ساختار فایل قابل‌خواندن نیست یا آسیب دیده است.") from exc
    if len(infos) > limits.max_entries:
        raise bomb
    total = compressed = 0
    names: list[str] = []
    for info in infos:
        name = info.filename.replace("\\", "/")
        if name.startswith("/") or ".." in PurePosixPath(name).parts:
            raise UploadRejected("unreadable_document", "فایل شامل مسیر نامعتبر است و پردازش نشد.")
        if info.flag_bits & 1:
            raise UploadRejected("encrypted_document", "فایل رمزدار است؛ نسخهٔ بدون رمز را بارگذاری کنید.")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise UploadRejected("unreadable_document", "روش فشرده‌سازی این فایل پشتیبانی نمی‌شود.")
        if info.file_size < 0 or info.compress_size < 0:
            raise UploadRejected("unreadable_document", "ساختار فایل قابل‌خواندن نیست یا آسیب دیده است.")
        if info.file_size > RATIO_EXEMPT_BYTES and (
            info.compress_size == 0 or info.file_size > info.compress_size * limits.max_ratio
        ):
            raise bomb
        total += info.file_size
        compressed += info.compress_size
        if total > limits.max_unpacked_bytes:
            raise bomb
        names.append(name)
    if total > RATIO_EXEMPT_BYTES and total > max(1, compressed) * limits.max_ratio:
        raise bomb
    return names


def _read_zip_member_head(path: Path, name: str, limit: int) -> bytes:
    with zipfile.ZipFile(path) as archive, archive.open(name) as member:
        return member.read(limit)


def _looks_like_text(head: bytes) -> bool:
    if head.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")):
        return True
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as exc:
        # A multi-byte sequence may be cut at the end of the sniffed window.
        return exc.start >= len(head) - 3
    return True


def _sniff_zip(path: Path, fmt: str, limits: PackageLimits) -> None:
    names = set(check_zip_package(path, limits))
    if fmt == "docx":
        ok = "word/document.xml" in names and "[Content_Types].xml" in names
    elif fmt == "pptx":
        ok = "ppt/presentation.xml" in names and "[Content_Types].xml" in names
    elif fmt in {"odt", "epub"}:
        expected = _ODT_MIMETYPE if fmt == "odt" else _EPUB_MIMETYPE
        ok = "mimetype" in names and _read_zip_member_head(path, "mimetype", 128).strip() == expected
    else:
        ok = False
    if not ok:
        raise _mismatch()


def sniff_upload(
    path: Path,
    fmt: str,
    *,
    document_limits: PackageLimits | None = None,
    presentation_limits: PackageLimits | None = None,
) -> str:
    """Confirm a document/deck ``fmt`` from its bytes; return the format.

    Raises :class:`UploadRejected` for a mismatch, an archive bomb or an
    encrypted package. Media formats are not handled here (they are decoded).
    """
    with path.open("rb") as handle:
        head = handle.read(_HEAD_BYTES)
    if not head:
        raise UploadRejected("empty_file", "فایل خالی است.")
    if fmt == "pdf":
        if b"%PDF-" not in head[:1024]:
            raise _mismatch()
        return fmt
    if fmt == "ppt":
        if not head.startswith(_OLE_MAGIC):
            raise _mismatch()
        return fmt
    if fmt in {"docx", "odt", "epub", "pptx"}:
        if not head.startswith(b"PK\x03\x04"):
            raise _mismatch()
        limits = (presentation_limits if fmt == "pptx" else document_limits) or PackageLimits()
        _sniff_zip(path, fmt, limits)
        return fmt
    if fmt == "rtf":
        if not head.lstrip(b"\xef\xbb\xbf").startswith(b"{\\rtf"):
            raise _mismatch()
        return fmt
    if fmt in {"txt", "md", "html"}:
        if head.startswith((b"%PDF-", b"PK\x03\x04", _OLE_MAGIC)) or not _looks_like_text(head):
            raise _mismatch()
        return fmt
    raise UploadRejected("unsupported_media_type", "این نوع فایل پشتیبانی نمی‌شود.")


#: Legacy PowerPoint binary records (MS-PPT): the document-level sound
#: collection and the embedded sound inside it.
_PPT_DOCUMENT = 0x03E8
_PPT_SOUND_COLLECTION = 0x07E4
_PPT_SOUND = 0x07E6


def legacy_presentation_has_audio(path: Path, *, max_bytes: int) -> bool:
    """True when a legacy ``.ppt`` embeds sound (narration or other audio).

    The legacy converter drops embedded sound, so such a deck can never have
    its narration transcribed; admission refuses it with a "save as pptx"
    message instead of silently building a booklet without the narration.
    Only the document container's sound collection is read (bounded by the
    upload cap); a file the scanner cannot parse reports ``False`` and is left
    to the worker's converter, which refuses unreadable decks itself.
    """
    import struct

    from ppt2pptx.cfb import CompoundFile, Limits
    from ppt2pptx.errors import Ppt2PptxError
    from ppt2pptx.ppt import records

    try:
        compound = CompoundFile.from_path(
            path, Limits(max_input_bytes=max_bytes, max_stream_bytes=max_bytes)
        )
        stream = compound.open_stream("PowerPoint Document")
        for record in records(stream):
            if record.type != _PPT_DOCUMENT:
                continue
            for child in records(record.payload):
                if child.type == _PPT_SOUND_COLLECTION and any(
                    sound.type == _PPT_SOUND for sound in records(child.payload)
                ):
                    return True
    except (Ppt2PptxError, struct.error, KeyError, ValueError, IndexError, OSError):
        return False
    return False


def presentation_has_media(path: Path, fmt: str) -> bool:
    """True when a pptx package carries embedded audio/video parts.

    A cheap central-directory check used at admission to decide whether the
    deck needs speech recognition. A legacy ``ppt`` never reaches recognition
    (its converter drops embedded sound; see
    :func:`legacy_presentation_has_audio`), so it reports ``False`` here.
    """
    if fmt != "pptx":
        return False
    from .presentations import media_kind

    with zipfile.ZipFile(path) as archive:
        return any(
            name.startswith("ppt/media/") and media_kind(posixpath.basename(name)) is not None
            for name in archive.namelist()
        )
