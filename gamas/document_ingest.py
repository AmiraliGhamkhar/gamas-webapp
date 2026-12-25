"""Document → booklet source text, extracted in a bounded child process.

The any-input upload flow turns PDF (text layer), DOCX, TXT/MD, ODT, RTF,
HTML and EPUB files into the plain UTF-8 text the booklet pipeline consumes.

Rules (see AGENTS.md):

* **Text layer only.** No OCR: a scanned/image-only PDF is refused with a clear
  Persian message (:data:`gamas.messages.DOCUMENT_SCANNED_NOTICE`). A PDF where
  only a minority of pages has no text layer is accepted, but those pages are
  counted and reported (:class:`DocumentText.image_only_pages`) so the job can
  warn the user instead of skipping them silently.
* **Bounded.** Page count, extracted characters, ZIP entry count, unpacked size
  and compression ratio are all capped; anything over a cap is refused with a
  message naming the cap, never silently truncated.
* **Isolated.** Parsers run in ``python -m gamas.document_ingest`` with a fixed
  argument vector (no shell), an address-space limit and a wall-clock timeout
  enforced by :func:`gamas.media.run_command`, which kills the whole process
  group. A crafted file can exhaust the child, never the worker.

The synchronous :func:`extract_booklet_text` is the child's implementation and
is what the tests exercise directly.
"""

from __future__ import annotations

import argparse
import codecs
import json
import os
import posixpath
import re
import secrets
import sys
import zipfile
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable
from urllib.parse import unquote

from .doc_extract import (
    DocExtractError,
    PdfPageLimitError,
    ScannedPdfError,
    _clean_block,
    extract_document,
)
from .ingest_warnings import MAX_REPORTED_PAGES
from .messages import DOCUMENT_SCANNED_NOTICE
from .textnorm import to_persian_digits
from .upload_kinds import PackageLimits, UploadRejected, check_zip_package

if TYPE_CHECKING:
    from .config import Settings

MODULE = "gamas.document_ingest"
#: Address-space ceiling for the extraction child (POSIX only).
CHILD_MEMORY_LIMIT_BYTES = 1536 * 1024 * 1024
#: Exit status for a refusal whose JSON ``{code, message}`` is on stdout.
EXIT_REJECTED = 3
DOCUMENT_FORMATS = frozenset({"pdf", "docx", "txt", "md", "odt", "rtf", "html", "epub"})


class DocumentRejected(DocExtractError):
    """A document the flow refuses; ``str(exc)`` is the safe Persian message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class DocumentText:
    """Extracted booklet source plus what the text layer could not cover.

    ``image_only_pages`` lists (at most :data:`MAX_REPORTED_PAGES`) 1-based
    page numbers that had no text layer and contributed nothing;
    ``image_only_count`` is the exact number of such pages.
    """

    text: str
    image_only_pages: tuple[int, ...] = ()
    image_only_count: int = 0
    page_count: int = 0

    def report(self) -> dict[str, Any]:
        return {
            "image_only_pages": list(self.image_only_pages[:MAX_REPORTED_PAGES]),
            "image_only_count": int(self.image_only_count),
            "page_count": int(self.page_count),
        }

    @classmethod
    def from_report(cls, text: str, report: Any) -> DocumentText:
        """Rebuild from the child's JSON report; anything malformed is dropped."""
        if not isinstance(report, dict):
            return cls(text)
        raw_pages = report.get("image_only_pages")
        pages = tuple(
            int(page) for page in (raw_pages if isinstance(raw_pages, list) else [])
            if isinstance(page, int) and not isinstance(page, bool) and page > 0
        )[:MAX_REPORTED_PAGES]
        count = report.get("image_only_count")
        page_count = report.get("page_count")
        return cls(
            text,
            pages,
            max(len(pages), count if isinstance(count, int) and count >= 0 else 0),
            page_count if isinstance(page_count, int) and page_count >= 0 else 0,
        )


@dataclass(frozen=True, slots=True)
class DocumentLimits:
    max_pages: int = 500
    max_chars: int = 600_000
    package: PackageLimits = PackageLimits()

    @classmethod
    def from_settings(cls, settings: Settings) -> DocumentLimits:
        return cls(
            max_pages=int(settings.document_max_pages),
            max_chars=int(settings.document_max_chars),
        )


