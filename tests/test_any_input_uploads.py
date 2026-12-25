"""Any-input booklet uploads: kind detection, document extraction, journeys.

Fixtures are generated in-memory (reportlab PDF, python-docx, python-pptx,
hand-built ODT/EPUB/RTF/HTML, PyAV video) so the suite carries no binary blobs
and needs no system ffmpeg. The speech providers and the LLM are fakes.
"""

from __future__ import annotations

import asyncio
import io
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamas import document_ingest
from gamas.asr import jobs as asr_jobs
from gamas.asr.local import MODEL, RUNTIMES, VAD
from gamas.asr.models import Word, transcript_from_words
from gamas.asr.upload_sources import NARRATION_HEADING, compose_presentation_source
from gamas.booklet.fallback import deterministic_fallback_notes
from gamas.db import Database
from gamas.document_ingest import (
    DocumentLimits,
    DocumentRejected,
    extract_booklet_source,
    extract_booklet_text,
    extract_document_source,
    extract_document_text,
    html_to_text,
    rtf_to_text,
)
from gamas.ingest_warnings import (
    MAX_REPORTED_PAGES,
    build_report,
    dumps_report,
    image_only_slides,
    loads_report,
)
from gamas.job_service import (
    JOB_TYPE_DOCUMENT_INGESTION,
    JOB_TYPE_MEDIA_TRANSCRIPTION,
    validate_media_transcription_payload,
)
from gamas.job_worker import DurableJobWorker, JobHandlerRegistry
from gamas.media import MediaToolError
from gamas.presentations import SlideText
from gamas.upload_kinds import (
    PackageLimits,
    UploadRejected,
    check_zip_package,
    classify_extension,
    legacy_presentation_has_audio,
    presentation_has_media,
    sniff_upload,
)
from gamas.webapp_api import make_wsgi_app
from tests.support import AUDIO_REL, VIDEO_REL, build_deck, make_settings, video_bytes, wav_bytes
from tests.test_doc_extract import make_blank_pdf_bytes, make_docx_bytes, make_pdf_bytes
from tests.test_web_auth import REG_BODY, Browser, RecordingSender, _Response

SPOKEN = "میتوکندری نیروگاه سلول است و انرژی را به شکل ATP ذخیره می‌کند."
CHUNK = 1024 * 1024
LONG_TEXT = (
    "تنفس سلولی فرایندی است که در آن گلوکز با کمک اکسیژن تجزیه می‌شود و انرژی آزاد می‌کند. "
    "گلیکولیز در سیتوپلاسم رخ می‌دهد و چرخهٔ کربس در ماتریکس میتوکندری انجام می‌شود. "
) * 3


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------
def make_multi_page_pdf(pages: int, *, text_pages: int | None = None) -> bytes:
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    chart = canvas.Canvas(buffer)
    with_text = pages if text_pages is None else text_pages
    for index in range(pages):
        if index < with_text:
            for line in range(6):
                chart.drawString(72, 760 - line * 16, f"Page {index + 1} line {line} glycolysis ATP Krebs cycle")
        chart.showPage()
    chart.save()
    return buffer.getvalue()


