"""Verification tests for the SOLID refactoring seams across ``gamas``."""

from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
import unittest

import aiohttp

from gamas import llm, stt
from gamas.capacity import CooldownRegistry, LoopCooldownRegistry
from gamas.config import NoteRoute
from gamas.db import Database
from gamas.llm_profiles import (
    PROVIDER_PROFILES,
    ProviderCapabilityProfile,
    get_provider_profile,
    register_provider_profile,
)
from gamas.protocols import (
    BillingStoreProtocol,
    DocumentStoreProtocol,
    LLMProviderDialect,
    LLMProviderProfileProtocol,
    LearningStoreProtocol,
    LibraryStoreProtocol,
    PaymentStoreProtocol,
    ReportingStoreProtocol,
    STTProviderAdapter,
    SupportStoreProtocol,
    UserStoreProtocol,
)
from gamas.transcript import RawTranscript
from tests.support import make_settings


class CooldownRegistryTests(unittest.TestCase):
    def test_cooldown_registry_tracks_and_clears_expiry(self) -> None:
        now = 100.0
        reg = CooldownRegistry(clock=lambda: now)
        self.assertEqual(reg.remaining("route-a"), 0.0)
        reg.set("route-a", 30.0)
        self.assertAlmostEqual(reg.remaining("route-a"), 30.0)
        now = 131.0
        self.assertEqual(reg.remaining("route-a"), 0.0)

    def test_loop_cooldown_registry_isolates_distinct_sessions_and_loops(self) -> None:
        reg = LoopCooldownRegistry()
        s1 = object()
        s2 = object()

        async def check_within_loop() -> tuple[float, float]:
            reg.set(s1, "note:0", 60.0)
            return reg.remaining(s1, "note:0"), reg.remaining(s2, "note:0")

        async def check_other_loop() -> float:
            return reg.remaining(s1, "note:0")

        rem_s1, rem_s2 = asyncio.run(check_within_loop())
        self.assertGreater(rem_s1, 0.0)
        self.assertEqual(rem_s2, 0.0)
        self.assertEqual(asyncio.run(check_other_loop()), 0.0)


class SegregatedRepositoryProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_database_exposes_isp_facets_conforming_to_protocols(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "isp.db")
            await db.connect()
            try:
                self.assertIsInstance(db.users, UserStoreProtocol)
                self.assertIsInstance(db.library, LibraryStoreProtocol)
                self.assertIsInstance(db.documents, DocumentStoreProtocol)
                self.assertIsInstance(db.billing, BillingStoreProtocol)
                self.assertIsInstance(db.learning, LearningStoreProtocol)
                self.assertIsInstance(db.payments, PaymentStoreProtocol)
                self.assertIsInstance(db.support, SupportStoreProtocol)
                self.assertIsInstance(db.reporting, ReportingStoreProtocol)

                user = await db.users.ensure_user(42, first_name="Ali")
                self.assertEqual(user.telegram_id, 42)
                self.assertEqual(await db.billing.available_seconds(42), 0)
            finally:
                await db.close()