# --------------------------------------------------------------------------
# decoding helpers
# --------------------------------------------------------------------------
def _encoding_refused() -> DocumentRejected:
    return DocumentRejected(
        "document_encoding",
        "کدگذاری متن این فایل شناخته نشد؛ فایل را با کدگذاری UTF-8 ذخیره و دوباره بارگذاری کنید.",
    )


def decode_text(data: bytes, declared: str | None = None) -> str:
    """Decode by BOM, an explicitly declared charset, or strict UTF-8.

    Nothing is guessed: an undeclared non-UTF-8 file is refused rather than
    decoded into plausible-looking garbage.
    """
    if data.startswith(codecs.BOM_UTF8):
        return data[3:].decode("utf-8", errors="strict")
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise _encoding_refused() from exc
    candidates = [declared] if declared else []
    candidates.append("utf-8")
    for name in candidates:
        try:
            codecs.lookup(name or "")
            return data.decode(name or "utf-8", errors="strict")
        except (LookupError, UnicodeDecodeError):
            continue
    raise _encoding_refused()


def _check_chars(text: str, limits: DocumentLimits) -> str:
    text = _clean_block(text)
    if not text.strip():
        raise DocumentRejected(
            "document_no_text",
            "متن قابل‌استخراجی در این فایل پیدا نشد؛ نسخهٔ دارای متن (نه تصویر) را بارگذاری کنید.",
        )
    if len(text) > limits.max_chars:
        raise DocumentRejected(
            "document_too_long",
            f"متن این سند {to_persian_digits(len(text))} نویسه است و از سقف "
            f"{to_persian_digits(limits.max_chars)} نویسه بیشتر است؛ آن را به چند بخش تقسیم کنید.",
        )
    return text


def _read_bounded(path: Path, limits: DocumentLimits) -> bytes:
    # Four UTF-8 bytes per character is the widest case; a larger plain file
    # cannot fit the character cap, so it is refused before being decoded.
    ceiling = limits.max_chars * 4 + 4096
    with path.open("rb") as handle:
        data = handle.read(ceiling + 1)
    if len(data) > ceiling:
        raise DocumentRejected(
            "document_too_long",
            f"متن این سند از سقف {to_persian_digits(limits.max_chars)} نویسه بیشتر است؛ "
            "آن را به چند بخش تقسیم کنید.",
        )
    return data


# --------------------------------------------------------------------------
# HTML / XHTML
# --------------------------------------------------------------------------
_BLOCK_TAGS = frozenset({
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
    "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
    "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table",
    "tbody", "td", "th", "thead", "tr", "ul",
})
_SKIP_TAGS = frozenset({"head", "script", "style", "noscript", "template", "svg", "math", "object"})


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "body":
            self._skip = 0  # an unclosed <head> must not hide the document
        elif tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    """Visible text of an HTML/XHTML document with block structure kept."""
    collector = _TextCollector()
    collector.feed(markup)
    collector.close()
    lines = (" ".join(line.split()) for line in "".join(collector.parts).splitlines())
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_\-]+)""", re.I)
_XML_ENCODING = re.compile(rb"""<\?xml[^>]+encoding\s*=\s*["']([A-Za-z0-9_\-]+)""", re.I)


def _decode_markup(data: bytes) -> str:
    head = data[:4096]
    match = _META_CHARSET.search(head) or _XML_ENCODING.search(head)
    declared = match.group(1).decode("ascii", "ignore") if match else None
    return decode_text(data, declared)


# --------------------------------------------------------------------------
# RTF
# --------------------------------------------------------------------------
_RTF_TOKEN = re.compile(
    r"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|[\r\n]+|([^\\{}\r\n]+)"
)
_RTF_SKIP_DESTINATIONS = frozenset({
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "header", "footer",
    "headerl", "headerr", "headerf", "footerl", "footerr", "footerf", "object",
    "themedata", "datastore", "latentstyles", "listtable", "listoverridetable",
    "rsidtbl", "generator", "xmlnstbl", "mmathPr", "filetbl", "revtbl",
    "colorschememapping", "fldinst", "bkmkstart", "bkmkend", "pgdsctbl",
})
_RTF_BREAKS = {"par": "\n", "line": "\n", "sect": "\n\n", "page": "\n\n", "row": "\n",
               "tab": "\t", "cell": " ", "emdash": "—", "endash": "–", "bullet": "•",
               "lquote": "‘", "rquote": "’", "ldblquote": "“", "rdblquote": "”"}