def make_odt_bytes() -> bytes:
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        "<office:body><office:text>"
        '<text:h text:outline-level="1">فتوسنتز</text:h>'
        "<text:p>نور خورشید<text:s/>انرژی<text:tab/>گیاه را تأمین می‌کند."
        '<text:note><text:note-body><text:p>پانویس</text:p></text:note-body></text:note></text:p>'
        "<text:list><text:list-item><text:p>کلروفیل</text:p></text:list-item></text:list>"
        "</office:text></office:body></office:document-content>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.text")
        archive.writestr("content.xml", content, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr("META-INF/manifest.xml", "<manifest/>")
    return out.getvalue()


def make_epub_bytes(chapters: list[str] | None = None) -> bytes:
    chapters = chapters or ["<h1>فصل یک</h1><p>یاختهٔ جانوری غشا دارد.</p>", "<p>فصل دو: هسته.</p>"]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        archive.writestr(
            "META-INF/container.xml",
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
            '<rootfiles><rootfile full-path="OEBPS/book.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        manifest = "".join(
            f'<item id="c{i}" href="text/ch%20{i}.xhtml" media-type="application/xhtml+xml"/>'
            for i in range(len(chapters))
        )
        # The spine lists the chapters in reverse of the manifest: spine wins.
        spine = "".join(f'<itemref idref="c{i}"/>' for i in reversed(range(len(chapters))))
        archive.writestr(
            "OEBPS/book.opf",
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
            f"<manifest>{manifest}</manifest><spine>{spine}</spine></package>",
        )
        for i, body in enumerate(chapters):
            archive.writestr(
                f"OEBPS/text/ch {i}.xhtml",
                f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
                f"<head><title>t</title></head><body>{body}</body></html>",
            )
    return out.getvalue()


def make_legacy_ppt(*, with_sound: bool) -> bytes:
    """A minimal CFB v3 file whose "PowerPoint Document" stream holds a
    DocumentContainer, optionally with a SoundCollection carrying one Sound.

    Enough for the admission scanner (it reads only the sound collection);
    the stream is padded past the 4096-byte mini-stream cutoff.
    """
    import struct

    def record(version: int, rtype: int, payload: bytes) -> bytes:
        return struct.pack("<HHI", version, rtype, len(payload)) + payload

    children = record(0x0, 0x03E9, b"\x00" * 40)  # DocumentAtom
    if with_sound:
        sound = record(0xF, 0x07E6, record(0x0, 0x07E7, b"RIFF" + b"\x00" * 60))
        children += record(0xF, 0x07E4, record(0x0, 0x07E5, b"\x00" * 4) + sound)
    stream = record(0xF, 0x03E8, children)
    stream += b"\x00" * (4608 - len(stream))
    sectors = [stream[i:i + 512] for i in range(0, len(stream), 512)]
    end, free = 0xFFFFFFFE, 0xFFFFFFFF
    fat = [0xFFFFFFFD, end] + [3 + i for i in range(len(sectors) - 1)] + [end]
    fat += [free] * (128 - len(fat))

    def entry(name: str, kind: int, child: int, start: int, size: int) -> bytes:
        raw = name.encode("utf-16le") + b"\x00\x00"
        return (raw.ljust(64, b"\x00") + struct.pack("<HBB", len(raw), kind, 1)
                + struct.pack("<III", free, free, child) + b"\x00" * 36
                + struct.pack("<IQ", start, size))

    directory = (entry("Root Entry", 5, 1, end, 0)
                 + entry("PowerPoint Document", 2, free, 2, len(stream))).ljust(512, b"\x00")
    header = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 16
              + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\x00" * 6
              + struct.pack("<IIIIIIIII", 0, 1, 1, 0, 4096, end, 0, end, 0)
              + struct.pack("<109I", 0, *([free] * 108)))
    return header + struct.pack("<128I", *fat) + directory + b"".join(
        chunk.ljust(512, b"\x00") for chunk in sectors
    )


RTF = (
    rb"{\rtf1\ansi\ansicpg1256\deff0{\fonttbl{\f0 Tahoma;}}{\*\generator Word}\uc1 "
    rb"\u1587?\u1604?\u1608?\u1604? unit\par second \'e1 line\par}"
)


class TempDirCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def write(self, name: str, payload: bytes) -> Path:
        path = self.tmp / name
        path.write_bytes(payload)
        return path


