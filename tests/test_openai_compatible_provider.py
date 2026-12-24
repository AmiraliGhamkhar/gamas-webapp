"""The generic ``openai_compatible`` provider and explicit ``LLM_PROVIDER`` selection.

Every HTTP exchange is scripted (``FakeSession``): no test reaches a network.
"""

from __future__ import annotations

import logging
import os
import unittest
from unittest import mock

import pytest

from gamas import llm
from gamas.config import (
    check_diagnostics,
    from_env,
    from_web_env,
    note_route_order,
    note_route_problems,
    note_routes,
)
from gamas.llm import complete, complete_json
from gamas.llm.dialects import _build_request_for
from gamas.llm.routing import TASK_PROVIDER_ORDER, _ordered_routes, _task_ordered_routes
from gamas.llm_profiles import model_capacity
from gamas.logging_config import collect_configured_secrets
from gamas.settings.providers import parse_openai_compat_headers
from tests.support import make_settings
from tests.test_llm import FakeResponse, FakeSession, chat_answer

SCHEMA = {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]}


def compat_settings(**overrides):
    base = {
        "note_providers": ("avalai", "gemini", "openrouter"),
        "llm_provider": "openai_compatible",
        "openai_compat_base_url": "https://llm.example.test/v1",
        "openai_compat_api_key": "compat-secret-key-123",
        "openai_compat_model": "served/model-1",
    }
    base.update(overrides)
    return make_settings(**base)


def load(env: dict[str, str]):
    with mock.patch.dict(os.environ, env, clear=True):
        return from_env(env_file="/nonexistent")


# --------------------------------------------------------------- configuration
def test_env_selects_generic_provider_with_ordered_fallback():
    settings = load({
        "LLM_PROVIDER": "OpenAI-Compatible",
        "LLM_FALLBACK": "gemini, openai_compatible, avalai, bogus",
        "OPENAI_COMPAT_BASE_URL": "https://api.openai.com/v1/chat/completions",
        "OPENAI_COMPAT_API_KEY": "Bearer sk-live-abcdefghijklmnop",
        "OPENAI_COMPAT_MODEL": "gpt-4.1-mini",
        "OPENAI_COMPAT_TIMEOUT_SECONDS": "90",
        "OPENAI_COMPAT_HEADERS": '{"OpenAI-Organization": "org-1"}',
        "GEMINI_API_KEY": "gem-key",
        "AVALAI_API_KEY": "av-key",
    })
    assert settings.llm_provider == "openai_compatible"
    assert settings.llm_fallback == ("gemini", "avalai")
    assert settings.openai_compat_api_key == "sk-live-abcdefghijklmnop"
    assert settings.openai_compat_base_url == "https://api.openai.com/v1"
    routes = note_routes(settings)
    assert [route.slug for route in routes] == ["openai_compatible", "gemini", "avalai"]
    compat = routes[0]
    assert compat.model == "gpt-4.1-mini"
    assert compat.timeout_seconds == 90.0
    assert compat.extra_headers == (("OpenAI-Organization", "org-1"),)
    # Credentials never appear in a route's repr.
    assert "sk-live" not in repr(compat) and "org-1" not in repr(compat)


def test_unset_llm_provider_keeps_historic_policy():
    settings = load({"GEMINI_API_KEY": "g", "AVALAI_API_KEY": "a", "OPENROUTER_API_KEY": "o"})
    assert settings.llm_provider == "" and settings.llm_fallback == ()
    assert [r.slug for r in note_routes(settings)] == ["avalai", "gemini", "openrouter"]


def test_unknown_llm_provider_is_ignored_with_names_only_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="gamas.config"):
        settings = load({"LLM_PROVIDER": "secret-typo-value", "GEMINI_API_KEY": "g"})
    assert settings.llm_provider == ""
    assert "Unsupported LLM_PROVIDER ignored" in caplog.text
    assert "secret-typo-value" not in caplog.text


def test_llm_fallback_none_means_single_provider():
    settings = load({
        "LLM_PROVIDER": "gemini", "LLM_FALLBACK": "none",
        "GEMINI_API_KEY": "g", "AVALAI_API_KEY": "a",
    })
    assert note_route_order(settings) == ("gemini",)
    assert [r.slug for r in note_routes(settings)] == ["gemini"]


def test_explicit_openrouter_primary_is_honoured():
    settings = load({
        "LLM_PROVIDER": "openrouter", "LLM_FALLBACK": "avalai",
        "OPENROUTER_API_KEY": "o", "AVALAI_API_KEY": "a",
    })
    assert [r.slug for r in note_routes(settings)] == ["openrouter", "avalai"]


def test_generic_route_needs_base_url_and_model_but_not_a_key():
    keyless = compat_settings(openai_compat_api_key="", openai_compat_base_url="http://127.0.0.1:11434/v1")
    route = note_routes(keyless)[0]
    assert route.slug == "openai_compatible" and route.api_key == ""
    url, headers, _payload = _build_request_for(route, keyless, "S", "U")
    assert url == "http://127.0.0.1:11434/v1/chat/completions"
    assert "Authorization" not in headers
    for missing in ({"openai_compat_base_url": ""}, {"openai_compat_model": ""}):
        assert note_routes(compat_settings(**missing)) == ()


