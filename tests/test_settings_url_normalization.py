"""Characterization tests for the note-provider URL/key normalizers.

``normalize_note_base_url`` is the only D-graded function left in
``gamas/config.py`` (radon: 26) and Phase 4 decomposes it. These rows pin every
healing rule, every host rule, the slug-versus-host precedence and the
pass-through cases, so the decomposition cannot change a single output.
"""

from __future__ import annotations

import pytest

from gamas.config import normalize_note_base_url, normalize_note_compile_provider

pytestmark = pytest.mark.characterization

#: ``(input, slug, expected)`` pairs.
NORMALIZE_CASES: tuple[tuple[str | None, str, str], ...] = (
    # Empty input never invents a URL.
    ("", "", ""),
    (None, "", ""),
    ("   ", "", ""),
    ("", "gemini", ""),
    # A bare origin gains that provider's documented API version prefix.
    ("https://api.avalai.ir", "", "https://api.avalai.ir/v1"),
    ("https://api.avalai.ir/", "", "https://api.avalai.ir/v1"),
    ("https://api.avalai.ir/v1", "", "https://api.avalai.ir/v1"),
    ("https://openrouter.ai", "openrouter", "https://openrouter.ai/api/v1"),
    ("https://openrouter.ai/", "", "https://openrouter.ai/api/v1"),
    ("https://openrouter.ai/api", "openrouter", "https://openrouter.ai/api/v1"),
    ("https://openrouter.ai/api/v1", "openrouter", "https://openrouter.ai/api/v1"),
    ("https://generativelanguage.googleapis.com", "gemini",
     "https://generativelanguage.googleapis.com/v1beta"),
    ("https://generativelanguage.googleapis.com/v1beta", "gemini",
     "https://generativelanguage.googleapis.com/v1beta"),
    # A pasted full endpoint URL is reduced to the base.
    ("https://api.avalai.ir/v1/chat/completions", "", "https://api.avalai.ir/v1"),
    ("https://api.avalai.ir/v1/chat/completions/", "", "https://api.avalai.ir/v1"),
    ("https://openrouter.ai/api/v1/chat/completions", "openrouter",
     "https://openrouter.ai/api/v1"),
    ("https://generativelanguage.googleapis.com/v1beta/models", "gemini",
     "https://generativelanguage.googleapis.com/v1beta"),
    ("https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
     "gemini", "https://generativelanguage.googleapis.com/v1beta"),
    ("https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:streamGenerateContent",
     "gemini", "https://generativelanguage.googleapis.com/v1beta"),
    # Host rules apply even when no slug is given.
    ("https://generativelanguage.googleapis.com/v1beta/models/gemini-x:generateContent",
     "", "https://generativelanguage.googleapis.com/v1beta"),
    ("https://sub.openrouter.ai", "", "https://sub.openrouter.ai/api/v1"),
    ("https://sub.avalai.ir", "", "https://sub.avalai.ir/v1"),
    # A private proxy on a bare origin is only versioned when the slug says so.
    ("http://127.0.0.1:8080", "avalai", "http://127.0.0.1:8080/v1"),
    ("http://127.0.0.1:8080/", "", "http://127.0.0.1:8080"),
    # ``/models`` is stripped for the gemini slug on any host.
    ("https://example.test/proxy/models", "gemini", "https://example.test/proxy"),
    ("https://example.test/proxy/models", "", "https://example.test/proxy/models"),
    ("https://example.test/x/chat/completions", "", "https://example.test/x"),
    # Non-URLs, explicit paths, queries and fragments survive untouched.
    ("not a url", "", "not a url"),
    ("/relative/path", "", "/relative/path"),
    ("https://api.avalai.ir/v1?key=1", "", "https://api.avalai.ir/v1?key=1"),
    ("https://api.avalai.ir/v1#frag", "", "https://api.avalai.ir/v1#frag"),
    ("https://api.avalai.ir/custom/v2", "", "https://api.avalai.ir/custom/v2"),
    # The scheme is not rewritten; only the host is compared case-insensitively.
    ("HTTPS://API.AVALAI.IR", "", "https://API.AVALAI.IR/v1"),
)


@pytest.mark.parametrize(("raw", "slug", "expected"), NORMALIZE_CASES)
def test_normalize_note_base_url(raw: str | None, slug: str, expected: str) -> None:
    assert normalize_note_base_url(raw, slug) == expected


def test_normalize_note_base_url_is_idempotent() -> None:
    """Healing twice equals healing once (a healed URL is already canonical)."""
    for _raw, slug, expected in NORMALIZE_CASES:
        assert normalize_note_base_url(expected, slug) == expected


COMPILE_PROVIDER_CASES: tuple[tuple[str | None, str], ...] = (
    ("", ""),
    (None, ""),
    ("   ", ""),
    ("gemini", "gemini"),
    ("  GEMINI  ", "gemini"),
    ("AvalAI", "avalai"),
    ("openrouter", "openrouter"),
    ("bogus", ""),
    ("nara", ""),
)


@pytest.mark.parametrize(("raw", "expected"), COMPILE_PROVIDER_CASES)
def test_normalize_note_compile_provider(raw: str | None, expected: str) -> None:
    assert normalize_note_compile_provider(raw) == expected