class _RtfState:
    __slots__ = ("skip", "uc", "pending")

    def __init__(self, skip: bool = False, uc: int = 1) -> None:
        self.skip = skip
        self.uc = uc
        self.pending = 0  # fallback characters still to drop after a \uN


class _RtfReader:
    """Token-by-token RTF text collector (one instance per document)."""

    def __init__(self, codepage: str) -> None:
        self.codepage = codepage
        self.stack: list[_RtfState] = []
        self.state = _RtfState()
        self.out: list[str] = []
        self.pending_bytes = bytearray()

    def flush_bytes(self) -> None:
        if self.pending_bytes:
            self.out.append(self.pending_bytes.decode(self.codepage, errors="replace"))
            self.pending_bytes.clear()

    def emit(self, text: str) -> None:
        if not self.state.skip:
            self.flush_bytes()
            self.out.append(text)

    def brace(self, brace: str) -> None:
        if brace == "{":
            self.stack.append(self.state)
            self.state = _RtfState(self.state.skip, self.state.uc)
        else:
            self.flush_bytes()
            self.state = self.stack.pop() if self.stack else _RtfState()

    def hex_byte(self, value: str) -> None:
        if self.state.pending:
            self.state.pending -= 1
        elif not self.state.skip:
            self.pending_bytes.append(int(value, 16))

    def symbol(self, symbol: str) -> None:
        if symbol == "*":
            self.state.skip = True
        else:
            self.emit(_RTF_SYMBOLS.get(symbol, ""))

    def plain(self, text: str) -> None:
        if self.state.pending:
            drop = min(self.state.pending, len(text))
            self.state.pending -= drop
            text = text[drop:]
        if text:
            self.emit(text)

    def feed(self, source: str) -> str:
        for token in _RTF_TOKEN.finditer(source):
            word, arg, hex_byte, symbol, brace, plain = token.groups()
            if brace:
                self.brace(brace)
            elif hex_byte is not None:
                self.hex_byte(hex_byte)
            elif word is not None:
                _rtf_control(word, arg, self.state, self.emit)
            elif symbol is not None:
                self.symbol(symbol)
            elif plain:
                self.plain(plain)
        self.flush_bytes()
        return "".join(self.out)


_RTF_SYMBOLS = {"\\": "\\", "{": "{", "}": "}", "~": "\u00a0", "_": "-"}