class OpenClosedRegistryTests(unittest.IsolatedAsyncioTestCase):
    async def test_custom_stt_provider_spec_registers_without_modifying_transcribe(self) -> None:
        async def _custom_run(
            _session: aiohttp.ClientSession, audio_path: Path, _settings
        ) -> RawTranscript:
            return RawTranscript.from_text(
                f"transcribed:{audio_path.name}",
                engine="custom_stt",
            )

        spec = stt.ProviderSpec(
            slug="custom_stt",
            label="Custom STT",
            configured=lambda _s: True,
            max_upload=10 * 1024 * 1024,
            run=_custom_run,
            model_getter=lambda _s: "custom-model-v1",
            base_url_getter=lambda _s: "https://stt.example.test/v1",
        )
        orig = dict(stt.PROVIDERS)
        try:
            stt.register_stt_provider(spec)
            self.assertIsInstance(spec, STTProviderAdapter)
            self.assertIn("custom_stt", stt.PROVIDERS)
            with tempfile.TemporaryDirectory() as tmp:
                audio = Path(tmp) / "lecture.ogg"
                audio.write_bytes(b"OggS-fake-audio")
                settings = make_settings(stt_providers=("custom_stt",))
                self.assertEqual(
                    stt.first_configured_stt_url(settings),
                    "https://stt.example.test/v1",
                )
                async with aiohttp.ClientSession() as session:
                    result = await stt.transcribe(audio, settings, session=session)
                self.assertEqual(result.engine, "custom_stt")
                self.assertEqual(result.text, "transcribed:lecture.ogg")
        finally:
            stt.PROVIDERS.clear()
            stt.PROVIDERS.update(orig)

    def test_custom_llm_dialect_registers_without_modifying_request_builders(self) -> None:
        class _CustomDialect(llm.OpenAIDialect):
            style = "custom_wire"

            def build_post_request(self, route, settings, system, user, *, schema=None):
                url, headers, body = super().build_post_request(
                    route, settings, system, user, schema=schema
                )
                headers["X-Custom-Wire"] = "enabled"
                return url, headers, body

        orig = dict(llm.DIALECTS)
        try:
            dialect = _CustomDialect()
            self.assertIsInstance(dialect, LLMProviderDialect)
            llm.register_llm_dialect(dialect)
            # An approved slug may carry an experimental style for a request
            # shape experiment; this does not introduce another provider slug.
            route = NoteRoute(
                slug="avalai",
                label="Custom",
                style="custom_wire",
                base_url="https://llm.example.test/v1",
                model="custom-v1",
                api_key="secret-k",
                json_object_mode=True,
            )
            url, headers, body = llm._build_request_for(
                route, make_settings(), "sys prompt", "user prompt"
            )
            self.assertTrue(url.endswith("/chat/completions"))
            self.assertEqual(headers.get("X-Custom-Wire"), "enabled")
            self.assertEqual(body["model"], "custom-v1")
        finally:
            llm.DIALECTS.clear()
            llm.DIALECTS.update(orig)







class ProviderProfileProtocolTests(unittest.TestCase):
    def test_all_builtin_profiles_satisfy_llm_provider_profile_protocol(self) -> None:
        for slug, profile in PROVIDER_PROFILES.items():
            with self.subTest(slug=slug):
                self.assertIsInstance(profile, LLMProviderProfileProtocol)

    def test_register_provider_profile_extends_registry_without_modifying_dialects(self) -> None:
        """Registering one *approved* provider's profile never touches dialects."""
        custom = ProviderCapabilityProfile(
            slug="avalai",
            max_output_tokens_cap=4096,
            documented_stream_options=False,
        )
        original = PROVIDER_PROFILES.get("avalai")
        try:
            register_provider_profile(custom)
            self.assertIs(get_provider_profile("avalai"), custom)
            route = NoteRoute(
                slug="avalai",
                label="AvalAI",
                style="openai",
                base_url="https://api.avalai.ir/v1",
                api_key="k",
                model="custom-model",
                json_object_mode=True,
            )
            settings = make_settings(note_max_output_tokens=16384, note_ttfb_timeout=0.0)
            _url, _headers, payload = llm._build_request_for(route, settings, "S", "U")
            self.assertEqual(payload["max_tokens"], 4096)
            # The dialect registry stays untouched by profile registration.
            self.assertIn("openai", llm.DIALECTS)
        finally:
            if original is not None:
                PROVIDER_PROFILES["avalai"] = original
            else:
                PROVIDER_PROFILES.pop("avalai", None)

    def test_unapproved_provider_profiles_fail_closed(self) -> None:
        """A slug outside the allowlist can never register or resolve a profile."""
        with self.assertRaises(ValueError):
            register_provider_profile(ProviderCapabilityProfile(slug="custom_test_gateway"))
        with self.assertRaises(ValueError):
            get_provider_profile("nara")


if __name__ == "__main__":
    unittest.main()
