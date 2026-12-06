"""Validated input and file integrity regressions for the Web booklet adapter."""
import io
from types import SimpleNamespace
import unittest
import zipfile

from docx import Document

from gamas_bot.artifact_validation import validate_docx_artifact
from gamas_bot.db_jobs import InvalidJobPayloadError
from gamas_bot.job_service import BookletInput, validate_text_booklet_payload


class WebBookletContractTests(unittest.TestCase):
    def test_normalized_short_and_long_input_has_no_transport_objects(self):
        for text in ("تعریف الگوریتم", "متن علمی کامل درس.\n" * 20000):
            ctx = SimpleNamespace(user_id=-123, job_id="job-123", payload={
                "title": "درس", "raw_text": text,
                "output_formats": ["pdf", "docx"],
                "external_ref": {"course": "علوم"},
            })
            request = BookletInput.from_job(ctx, text, max_text_bytes=2 * 1024 * 1024)
            self.assertEqual(request.transcript, text)
            self.assertEqual(request.user_id, -123)
            self.assertEqual(request.output_formats, ("pdf", "docx"))

    def test_unsupported_options_rejected_before_admission(self):
        for option in ({"note_mode": "summary"}, {"language": "en"},
                       {"output_formats": ["html"]}, {"raw_text": "x\x00"}):
            with self.subTest(option=option), self.assertRaises(InvalidJobPayloadError):
                validate_text_booklet_payload({"raw_text": "متن درس", **option})

    def test_unopenable_or_empty_docx_rejected(self):
        empty = io.BytesIO()
        Document().save(empty)
        malformed = io.BytesIO()
        with zipfile.ZipFile(malformed, "w") as package:
            package.writestr("[Content_Types].xml", "invalid xml")
            package.writestr("word/document.xml", "invalid xml")
        for content in (b"", empty.getvalue(), malformed.getvalue()):
            with self.assertRaises(ValueError):
                validate_docx_artifact(content)

    def test_useful_short_docx_is_not_overvalidated(self):
        doc = Document()
        doc.add_paragraph("تعریف کوتاه علمی")
        content = io.BytesIO()
        doc.save(content)
        validate_docx_artifact(content.getvalue())