def test_selected_but_unconfigured_provider_is_reported_by_name_only():
    settings = compat_settings(openai_compat_base_url="", openai_compat_model="", llm_fallback=("gemini",))
    problems = note_route_problems(settings)
    assert any("OPENAI_COMPAT_BASE_URL and OPENAI_COMPAT_MODEL" in p for p in problems)
    assert any("GEMINI_API_KEY" in p for p in problems)
    diagnostics = [d for d in check_diagnostics(settings) if "selected but not configured" in d.message]
    assert diagnostics and all(d.advisory for d in diagnostics)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("not json", "not a JSON object"),
        ('["x"]', "not a JSON object"),
        ('{"Authorization": "Bearer leaked"}', "reserved header name"),
        ('{"Bad Name": "v"}', "invalid header name"),
        ('{"X-A": 5}', "header values must be strings"),
        ('{"X-A": "line\\nbreak"}', "control character"),
        ('{"X-A": "' + "v" * 3000 + '"}', "header value too long"),
        ("{" + ",".join(f'"X-H{i}": "v"' for i in range(17)) + "}", "more than 16 headers"),
    ],
)
def test_invalid_headers_are_refused_whole_without_logging_values(raw, reason, caplog):
    with caplog.at_level(logging.WARNING, logger="gamas.config"):
        assert parse_openai_compat_headers(raw) == ()
    assert reason in caplog.text
    assert "leaked" not in caplog.text


def test_header_values_and_compat_key_are_redacted_from_logs():
    settings = compat_settings(openai_compat_headers=(("X-Gateway-Token", "gateway-token-value-999"),))
    secrets = collect_configured_secrets(settings)
    assert "compat-secret-key-123" in secrets
    assert "gateway-token-value-999" in secrets


def test_credentials_in_generic_url_refuse_web_startup():
    env = {
        "LLM_PROVIDER": "openai_compatible",
        "OPENAI_COMPAT_BASE_URL": "https://user:pass@llm.example.test/v1",
        "OPENAI_COMPAT_MODEL": "m",
        "PAYMENT_CARD_NUMBER": "5022291332906625",
    }
    with mock.patch.dict(os.environ, env, clear=True):
        with pytest.raises(ValueError, match="must not contain credentials"):
            from_web_env(env_file="/nonexistent")


@pytest.mark.parametrize(
    ("url", "problem"),
    [
        ("http://llm.example.com/v1", True),
        ("http://localhost:8000/v1", False),
        ("http://10.0.0.5:8000/v1", False),
        ("http://ollama:11434/v1", False),
        ("https://llm.example.com/v1", False),
    ],
)
def test_plain_http_is_only_accepted_for_local_hosts(url, problem):
    settings = compat_settings(openai_compat_base_url=url)
    messages = [d.message for d in check_diagnostics(settings) if "OPENAI_COMPAT_BASE_URL" in d.message]
    assert bool(messages) is problem


# ------------------------------------------------------------------- ordering
class _R:
    def __init__(self, slug):
        self.slug = slug


def test_policy_mode_places_generic_gateway_before_openrouter():
    routes = tuple(_R(s) for s in ("openrouter", "openai_compatible", "gemini", "avalai"))
    for task in TASK_PROVIDER_ORDER:
        order = [r.slug for r in _task_ordered_routes(routes, task)]
        assert order.index("openai_compatible") < order.index("openrouter"), task
        assert order[-1] == "openrouter"
    unspecified = [r.slug for r in _task_ordered_routes(routes, "")]
    assert unspecified[-1] == "openrouter"


def test_explicit_mode_ignores_task_policy_and_preferences():
    routes = tuple(_R(s) for s in ("openrouter", "openai_compatible", "gemini"))
    assert [r.slug for r in _task_ordered_routes(routes, "BOOKLET_GENERATION", explicit=True)] == [
        "openrouter", "openai_compatible", "gemini"
    ]
    assert [r.slug for r in _ordered_routes(routes, "gemini", explicit=True)] == [
        "openrouter", "openai_compatible", "gemini"
    ]


# ---------------------------------------------------------------- wire format
def test_request_shape_headers_and_structured_output_modes():
    settings = compat_settings(
        openai_compat_headers=(("HTTP-Referer", "https://gamas.example"),), note_structured_output=True,
    )
    route = note_routes(settings)[0]
    url, headers, payload = _build_request_for(route, settings, "system", "user", schema=SCHEMA)
    assert url == "https://llm.example.test/v1/chat/completions"
    assert headers["Authorization"] == "Bearer compat-secret-key-123"
    assert headers["HTTP-Referer"] == "https://gamas.example"
    assert payload["model"] == "served/model-1"
    assert payload["messages"][0] == {"role": "system", "content": "system"}
    assert "stream_options" not in payload and "reasoning" not in payload
    assert payload["response_format"] == {"type": "json_object"}

    schema_mode = compat_settings(openai_compat_structured_output="json_schema", note_structured_output=True)
    _u, _h, schema_payload = _build_request_for(note_routes(schema_mode)[0], schema_mode, "s", "u", schema=SCHEMA)
    assert schema_payload["response_format"]["type"] == "json_schema"

    none_mode = compat_settings(openai_compat_structured_output="none", note_json_mode=True)
    _u, _h, plain_payload = _build_request_for(note_routes(none_mode)[0], none_mode, "s", "u", schema=SCHEMA)
    assert "response_format" not in plain_payload


