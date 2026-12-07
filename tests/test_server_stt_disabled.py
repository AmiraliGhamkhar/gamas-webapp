"""Production recognition fails closed: only the browser TinyASR may transcribe."""
from __future__ import annotations

import unittest

from gamas_bot.bot import transcribe


class ServerSpeechRecognitionDisabledTests(unittest.IsolatedAsyncioTestCase):
    async def test_server_transcription_never_calls_cloud_provider(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "Server-side transcription is disabled"):
            await transcribe("/tmp/not-uploaded.wav", object())