# ---------------------------------------------------------------------------
# kind detection
# ---------------------------------------------------------------------------
class UploadKindTests(TempDirCase):
    def test_extension_claims_a_kind_and_refuses_legacy_or_unknown(self):
        self.assertEqual(classify_extension("Lecture.MP4"), ("video", "mp4"))
        self.assertEqual(classify_extension("talk.avi"), ("video", "avi"))
        self.assertEqual(classify_extension("notes.epub"), ("document", "epub"))
        self.assertEqual(classify_extension("deck.ppt"), ("presentation", "ppt"))
        with self.assertRaises(UploadRejected) as caught:
            classify_extension("old.doc")
        self.assertEqual(caught.exception.code, "legacy_word")
        self.assertIn("docx", caught.exception.message)
        with self.assertRaises(UploadRejected):
            classify_extension("tool.exe")

    def test_magic_bytes_decide_not_the_extension(self):
        cases = {
            ("notes.pdf", "pdf"): make_pdf_bytes(),
            ("notes.docx", "docx"): make_docx_bytes(),
            ("notes.odt", "odt"): make_odt_bytes(),
            ("book.epub", "epub"): make_epub_bytes(),
            ("notes.rtf", "rtf"): RTF,
            ("notes.txt", "txt"): "سلام".encode(),
            ("page.html", "html"): b"<p>hi</p>",
        }
        for (name, fmt), payload in cases.items():
            self.assertEqual(sniff_upload(self.write(name, payload), fmt), fmt)
        mismatches = [
            ("fake.pdf", "pdf", make_docx_bytes()),
            ("fake.docx", "docx", make_pdf_bytes()),
            ("fake.docx", "docx", make_odt_bytes()),
            ("fake.epub", "epub", make_odt_bytes()),
            ("fake.txt", "txt", make_pdf_bytes()),
            ("binary.txt", "txt", b"\x00\x01\x02binary"),
            ("fake.pptx", "pptx", make_docx_bytes()),
            ("fake.ppt", "ppt", b"not ole"),
        ]
        for name, fmt, payload in mismatches:
            with self.subTest(name=name), self.assertRaises(UploadRejected) as caught:
                sniff_upload(self.write(name, payload), fmt)
            self.assertEqual(caught.exception.code, "content_mismatch")

    def test_zip_bombs_are_refused_from_the_central_directory(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", b"\0" * (4 * 1024 * 1024))  # ~1000:1
        bomb = self.write("bomb.docx", out.getvalue())
        with self.assertRaises(UploadRejected) as caught:
            sniff_upload(bomb, "docx")
        self.assertEqual(caught.exception.code, "archive_too_large")

        many = io.BytesIO()
        with zipfile.ZipFile(many, "w") as archive:
            for index in range(12):
                archive.writestr(f"part{index}.xml", "x")
        with self.assertRaises(UploadRejected):
            check_zip_package(self.write("many.zip", many.getvalue()), PackageLimits(max_entries=10))
        big = self.write("ok.docx", make_docx_bytes())
        with self.assertRaises(UploadRejected):
            check_zip_package(big, PackageLimits(max_unpacked_bytes=1000))

    def test_encrypted_package_is_refused(self):
        payload = bytearray(make_docx_bytes())
        # Flip the "encrypted" general-purpose flag in every central directory record.
        index = payload.find(b"PK\x01\x02")
        while index != -1:
            payload[index + 8] |= 1
            index = payload.find(b"PK\x01\x02", index + 4)
        with self.assertRaises(UploadRejected) as caught:
            check_zip_package(self.write("locked.docx", bytes(payload)), PackageLimits())
        self.assertEqual(caught.exception.code, "encrypted_document")

    def test_presentation_media_is_detected_cheaply(self):
        narrated = build_deck(self.tmp / "n.pptx", slides=[
            {"title": "A", "media": [("a.wav", wav_bytes(1.0), AUDIO_REL)]},
        ])
        plain = build_deck(self.tmp / "p.pptx", slides=[{"title": "A", "bullets": ["b"]}])
        self.assertTrue(presentation_has_media(narrated, "pptx"))
        self.assertFalse(presentation_has_media(plain, "pptx"))
        self.assertEqual(sniff_upload(narrated, "pptx"), "pptx")


# ---------------------------------------------------------------------------
# document extraction
# ---------------------------------------------------------------------------
    def test_legacy_ppt_embedded_sound_is_detected(self):
        narrated = self.write("n.ppt", make_legacy_ppt(with_sound=True))
        plain = self.write("p.ppt", make_legacy_ppt(with_sound=False))
        self.assertEqual(sniff_upload(narrated, "ppt"), "ppt")
        self.assertTrue(legacy_presentation_has_audio(narrated, max_bytes=10 * 1024 * 1024))
        self.assertFalse(legacy_presentation_has_audio(plain, max_bytes=10 * 1024 * 1024))
        # Unparseable bytes and an over-cap file are left to the worker's converter.
        garbage = self.write("g.ppt", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600)
        self.assertFalse(legacy_presentation_has_audio(garbage, max_bytes=10 * 1024 * 1024))
        self.assertFalse(legacy_presentation_has_audio(narrated, max_bytes=1024))
        # The pptx-only media check keeps ppt out of speech recognition.
        self.assertFalse(presentation_has_media(narrated, "ppt"))


class IngestWarningTests(unittest.TestCase):
    def test_report_is_bounded_and_persian(self):
        report = build_report(image_only_pages=range(1, 61), image_only_count=60, unit="page")
        skipped = report["skipped_image_pages"]
        self.assertEqual(skipped["count"], 60)
        self.assertEqual(len(skipped["pages"]), MAX_REPORTED_PAGES)
        self.assertEqual(skipped["message"], "۶۰ صفحه فقط تصویر بود و متنی از آن خوانده نشد")
        self.assertEqual(report["source_warnings"][0]["code"], "skipped_image_pages")
        self.assertEqual(loads_report(dumps_report(report)), report)
        self.assertEqual(build_report(), {})
        slides = build_report(image_only_pages=[2], image_only_count=1, unit="slide")
        self.assertEqual(slides["skipped_image_pages"]["message"], "۱ اسلاید فقط تصویر بود و متنی از آن خوانده نشد")
        legacy = build_report(legacy_media_omitted=True)
        self.assertEqual([w["code"] for w in legacy["source_warnings"]], ["legacy_media_omitted"])

    def test_malformed_persisted_reports_are_dropped(self):
        for raw in (b"", b"not json", b"[]", b'{"skipped_image_pages": {"count": "x"}}', b"x" * 20000):
            self.assertEqual(loads_report(raw), {}, raw[:20])
        kept = loads_report(b'{"skipped_image_pages": {"count": 2, "pages": [3, true, "x"], "unit": "page"}}')
        self.assertEqual(kept["skipped_image_pages"]["pages"], [3])
        self.assertEqual(kept["skipped_image_pages"]["count"], 2)

    def test_image_only_slides_exclude_text_and_narration(self):
        self.assertEqual(image_only_slides(5, [1, 3], [4]), [2, 5])
        self.assertEqual(image_only_slides(0, [], []), [])


class DocumentExtractionTests(TempDirCase):
    limits = DocumentLimits(max_pages=20, max_chars=50_000)

    def extract(self, name: str, payload: bytes, fmt: str, limits: DocumentLimits | None = None) -> str:
        return extract_booklet_text(self.write(name, payload), fmt, limits or self.limits)

    def test_every_supported_format_yields_its_text(self):
        self.assertIn("mitochondria", self.extract("a.pdf", make_pdf_bytes(), "pdf"))
        self.assertIn("چرخهٔ کربس", self.extract("a.docx", make_docx_bytes(), "docx"))
        self.assertEqual(self.extract("a.txt", "\ufeffمتن ساده".encode(), "txt"), "متن ساده")
        self.assertIn("# عنوان", self.extract("a.md", "# عنوان\n\nبند".encode(), "md"))
        self.assertEqual(self.extract("a.txt", "سلام".encode("utf-16"), "txt"), "سلام")
        odt = self.extract("a.odt", make_odt_bytes(), "odt")
        self.assertIn("فتوسنتز", odt)
        self.assertIn("نور خورشید انرژی", odt)
        self.assertIn("کلروفیل", odt)
        self.assertNotIn("پانویس", odt)
        epub = self.extract("a.epub", make_epub_bytes(), "epub")
        self.assertLess(epub.index("فصل دو"), epub.index("فصل یک"))  # spine order
        self.assertNotIn("<p>", epub)
        self.assertIn("سلول unit", self.extract("a.rtf", RTF, "rtf"))
        html = self.extract(
            "a.html",
            ('<html><head><meta charset="utf-8"><script>x()</script></head>'
            "<body><h1>عنوان</h1><p>بند <b>اول</b></p></body></html>").encode(),
            "html",
        )
        self.assertEqual(html, "عنوان\n\nبند اول")

    def test_html_and_rtf_helpers_keep_structure(self):
        self.assertEqual(html_to_text("<head><title>x</title><body><p>a</p><p>b</p>"), "a\n\nb")
        self.assertEqual(rtf_to_text(rb"{\rtf1 a\{b\}\par c}"), "a{b}\nc")

    def test_scanned_and_mostly_image_pdfs_are_refused_without_ocr(self):
        for payload in (make_blank_pdf_bytes(), make_multi_page_pdf(4, text_pages=1)):
            with self.assertRaises(DocumentRejected) as caught:
                self.extract("scan.pdf", payload, "pdf")
            self.assertEqual(caught.exception.code, "document_scanned")
            self.assertIn("اسکن", str(caught.exception))

    def test_minority_image_pages_are_reported_not_hidden(self):
        source = extract_booklet_source(
            self.write("mixed.pdf", make_multi_page_pdf(4, text_pages=3)), "pdf", self.limits
        )
        self.assertIn("Page 3", source.text)
        self.assertEqual((source.image_only_pages, source.image_only_count, source.page_count), ((4,), 1, 4))
        clean = extract_booklet_source(self.write("ok.pdf", make_multi_page_pdf(2)), "pdf", self.limits)
        self.assertEqual((clean.image_only_pages, clean.image_only_count), ((), 0))
        docx = extract_booklet_source(self.write("a.docx", make_docx_bytes()), "docx", self.limits)
        self.assertEqual(docx.image_only_count, 0)

    def test_child_process_reports_image_only_pages(self):
        settings = make_settings(document_max_pages=10, document_max_chars=50_000)
        source = self.write("mixed.pdf", make_multi_page_pdf(4, text_pages=3))
        extracted = asyncio.run(extract_document_source(source, "pdf", settings, self.tmp / "work"))
        self.assertEqual((extracted.image_only_pages, extracted.image_only_count), ((4,), 1))
        self.assertIn("Page 1", extracted.text)

    def test_pdf_page_bound_is_refused_not_truncated(self):
        limits = DocumentLimits(max_pages=3, max_chars=50_000)
        with self.assertRaises(DocumentRejected) as caught:
            self.extract("long.pdf", make_multi_page_pdf(4), "pdf", limits)
        self.assertEqual(caught.exception.code, "document_too_many_pages")
        self.assertIn("۳", str(caught.exception))
        self.assertIn("Page 3", self.extract("ok.pdf", make_multi_page_pdf(3), "pdf", limits))

    def test_character_bound_is_refused_not_truncated(self):
        limits = DocumentLimits(max_pages=10, max_chars=1000)
        for name, payload, fmt in (
            ("long.txt", ("الف " * 600).encode(), "txt"),
            ("long.txt", ("ب" * 5000).encode(), "txt"),  # refused before decoding
            ("long.pdf", make_multi_page_pdf(5), "pdf"),
        ):
            with self.subTest(name=name), self.assertRaises(DocumentRejected) as caught:
                self.extract(name, payload, fmt, limits)
            self.assertEqual(caught.exception.code, "document_too_long")

    def test_undeclared_legacy_encoding_and_empty_text_are_refused(self):
        with self.assertRaises(DocumentRejected) as caught:
            self.extract("legacy.txt", "سلام سلام".encode("cp1256"), "txt")
        self.assertEqual(caught.exception.code, "document_encoding")
        declared = '<meta charset="windows-1256"><p>سلام</p>'.encode("cp1256")
        self.assertEqual(self.extract("legacy.html", declared, "html"), "سلام")
        with self.assertRaises(DocumentRejected) as caught:
            self.extract("blank.txt", b"   \n\n ", "txt")
        self.assertEqual(caught.exception.code, "document_no_text")

    def test_extraction_runs_in_a_bounded_child_process(self):
        settings = make_settings(document_max_pages=5, document_max_chars=50_000)
        source = self.write("notes.docx", make_docx_bytes())
        text = asyncio.run(extract_document_text(source, "docx", settings, self.tmp / "work"))
        self.assertIn("تنفس سلولی", text)
        self.assertEqual(list((self.tmp / "work").iterdir()), [])  # output removed
        scanned = self.write("scan.pdf", make_blank_pdf_bytes())
        with self.assertRaises(DocumentRejected) as caught:
            asyncio.run(extract_document_text(scanned, "pdf", settings, self.tmp / "work"))
        self.assertEqual(caught.exception.code, "document_scanned")

    def test_child_timeout_and_crash_are_typed_refusals(self):
        settings = make_settings()
        source = self.write("notes.txt", b"text")

        async def timed_out(*args, **kwargs):
            raise MediaToolError("timeout")

        async def crashed(*args, **kwargs):
            return -9, "", ""

        for fake, code in ((timed_out, "document_extract_timeout"), (crashed, "document_too_complex")):
            with self.subTest(code=code), mock.patch("gamas.media.run_command", fake):
                with self.assertRaises(DocumentRejected) as caught:
                    asyncio.run(extract_document_text(source, "txt", settings, self.tmp / "w"))
                self.assertEqual(caught.exception.code, code)

    def test_child_entry_point_reports_refusals_as_json(self):
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            code = document_ingest.main([
                "--format", "pdf", "--output", str(self.tmp / "o.txt"), "--max-pages", "5",
                "--max-chars", "1000", "--memory-limit", "0", "--", str(self.write("s.pdf", make_blank_pdf_bytes())),
            ])
        self.assertEqual(code, document_ingest.EXIT_REJECTED)
        self.assertIn('"document_scanned"', out.getvalue())


class PresentationSourceTests(unittest.TestCase):
    def test_slide_text_notes_and_narration_merge_in_slide_order(self):
        slides = [
            SlideText(1, "مقدمه", ("نکتهٔ اول",), "یادداشت یک"),
            SlideText(2, "", (), ""),
            SlideText(3, "جمع‌بندی", ("نکتهٔ آخر",), ""),
        ]
        text = compose_presentation_source(slides, {3: ["گفتار سه"], 1: ["گفتار یک"], 7: ["بی‌اسلاید"]})
        order = [text.index(part) for part in ("مقدمه", "یادداشت یک", "گفتار یک", "جمع‌بندی", "گفتار سه", "بی‌اسلاید")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(text.count(NARRATION_HEADING), 3)
        self.assertNotIn("اسلاید 2", text)  # empty slide without narration is skipped


class DependencyFloorTests(unittest.TestCase):
    def test_pypdf_is_at_least_the_cve_fix_release(self):
        import pypdf

        major, minor = (int(part) for part in pypdf.__version__.split(".")[:2])
        self.assertGreaterEqual((major, minor), (7, 2))


# ---------------------------------------------------------------------------
# full journeys through the real routes and the durable worker
# ---------------------------------------------------------------------------
class FakeProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def transcribe(self, audio_path, **kwargs):
        self.calls += 1
        assert audio_path.is_file()
        words = [Word(text=word) for word in SPOKEN.split()]
        return SimpleNamespace(
            transcript=transcript_from_words(words, language="fa"),
            external_job_id=None, final_cost_cents=None,
        )


class AnyInputJourneyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.root = root
        models = root / "models"
        for name in (*RUNTIMES, MODEL, VAD):
            (models / name).parent.mkdir(parents=True, exist_ok=True)
            (models / name).write_bytes(b"x")
        self.settings = make_settings(
            db_path=root / "db.sqlite", temp_dir=root / "tmp", asr_media_dir=root / "media",
            asr_min_free_bytes=0, asr_chunk_size_bytes=CHUNK, asr_providers=("tinyasr",),
            tinyasr_enabled=True, tinyasr_model_dir=models,
        )
        self.local = FakeProvider()
        self.app = make_wsgi_app(self.settings, otp_sender=RecordingSender())
        self.browser = Browser(self.app)
        self.browser.get("/api/v1/auth/session")
        self.user_id = self.browser.post("/api/v1/auth/register", REG_BODY).json["user"]["user_id"]
        self.database(lambda db: db.add_credit(self.user_id, 1800, note="test"))
        self.captured: list[str] = []

    def reconfigure(self, **changes):
        self.settings = replace(self.settings, **changes)
        self.app = make_wsgi_app(self.settings, otp_sender=RecordingSender())
        self.browser.app = self.app

    def database(self, action):
        async def run():
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                return await action(db)
            finally:
                await db.close()

        return asyncio.run(run())

    def put(self, upload_id, index, data):
        import io as _io

        status = []
        environ = {
            "REQUEST_METHOD": "PUT", "PATH_INFO": f"/api/v1/media/uploads/{upload_id}/chunks/{index}",
            "QUERY_STRING": "", "CONTENT_LENGTH": str(len(data)),
            "CONTENT_TYPE": "application/octet-stream", "wsgi.input": _io.BytesIO(data),
            "wsgi.url_scheme": "http", "HTTP_X_CSRF_TOKEN": self.browser.csrf,
            "HTTP_COOKIE": "; ".join(f"{k}={v}" for k, v in self.browser.cookies.items()),
        }
        body = b"".join(self.app(environ, lambda s, h, e=None: status.append((s, h))))
        return _Response(status[0][0], status[0][1], body)

    def upload(self, name, data, mime=""):
        created = self.browser.post("/api/v1/media/uploads", {
            "filename": name, "mime_type": mime, "total_bytes": len(data),
        })
        if created.code != 201:
            return created
        upload_id = created.json["upload_id"]
        for index in range(created.json["chunk_count"]):
            self.assertEqual(self.put(upload_id, index, data[index * CHUNK:(index + 1) * CHUNK]).code, 200)
        return self.browser.post(f"/api/v1/media/uploads/{upload_id}/commit", {})

    def submit(self, name, data, **body):
        committed = self.upload(name, data)
        self.assertEqual(committed.code, 200, committed.body)
        response = self.browser.post("/api/v1/media/transcribe", {
            "upload_id": committed.json["upload_id"], "title": "درس", "language": "fa",
            "output_formats": ["pdf"], **body,
        })
        self.assertEqual(response.code, 200, response.body)
        return response.json["job"]["job_id"], committed.json["kind"]

    def work(self):
        captured = self.captured

        async def run(db):
            async def generate(source, settings, session, **kwargs):
                captured.append(source.text)
                return deterministic_fallback_notes(source.text, title="درس")

            registry = JobHandlerRegistry()
            for job_type, processor in (
                (JOB_TYPE_MEDIA_TRANSCRIPTION, asr_jobs.MediaTranscriptionProcessor),
                (JOB_TYPE_DOCUMENT_INGESTION, asr_jobs.DocumentIngestionProcessor),
            ):
                registry.register(
                    job_type,
                    processor(
                        self.settings, SimpleNamespace(), structure_transcript_fn=generate,
                        adapters={"tinyasr": self.local},
                    ),
                    validator=validate_media_transcription_payload,
                )
            await DurableJobWorker(db, registry).run_once()

        self.database(run)

    def job(self, job_id):
        return self.browser.get(f"/api/v1/jobs/{job_id}").json["job"]

    def test_info_lists_every_kind_with_limits(self):
        info = self.browser.get("/api/v1/media/info").json
        self.assertTrue(info["available"] and info["media_available"])
        self.assertEqual(set(info["kinds"]), {"audio", "video", "document", "presentation"})
        self.assertIn(".epub", info["kinds"]["document"]["extensions"])
        self.assertIn(".avi", info["extensions"])
        self.assertEqual(
            info["kinds"]["document"]["max_file_size_bytes"], self.settings.document_max_file_size_bytes
        )
        self.assertEqual(info["document_max_pages"], self.settings.document_max_pages)

    def test_document_becomes_a_booklet_without_any_speech_provider(self):
        self.reconfigure(tinyasr_enabled=False, asr_providers=())
        info = self.browser.get("/api/v1/media/info").json
        self.assertFalse(info["media_available"])
        self.assertNotIn(".mp3", info["extensions"])
        self.assertEqual(self.upload("a.mp3", wav_bytes(1.0)).json["error"], "provider_not_configured")
        job_id, kind = self.submit("درس.docx", make_docx_bytes())
        self.assertEqual(kind, "document")
        self.assertEqual(self.job(job_id)["job_type"], "document_ingestion")
        self.work()
        job = self.job(job_id)
        self.assertEqual(job["status"], "completed", job)
        self.assertNotIn("skipped_image_pages", job["result_reference"])
        self.assertEqual(self.local.calls, 0)
        self.assertIn("چرخهٔ کربس", self.captured[0])
        preview = self.browser.get(f"/api/v1/media/jobs/{job_id}/transcript").json["text"]
        self.assertIn("گلیکولیز", preview)
        balance = self.database(lambda db: db.available_seconds(self.user_id))
        self.assertEqual(balance, 1200)  # the flat booklet tariff, like audio

    def test_every_document_format_reaches_the_booklet(self):
        payloads = {
            "a.txt": LONG_TEXT.encode(), "b.md": ("# تیتر\n\n" + LONG_TEXT).encode(),
            "c.html": f"<h1>تیتر</h1><p>{LONG_TEXT}</p>".encode(), "d.odt": make_odt_bytes(),
            "e.epub": make_epub_bytes(), "f.rtf": RTF, "g.pdf": make_pdf_bytes(),
        }
        self.database(lambda db: db.add_credit(self.user_id, 600 * len(payloads), note="test"))
        for name, data in payloads.items():  # one at a time: the per-user queue cap
            job_id, _ = self.submit(name, data)
            self.work()
            self.assertEqual(self.job(job_id)["status"], "completed", (name, self.job(job_id)))

    def test_scanned_pdf_fails_clearly_and_releases_credit(self):
        job_id, _ = self.submit("scan.pdf", make_blank_pdf_bytes())
        self.work()
        job = self.job(job_id)
        self.assertEqual((job["status"], job["error_code"]), ("failed", "document_scanned"))
        self.assertIn("اسکن", job["safe_error_message"])
        self.assertFalse(job["can_retry"])
        self.assertEqual(self.database(lambda db: db.available_seconds(self.user_id)), 1800)

    def test_mismatched_bytes_and_bombs_are_refused_at_commit(self):
        disguised = self.upload("notes.pdf", make_docx_bytes())
        self.assertEqual((disguised.code, disguised.json["error"]), (400, "content_mismatch"))
        legacy = self.upload("old.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 100)
        self.assertEqual(legacy.json["error"], "legacy_word")
        self.reconfigure(document_max_file_size_bytes=1024 * 1024)
        big = self.upload("big.txt", b"x" * (1024 * 1024 + 1))
        self.assertEqual(big.json["error"], "file_too_large")

    def test_video_audio_track_is_extracted_then_transcribed(self):
        job_id, kind = self.submit("lecture.mp4", video_bytes(duration=1.0, with_audio=True))
        self.assertEqual(kind, "video")
        self.work()
        self.assertEqual(self.job(job_id)["status"], "completed", self.job(job_id))
        self.assertEqual(self.local.calls, 1)
        self.assertIn("میتوکندری", self.captured[0])

    def test_video_without_audio_is_refused_with_a_clear_message(self):
        response = self.upload("silent.mp4", video_bytes(duration=1.0, with_audio=False))
        self.assertEqual((response.code, response.json["error"]), (400, "media_no_audio"))

    def test_narrated_deck_merges_slides_notes_and_per_slide_narration(self):
        deck = build_deck(self.root / "deck.pptx", slides=[
            {"title": "مقدمه", "bullets": ["سلول"], "notes": "یادداشت گوینده اول",
             "media": [("a.wav", wav_bytes(1.0), AUDIO_REL)]},
            {"title": "بدون صدا", "bullets": ["فقط متن"]},
            {"title": "ویدیو", "media": [("v.mp4", video_bytes(duration=1.0, with_audio=True), VIDEO_REL),
                                          ("s.mp4", video_bytes(duration=1.0, with_audio=False), VIDEO_REL)]},
        ])
        job_id, kind = self.submit("deck.pptx", deck.read_bytes())
        self.assertEqual(kind, "presentation")
        self.work()
        self.assertEqual(self.job(job_id)["status"], "completed", self.job(job_id))
        self.assertEqual(self.local.calls, 2)  # the silent video is skipped
        source = self.captured[0]
        positions = [source.index(part) for part in ("مقدمه", "یادداشت گوینده اول", "بدون صدا", "ویدیو")]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(source.count(NARRATION_HEADING), 2)
        self.assertLess(source.index(NARRATION_HEADING), source.index("بدون صدا"))

    def test_text_only_deck_needs_no_speech_provider(self):
        self.reconfigure(tinyasr_enabled=False, asr_providers=())
        deck = build_deck(self.root / "plain.pptx", slides=[
            {"title": "ژنتیک", "bullets": ["DNA مادهٔ وراثتی است"], "notes": "توضیح بیشتر"},
        ])
        job_id, _ = self.submit("plain.pptx", deck.read_bytes())
        self.work()
        self.assertEqual(self.job(job_id)["status"], "completed", self.job(job_id))
        self.assertIn("توضیح بیشتر", self.captured[0])

    def test_narrated_deck_without_speech_provider_is_refused_at_admission(self):
        deck = build_deck(self.root / "n.pptx", slides=[
            {"title": "A", "media": [("a.wav", wav_bytes(1.0), AUDIO_REL)]},
        ])
        self.reconfigure(tinyasr_enabled=False, asr_providers=())
        committed = self.upload("n.pptx", deck.read_bytes())
        response = self.browser.post("/api/v1/media/transcribe", {
            "upload_id": committed.json["upload_id"], "language": "fa", "output_formats": ["pdf"],
        })
        self.assertEqual(response.json["error"], "provider_not_configured")

    def test_image_only_pdf_pages_are_reported_on_the_completed_job(self):
        job_id, _ = self.submit("mixed.pdf", make_multi_page_pdf(5, text_pages=3))
        self.work()
        job = self.job(job_id)
        self.assertEqual((job["status"], job["job_type"]), ("completed", "document_ingestion"), job)
        skipped = job["result_reference"]["skipped_image_pages"]
        self.assertEqual((skipped["unit"], skipped["count"], skipped["pages"]), ("page", 2, [4, 5]))
        self.assertEqual(skipped["message"], "۲ صفحه فقط تصویر بود و متنی از آن خوانده نشد")
        self.assertEqual(job["result_reference"]["source_warnings"][0]["message"], skipped["message"])

    def test_report_survives_an_attempt_that_reuses_the_stored_source(self):
        job_id, _ = self.submit("mixed.pdf", make_multi_page_pdf(3, text_pages=2))
        calls = []
        original = asr_jobs.MediaTranscriptionProcessor._document_text

        async def counted(processor, *args, **kwargs):
            calls.append(1)
            return await original(processor, *args, **kwargs)

        with mock.patch.object(asr_jobs.MediaTranscriptionProcessor, "_document_text", counted):
            # The first attempt reads the PDF, then the stored source is reused.
            async def first_attempt(db):
                processor = asr_jobs.DocumentIngestionProcessor(self.settings, SimpleNamespace())
                job = await db.jobs.get(job_id)
                ctx = SimpleNamespace(
                    db=db, payload=job.payload, user_id=self.user_id, job_id=job_id,
                    report_progress=mock.AsyncMock(), ensure_active=lambda: None,
                )
                text = await processor._obtain_text(ctx, job.submission_id)
                await db.save_transcription(job.submission_id, engine="document_text", text=text, notes_json="")

            self.database(first_attempt)
            self.work()
        job = self.job(job_id)
        self.assertEqual(job["status"], "completed", job)
        self.assertEqual(len(calls), 1)  # the second read used the stored source
        self.assertEqual(job["result_reference"]["skipped_image_pages"]["pages"], [3])

    def test_image_only_slide_is_reported_and_all_image_deck_fails_clearly(self):
        self.reconfigure(tinyasr_enabled=False, asr_providers=())
        deck = build_deck(self.root / "mixed.pptx", slides=[
            {"title": "ژنتیک", "bullets": ["DNA"]}, {"title": ""}, {"title": "RNA"},
        ])
        job_id, _ = self.submit("mixed.pptx", deck.read_bytes())
        self.work()
        job = self.job(job_id)
        self.assertEqual(job["status"], "completed", job)
        skipped = job["result_reference"]["skipped_image_pages"]
        self.assertEqual((skipped["unit"], skipped["count"], skipped["pages"]), ("slide", 1, [2]))
        self.assertIn("اسلاید فقط تصویر بود", skipped["message"])

        blank = build_deck(self.root / "blank.pptx", slides=[{"title": ""}, {"title": ""}])
        job_id, _ = self.submit("blank.pptx", blank.read_bytes())
        self.work()
        job = self.job(job_id)
        self.assertEqual((job["status"], job["error_code"]), ("failed", "document_no_text"))
        self.assertIn("بدون OCR", job["safe_error_message"])

    def test_legacy_ppt_with_embedded_sound_is_refused_at_commit(self):
        for providers in ((), ("tinyasr",)):
            with self.subTest(providers=providers):
                self.reconfigure(tinyasr_enabled=bool(providers), asr_providers=providers)
                refused = self.upload("old.ppt", make_legacy_ppt(with_sound=True))
                self.assertEqual((refused.code, refused.json["error"]), (400, "legacy_presentation_audio"))
        accepted = self.upload("plain.ppt", make_legacy_ppt(with_sound=False))
        self.assertEqual(accepted.code, 200, accepted.body)

    def test_legacy_ppt_refused_at_submit_when_checked_after_commit(self):
        committed = self.upload("plain.ppt", make_legacy_ppt(with_sound=False))
        self.assertEqual(committed.code, 200, committed.body)
        with mock.patch("gamas.asr.service.legacy_presentation_has_audio", return_value=True):
            response = self.browser.post("/api/v1/media/transcribe", {
                "upload_id": committed.json["upload_id"], "language": "fa", "output_formats": ["pdf"],
            })
        self.assertEqual(response.json["error"], "legacy_presentation_audio")
        self.assertEqual(self.database(lambda db: db.available_seconds(self.user_id)), 1800)

    def test_queued_media_transcription_document_job_still_runs(self):
        # A document admitted before ``document_ingestion`` existed.
        job_id, _ = self.submit("old.pdf", make_multi_page_pdf(3, text_pages=2))

        async def downgrade(db):
            await db._write("UPDATE jobs SET job_type = 'media_transcription' WHERE job_id = ?", (job_id,))

        self.database(downgrade)
        self.assertEqual(self.job(job_id)["job_type"], "media_transcription")
        self.work()
        job = self.job(job_id)
        self.assertEqual(job["status"], "completed", job)
        self.assertEqual(job["result_reference"]["skipped_image_pages"]["count"], 1)
        preview = self.browser.get(f"/api/v1/media/jobs/{job_id}/transcript")
        self.assertEqual(preview.code, 200)

    def test_recordings_keep_the_media_transcription_type(self):
        job_id, _ = self.submit("talk.wav", wav_bytes(1.0))
        self.assertEqual(self.job(job_id)["job_type"], "media_transcription")
        self.work()
        job = self.job(job_id)
        self.assertEqual(job["status"], "completed", job)
        self.assertNotIn("source_warnings", job["result_reference"])

    def test_deck_over_the_slide_bound_is_refused(self):
        self.reconfigure(document_max_pages=1)
        deck = build_deck(self.root / "two.pptx", slides=[{"title": "a"}, {"title": "b"}])
        job_id, _ = self.submit("two.pptx", deck.read_bytes())
        self.work()
        self.assertEqual(self.job(job_id)["error_code"], "document_too_many_pages")


if __name__ == "__main__":
    unittest.main()
