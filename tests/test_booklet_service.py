"""The transcript generation boundary does not depend on Telegram objects."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from gamas_bot.booklet_service import generate_transcript_booklet
from gamas_bot.document_model import NormalizedDocument
from gamas_bot.notes import StructuringError


class BookletServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_passes_real_source_and_callbacks_to_existing_pipeline(self) -> None:
        settings = SimpleNamespace(note_mode="full")
        document = NormalizedDocument.from_source_text("متن درس ۱۲", source_type="txt")
        notes = object()
        pipeline = AsyncMock(return_value=notes)
        finalized = SimpleNamespace(notes=notes, quality_state="VERIFIED")
        stage, incomplete, structure = object(), object(), object()
        with patch("gamas_bot.booklet_service.finalize", return_value=finalized) as finish:
            result = await generate_transcript_booklet(
                document, settings, object(), submission_id=7,
                on_stage=stage, on_incomplete=incomplete,
                generate_fn=pipeline, structure_transcript_fn=structure,
            )
        self.assertIs(result, finalized)
        self.assertIs(pipeline.await_args.args[0], document)
        self.assertIs(pipeline.await_args.kwargs["on_stage"], stage)
        self.assertIs(pipeline.await_args.kwargs["on_incomplete"], incomplete)
        self.assertIs(pipeline.await_args.kwargs["structure_transcript_fn"], structure)
        self.assertIsNone(pipeline.await_args.kwargs["on_merged"])
        self.assertEqual(finish.call_args.args[1], document.text)

    async def test_provider_failure_is_not_reported_as_success(self) -> None:
        pipeline = AsyncMock(side_effect=RuntimeError("provider unavailable"))
        with self.assertRaises(RuntimeError):
            await generate_transcript_booklet(
                "text", SimpleNamespace(note_mode="full"), object(),
                submission_id=7, generate_fn=pipeline,
            )

    async def test_invalid_finalization_is_rejected(self) -> None:
        with patch("gamas_bot.booklet_service.finalize", return_value=SimpleNamespace(notes=None)):
            with self.assertRaises(StructuringError):
                await generate_transcript_booklet(
                    "text", SimpleNamespace(note_mode="full"), object(),
                    submission_id=7, generate_fn=AsyncMock(return_value=object()),
                )