def test_declared_model_limits_drive_capacity():
    unknown = compat_settings()
    capacity = model_capacity(note_routes(unknown)[0], unknown)
    assert (capacity.context_window, capacity.max_output_tokens) == (
        unknown.note_unknown_model_context_tokens, unknown.note_unknown_model_max_output_tokens
    )
    declared = compat_settings(openai_compat_context_tokens=128000, openai_compat_max_output_tokens=16000)
    capacity = model_capacity(note_routes(declared)[0], declared)
    assert (capacity.context_window, capacity.max_output_tokens) == (128000, 16000)
    assert "OPENAI_COMPAT" in capacity.capability_source


# -------------------------------------------------------- mocked HTTP dispatch
class GenericProviderDispatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        llm.reset_cooldowns()

    async def test_completion_uses_generic_gateway_with_route_timeout(self):
        session = FakeSession([chat_answer("pong")])
        settings = compat_settings(openai_compat_timeout=45.0)
        self.assertEqual(await complete(session, settings, system="S", user="U"), "pong")
        call = session.calls[0]
        self.assertEqual(call["url"], "https://llm.example.test/v1/chat/completions")
        self.assertEqual(call["timeout"].total, 45.0)
        self.assertEqual(call["headers"]["Authorization"], "Bearer compat-secret-key-123")

    async def test_booklet_task_starts_on_explicit_primary_then_falls_back(self):
        session = FakeSession([
            FakeResponse(401, {"error": {"message": "invalid api key"}}),
            chat_answer('{"title": "ok"}'),
        ])
        settings = compat_settings(llm_fallback=("avalai",), avalai_api_key="av-key")
        result = await complete_json(
            session, settings, system="S", user="U", schema=SCHEMA, task="BOOKLET_GENERATION",
        )
        self.assertEqual(result, {"title": "ok"})
        self.assertEqual(
            [call["url"] for call in session.calls],
            ["https://llm.example.test/v1/chat/completions", "https://api.avalai.ir/v1/chat/completions"],
        )

    async def test_policy_mode_booklet_prefers_hosted_primary(self):
        session = FakeSession([chat_answer('{"title": "ok"}')])
        settings = compat_settings(
            llm_provider="", note_providers=("openai_compatible", "avalai"), avalai_api_key="av-key",
        )
        await complete_json(session, settings, system="S", user="U", schema=SCHEMA, task="BOOKLET_GENERATION")
        self.assertEqual(session.calls[0]["url"], "https://api.avalai.ir/v1/chat/completions")

    async def test_rate_limit_is_retried_with_backoff_on_last_route(self):
        session = FakeSession([
            FakeResponse(429, {"error": {"message": "rate limited"}}, headers={"Retry-After": "0"}),
            chat_answer("after retry"),
        ])
        settings = compat_settings()
        with mock.patch("asyncio.sleep", new=mock.AsyncMock()):
            self.assertEqual(await complete(session, settings, system="S", user="U"), "after retry")
        self.assertEqual(len(session.calls), 2)


class ExplicitHostedPrimaryTests(unittest.IsolatedAsyncioTestCase):
    """``LLM_PROVIDER`` also pins Gemini or AvalAI as the primary (mocked HTTP)."""

    def setUp(self):
        llm.reset_cooldowns()

    async def test_gemini_primary_uses_native_generate_content(self):
        session = FakeSession([FakeResponse(200, {
            "candidates": [{"content": {"parts": [{"text": "سلام"}]}, "finishReason": "STOP"}],
        })])
        settings = make_settings(
            llm_provider="gemini", llm_fallback=("avalai",), gemini_api_key="gem-key",
            avalai_api_key="av-key",
        )
        self.assertEqual(await complete(session, settings, system="S", user="U", task="BOOKLET_GENERATION"), "سلام")
        call = session.calls[0]
        self.assertIn("generativelanguage.googleapis.com/v1beta/models/", call["url"])
        self.assertTrue(call["url"].endswith(":generateContent"))
        self.assertEqual(call["headers"]["x-goog-api-key"], "gem-key")

    async def test_avalai_primary_then_generic_fallback(self):
        session = FakeSession([
            FakeResponse(403, {"error": {"message": "forbidden"}}),
            chat_answer("from generic"),
        ])
        settings = compat_settings(
            llm_provider="avalai", llm_fallback=("openai_compatible",), avalai_api_key="av-key",
        )
        self.assertEqual(await complete(session, settings, system="S", user="U"), "from generic")
        self.assertEqual(session.calls[0]["url"], "https://api.avalai.ir/v1/chat/completions")
        self.assertEqual(session.calls[0]["headers"]["Authorization"], "Bearer av-key")
        self.assertEqual(session.calls[1]["url"], "https://llm.example.test/v1/chat/completions")
