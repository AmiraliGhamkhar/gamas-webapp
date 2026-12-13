"""Value resolvers: turn one raw setting string into a validated enum value.

Every resolver is total: an unknown or blank value resolves to the documented
default (or, for the reasoning effort and compile provider, to "provider
default" / "route order"), so a stale ``.env`` can never crash startup or
forward an unsupported value to a provider.
"""

from __future__ import annotations

import re

from .constants import (
    AUDIO_FORMAT_POLICIES,
    DEFAULT_GEMINI_THINKING_LEVEL,
    GEMINI_THINKING_LEVELS,
    NOTE_PDF_ENGINES,
    NOTE_PROVIDER_LABELS,
    NOTE_QUALITY_GATES,
    NOTE_REASONING_EFFORTS,
    RAW_TEXT_PROFILES,
)

def resolve_note_pdf_engine(value: str | None) -> str:
    """Resolve ``NOTE_PDF_ENGINE``; an unknown value defaults to ``typst``."""
    resolved = (value or "").strip().lower()
    return resolved if resolved in NOTE_PDF_ENGINES else "typst"


def resolve_note_quality_gate(value: str | None) -> str:
    """Resolve ``NOTE_QUALITY_GATE``; an unknown value means ``repair``."""
    resolved = (value or "").strip().lower()
    return resolved if resolved in NOTE_QUALITY_GATES else "repair"


def resolve_audio_format_policy(value: str | None) -> str:
    """Resolve ``AUDIO_FORMAT_POLICY``; an unknown value means ``auto``."""
    resolved = (value or "").strip().lower()
    return resolved if resolved in AUDIO_FORMAT_POLICIES else "auto"


def normalize_note_compile_provider(value: str | None) -> str:
    """Resolve ``NOTE_COMPILE_PROVIDER`` to a known note-provider slug.

    An unknown slug resolves to empty (the configured route order) instead of
    being forwarded: pinning the compile to a provider that does not exist
    would otherwise silently disable the compile pass.
    """
    resolved = (value or "").strip().lower()
    return resolved if resolved in NOTE_PROVIDER_LABELS else ""


def resolve_note_mode(mode: str | None) -> str:
    """Resolve the sole note mode to ``"full"`` for *any* input.

    CR-3 removed the two legacy compression modes. This is deliberately a
    total function: old ``NOTE_MODE`` env values, junk, stored DB values and
    ``None`` all resolve to ``"full"`` so startup and archived booklets never
    crash. ``mode`` is accepted for backward-compatible call sites only.
    """
    return "full"


def resolve_note_reasoning_effort(effort: str | None) -> str:
    """Resolve ``NOTE_REASONING_EFFORT``; empty means \"provider default\".

    An unrecognised value resolves to empty rather than being forwarded: an
    unsupported level must never become a request a provider rejects.
    """
    value = (effort or "").strip().lower()
    if value == "ultra":
        value = "max"
    return value if value in NOTE_REASONING_EFFORTS else ""


def resolve_gemini_thinking_level(level: str | None) -> str:
    """Resolve the documented Gemini 3.x thinking level enum."""
    value = (level or "").strip().lower()
    return value if value in GEMINI_THINKING_LEVELS else DEFAULT_GEMINI_THINKING_LEVEL


def resolve_raw_text_profile(profile: str | None) -> str:
    value = (profile or "").strip().lower()
    return value if value in RAW_TEXT_PROFILES else "plain"


def format_payment_card(number: str) -> str:
    """Group the stored card number for display; never alters the stored value."""
    digits = re.sub(r"\D", "", str(number))
    return " ".join(digits[index : index + 4] for index in range(0, len(digits), 4))