def rtf_to_text(data: bytes) -> str:
    """Plain text of an RTF document (Unicode ``\\uN`` and ``\\'hh`` escapes)."""
    source = data.decode("latin-1")
    codepage = "cp1252"
    match = re.search(r"\\ansicpg(\d+)", source[:4096])
    if match:
        candidate = f"cp{match.group(1)}"
        try:
            codecs.lookup(candidate)
            codepage = candidate
        except LookupError:
            pass
    text = _RtfReader(codepage).feed(source)
    lines = (" ".join(line.split()) for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _rtf_control(word: str, arg: str | None, state: _RtfState, emit: Callable[[str], None]) -> None:
    if word in _RTF_SKIP_DESTINATIONS:
        state.skip = True
    elif word == "uc" and arg is not None:
        state.uc = max(0, int(arg))
    elif word == "u" and arg is not None:
        code = int(arg)
        if code < 0:
            code += 65536
        emit(chr(code) if 0 < code < 0x110000 else "")
        state.pending = state.uc
    elif word in _RTF_BREAKS:
        emit(_RTF_BREAKS[word])


# --------------------------------------------------------------------------
# ZIP packages: ODT and EPUB
# --------------------------------------------------------------------------
_XML_PARSER_OPTIONS = {"resolve_entities": False, "no_network": True, "load_dtd": False, "huge_tree": False}
_ODF_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
_OPF_NS = "http://www.idpf.org/2007/opf"


def _parse_xml(payload: bytes) -> Any:
    from lxml import etree

    try:
        return etree.fromstring(payload, etree.XMLParser(**_XML_PARSER_OPTIONS))
    except etree.XMLSyntaxError as exc:
        raise DocumentRejected("unreadable_document", "ساختار داخلی فایل قابل‌خواندن نیست.") from exc


def _zip_member(archive: zipfile.ZipFile, name: str, limits: DocumentLimits) -> bytes:
    try:
        info = archive.getinfo(name)
    except KeyError as exc:
        raise DocumentRejected("unreadable_document", "بخشی از ساختار فایل پیدا نشد.") from exc
    ceiling = limits.package.max_unpacked_bytes
    if info.file_size > ceiling:
        raise DocumentRejected("archive_too_large", "حجم بازشدهٔ این فایل بیش از حد مجاز است.")
    with archive.open(info) as member:
        data = member.read(ceiling + 1)
    if len(data) > ceiling:
        raise DocumentRejected("archive_too_large", "حجم بازشدهٔ این فایل بیش از حد مجاز است.")
    return data


def _odf_text(element: Any) -> str:
    parts: list[str] = [element.text or ""]
    for child in element:
        local = child.tag.rsplit("}", 1)[-1] if isinstance(child.tag, str) else ""
        if local == "s":
            parts.append(" " * max(1, int(child.get(f"{{{_ODF_TEXT}}}c", "1") or 1)))
        elif local == "tab":
            parts.append("\t")
        elif local == "line-break":
            parts.append("\n")
        elif local in {"note", "annotation"}:
            pass  # footnote bodies / comments are not body text
        else:
            parts.append(_odf_text(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _odt_text(path: Path, limits: DocumentLimits) -> str:
    check_zip_package(path, limits.package)
    with zipfile.ZipFile(path) as archive:
        root = _parse_xml(_zip_member(archive, "content.xml", limits))
    blocks: list[str] = []
    wanted = {f"{{{_ODF_TEXT}}}p", f"{{{_ODF_TEXT}}}h"}
    for element in root.iter(*wanted):
        parent = element.getparent()
        nested = False
        while parent is not None:
            if parent.tag in wanted:
                nested = True
                break
            parent = parent.getparent()
        if nested:
            continue
        text = _odf_text(element).strip()
        if text:
            blocks.append(text)
    return "\n\n".join(blocks)


def _epub_spine(archive: zipfile.ZipFile, limits: DocumentLimits) -> list[str]:
    container = _parse_xml(_zip_member(archive, "META-INF/container.xml", limits))
    rootfile = container.find(f".//{{{_CONTAINER_NS}}}rootfile")
    opf_path = rootfile.get("full-path") if rootfile is not None else None
    if not opf_path:
        raise DocumentRejected("unreadable_document", "فهرست کتاب الکترونیکی پیدا نشد.")
    opf = _parse_xml(_zip_member(archive, opf_path, limits))
    base = posixpath.dirname(opf_path)
    manifest: dict[str, str] = {}
    for item in opf.iter(f"{{{_OPF_NS}}}item"):
        media = (item.get("media-type") or "").lower()
        if media in {"application/xhtml+xml", "text/html"} and item.get("id") and item.get("href"):
            manifest[item.get("id")] = item.get("href")
    names = set(archive.namelist())
    ordered: list[str] = []
    for ref in opf.iter(f"{{{_OPF_NS}}}itemref"):
        href = manifest.get(ref.get("idref") or "")
        if not href:
            continue
        target = posixpath.normpath(posixpath.join(base, unquote(href.split("#", 1)[0])))
        if target.startswith("../") or target not in names or target in ordered:
            continue
        ordered.append(target)
    return ordered


def _epub_text(path: Path, limits: DocumentLimits) -> str:
    check_zip_package(path, limits.package)
    blocks: list[str] = []
    total = 0
    with zipfile.ZipFile(path) as archive:
        for name in _epub_spine(archive, limits):
            text = html_to_text(_decode_markup(_zip_member(archive, name, limits)))
            if text:
                total += len(text)
                if total > limits.max_chars:
                    raise DocumentRejected(
                        "document_too_long",
                        f"متن این کتاب از سقف {to_persian_digits(limits.max_chars)} نویسه بیشتر است؛ "
                        "آن را به چند بخش تقسیم کنید.",
                    )
                blocks.append(text)
    return "\n\n".join(blocks)


# --------------------------------------------------------------------------
# dispatch
# --------------------------------------------------------------------------
def _pdf_text(path: Path, limits: DocumentLimits) -> DocumentText:
    extracted = extract_document(path, "pdf", max_pages=limits.max_pages)
    # Mostly image pages: the text layer covers too little of the document to
    # stand for it, so it is treated like a scan instead of a partial booklet.
    if extracted.page_count and len(extracted.pages_without_text) * 2 > extracted.page_count:
        raise ScannedPdfError(DOCUMENT_SCANNED_NOTICE)
    # A minority of image-only pages is accepted but reported, never hidden.
    return DocumentText(
        extracted.text,
        tuple(extracted.pages_without_text[:MAX_REPORTED_PAGES]),
        len(extracted.pages_without_text),
        extracted.page_count,
    )


def _docx_text(path: Path, limits: DocumentLimits) -> str:
    check_zip_package(path, limits.package)
    return extract_document(path, "docx", max_unpacked_bytes=limits.package.max_unpacked_bytes).text


def _plain_text(path: Path, limits: DocumentLimits) -> str:
    return decode_text(_read_bounded(path, limits))


def _html_text(path: Path, limits: DocumentLimits) -> str:
    return html_to_text(_decode_markup(_read_bounded(path, limits)))


def _rtf_text(path: Path, limits: DocumentLimits) -> str:
    # RTF escapes inflate the source (``\\u1587?`` per Persian letter), so the
    # raw ceiling is wider than for plain text; the result is checked again.
    wide = DocumentLimits(limits.max_pages, limits.max_chars * 4, limits.package)
    return rtf_to_text(_read_bounded(path, wide))


_EXTRACTORS: dict[str, Callable[[Path, DocumentLimits], str | DocumentText]] = {
    "pdf": _pdf_text,
    "docx": _docx_text,
    "txt": _plain_text,
    "md": _plain_text,
    "html": _html_text,
    "rtf": _rtf_text,
    "odt": _odt_text,
    "epub": _epub_text,
}


def extract_booklet_text(path: Path, fmt: str, limits: DocumentLimits) -> str:
    """Blocking: the booklet source text of a document, or a typed refusal."""
    return extract_booklet_source(path, fmt, limits).text


def extract_booklet_source(path: Path, fmt: str, limits: DocumentLimits) -> DocumentText:
    """Blocking: the source text and its image-only-page report, or a refusal."""
    extractor = _EXTRACTORS.get(fmt)
    if extractor is None:
        raise DocumentRejected("unsupported_media_type", "این نوع فایل پشتیبانی نمی‌شود.")
    try:
        extracted = extractor(path, limits)
    except UploadRejected as exc:
        raise DocumentRejected(exc.code, exc.message) from exc
    except ScannedPdfError as exc:
        raise DocumentRejected("document_scanned", str(exc)) from exc
    except PdfPageLimitError as exc:
        raise DocumentRejected("document_too_many_pages", str(exc)) from exc
    except DocumentRejected:
        raise
    except DocExtractError as exc:
        raise DocumentRejected("unreadable_document", str(exc)) from exc
    if isinstance(extracted, DocumentText):
        return replace(extracted, text=_check_chars(extracted.text, limits))
    return DocumentText(_check_chars(extracted, limits))


# --------------------------------------------------------------------------
# child process entry point and its async caller
# --------------------------------------------------------------------------
def _limit_memory(limit: int) -> None:
    try:
        import resource
    except ImportError:  # pragma: no cover - non-POSIX
        return
    try:
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    except (ValueError, OSError):  # pragma: no cover - platform refuses
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=MODULE)
    parser.add_argument("--format", required=True, choices=sorted(DOCUMENT_FORMATS))
    parser.add_argument("--output", required=True)
    parser.add_argument("--max-pages", type=int, required=True)
    parser.add_argument("--max-chars", type=int, required=True)
    parser.add_argument("--memory-limit", type=int, default=CHILD_MEMORY_LIMIT_BYTES)
    parser.add_argument("source")
    args = parser.parse_args(argv)
    if args.memory_limit > 0:
        _limit_memory(args.memory_limit)
    limits = DocumentLimits(max_pages=args.max_pages, max_chars=args.max_chars)
    try:
        extracted = extract_booklet_source(Path(args.source), args.format, limits)
    except DocumentRejected as exc:
        sys.stdout.write(json.dumps({"code": exc.code, "message": str(exc)}, ensure_ascii=False))
        return EXIT_REJECTED
    except MemoryError:
        sys.stdout.write(json.dumps({"code": "document_too_complex", "message": _TOO_COMPLEX}, ensure_ascii=False))
        return EXIT_REJECTED
    output = Path(args.output)
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(extracted.text)
    # The success report (bounded: at most MAX_REPORTED_PAGES page numbers).
    sys.stdout.write("\n" + json.dumps(extracted.report()))
    return 0


_TOO_COMPLEX = "پردازش این سند بیش از حد سنگین بود و متوقف شد؛ نسخهٔ ساده‌تر یا کوچک‌تری بارگذاری کنید."


async def extract_document_text(path: Path, fmt: str, settings: Settings, work_dir: Path) -> str:
    """Run the extraction child; return its text or raise :class:`DocumentRejected`."""
    return (await extract_document_source(path, fmt, settings, work_dir)).text


async def extract_document_source(
    path: Path, fmt: str, settings: Settings, work_dir: Path
) -> DocumentText:
    """Run the extraction child; return its text and image-only-page report."""
    from .fileio import run_file_io
    from .media import MediaToolError, run_command, worker_env

    if fmt not in DOCUMENT_FORMATS:
        raise DocumentRejected("unsupported_media_type", "این نوع فایل پشتیبانی نمی‌شود.")
    await run_file_io(work_dir.mkdir, parents=True, exist_ok=True, mode=0o700)
    output = work_dir / f"doc_{secrets.token_hex(8)}.txt"
    command = [
        sys.executable, "-m", MODULE,
        "--format", fmt,
        "--output", str(output),
        "--max-pages", str(int(settings.document_max_pages)),
        "--max-chars", str(int(settings.document_max_chars)),
        "--", str(path),
    ]
    try:
        try:
            code, stdout, _stderr = await run_command(
                command, float(settings.document_extract_timeout),
                label="document_extract", env=worker_env(),
            )
        except MediaToolError as exc:
            raise DocumentRejected(
                "document_extract_timeout",
                "استخراج متن این سند بیش از حد طول کشید؛ نسخهٔ کوچک‌تر یا ساده‌تری بارگذاری کنید.",
            ) from exc
        if code == EXIT_REJECTED:
            try:
                payload = json.loads(stdout or "{}")
                raise DocumentRejected(str(payload["code"])[:64], str(payload["message"])[:500])
            except (ValueError, KeyError, TypeError) as exc:
                raise DocumentRejected("unreadable_document", "متن این سند خوانده نشد.") from exc
        if code != 0:
            # A killed child (address-space limit, crash) is a heavy/hostile file.
            raise DocumentRejected("document_too_complex", _TOO_COMPLEX)
        ceiling = int(settings.document_max_chars) * 4 + 4096
        data = await run_file_io(_read_output, output, ceiling)
        return DocumentText.from_report(data, _parse_report(stdout))
    finally:
        await run_file_io(output.unlink, missing_ok=True)


def _parse_report(stdout: str | None) -> Any:
    # The report is tiny; anything long or malformed means "no report".
    # The report is the child's last stdout line (a parser may print before it).
    lines = (stdout or "").strip().splitlines()
    if not lines or len(lines[-1]) > 64 * 1024:
        return None
    try:
        return json.loads(lines[-1])
    except ValueError:
        return None


def _read_output(output: Path, ceiling: int) -> str:
    with output.open("rb") as handle:
        data = handle.read(ceiling + 1)
    if len(data) > ceiling:
        raise DocumentRejected("document_too_long", "متن این سند از سقف مجاز بیشتر است.")
    return data.decode("utf-8")


if __name__ == "__main__":  # pragma: no cover - exercised through the subprocess
    raise SystemExit(main())
