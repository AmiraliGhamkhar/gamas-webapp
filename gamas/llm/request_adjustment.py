"""Bounded request-parameter adjustments after an explicit provider rejection.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..llm_profiles import (
    find_provider_profile,
    fold_system_into_user,
)

#: Maximum number of request-parameter compatibility adjustments per attempt
#: (Gemini ``responseSchema``/``thinkingConfig`` removal, ``response_format``
#: downgrades, ``max_completion_tokens`` renames, …). Each adjustment costs one
#: extra real request, so the count is bounded even if a gateway keeps
#: rejecting a field — or rejects two spellings alternately.
MAX_COMPATIBILITY_ADJUSTMENTS = 4


_OUTPUT_CAP_ERROR_RE = re.compile(
    r"(?:max_tokens|max_completion_tokens)[^0-9]{1,80}?"
    r"(?:<=|less than or equal to|at most|cannot exceed|must not exceed|maximum[^\d]{0,15}is)"
    r"\s*(\d{3,6})\b",
    re.IGNORECASE,
)


def _is_gemini_invalid_argument(error_text: str) -> bool:
    """Gemini's canonical HTTP 400 ``INVALID_ARGUMENT`` request rejection.

    Auth/quota/permission failures are classified as :class:`LLMAuthError` and
    never reach this path; 429/5xx are transient and context/budget failures
    have their own classes. What remains is a 400-level request rejection, and
    only Google's ``INVALID_ARGUMENT`` marker is considered a possible
    structured-output incompatibility.
    """
    lower = error_text.lower()
    return "http 400" in lower and (
        "invalid_argument" in lower or "invalid argument" in lower
    )


#: Wording that marks an explicit "this field/value is not accepted" rejection.
REJECTED_MARKERS: tuple[str, ...] = (
    "unsupported parameter",
    "unknown parameter",
    "unrecognized parameter",
    "unknown field",
    "unrecognized field",
    "unknown name",
    "cannot find field",
    "not supported",
    "not allowed",
    "only supports",
    "must be 1",
    "must equal 1",
    "invalid_request",
    "invalid json schema",
)

_SCHEMA_SPECIFIC_MARKERS: tuple[str, ...] = (
    "json_schema",
    "structured_output",
    "structured output",
    "additionalproperties",
    "additional_properties",
    "minitems",
    "maxitems",
    "generated json does not match",
    "invalid json schema",
    "response_schema",
)

_RESPONSE_FORMAT_MARKERS: tuple[str, ...] = (
    "response_format",
    "json_object",
    "structured_output",
    "structured output",
    "json_schema",
    "json mode",
    "json_validate_failed",
    "failed to generate json",
    "generated json does not match",
)

_REASONING_MARKERS: tuple[str, ...] = (
    "reasoning",
    "thinking_level",
    "thinking_budget",
    "reasoning is mandatory",
    "reasoning is not supported",
)

_REASONING_EFFORT_MARKERS: tuple[str, ...] = (
    "reasoning_effort",
    "reasoning effort",
    "thinking_level",
    "thinking_budget",
    "reasoning is mandatory",
    "reasoning is not supported",
)

_THINKING_CONFIG_MARKERS: tuple[str, ...] = (
    "thinkingconfig",
    "thinking_config",
    "thinkinglevel",
    "thinking_level",
)

_MAX_TOKENS_RENAME_MARKERS: tuple[str, ...] = (
    "unsupported",
    "not supported",
    "unknown parameter",
    "unrecognized",
    "not allowed",
)

_SYSTEM_REJECTION_MARKERS: tuple[str, ...] = (
    "developer instruction",
    "systeminstruction",
    "system_instruction",
    "system role",
    "role 'system'",
    'role "system"',
    "system prompt",
    "system message",
    "system instructions",
    "does not support system",
)


@dataclass(slots=True)
class RejectionContext:
    """One rejected request: the mutable payload and the provider's error text."""

    payload: dict
    error_text: str
    allow_json_object_fallback: bool
    provider_slug: str
    lower: str = field(init=False)

    def __post_init__(self) -> None:
        self.lower = self.error_text.lower()

    def mentions(self, markers: tuple[str, ...]) -> bool:
        return any(marker in self.lower for marker in markers)

    @property
    def explicitly_rejected(self) -> bool:
        return self.mentions(REJECTED_MARKERS)

    def generation_config(self) -> dict | None:
        config = self.payload.get("generationConfig")
        return config if isinstance(config, dict) else None

    def gemini_response_format(self) -> tuple[dict, dict] | None:
        """``(generationConfig, responseFormat.text config)`` when responseFormat is set."""
        config = self.generation_config()
        if config is None:
            return None
        response_format = config.get("responseFormat")
        if not isinstance(response_format, dict):
            return None
        response_text = response_format.get("text")
        return config, (response_text if isinstance(response_text, dict) else {})


class RejectionRule(Protocol):
    """One ordered compatibility adjustment.

    ``apply`` mutates the payload and returns the adjustment name, or ``None``
    when nothing was adjusted (evaluation then continues with the next rule).
    """

    def matches(self, ctx: RejectionContext) -> bool: ...

    def apply(self, ctx: RejectionContext) -> str | None: ...


def _is_json_schema_format(value: object) -> bool:
    return isinstance(value, dict) and value.get("type") == "json_schema"


class NoEndpointsRule:
    """OpenRouter "no endpoints found": drop the first optional routing/format field."""

    _DROP_ORDER = ("provider", "reasoning", "reasoning_effort", "response_format")

    def matches(self, ctx: RejectionContext) -> bool:
        return "no endpoints found" in ctx.lower

    def apply(self, ctx: RejectionContext) -> str | None:
        payload = ctx.payload
        if _is_json_schema_format(payload.get("response_format")):
            if ctx.allow_json_object_fallback:
                payload["response_format"] = {"type": "json_object"}
                return "response_format.json_schema_to_json_object"
            payload.pop("response_format", None)
            return "response_format"
        for key in self._DROP_ORDER:
            if key in payload:
                payload.pop(key, None)
                return key
        return None


class SchemaToJsonObjectRule:
    """A rejected JSON schema degrades to JSON-object mode when that is supported."""

    def matches(self, ctx: RejectionContext) -> bool:
        return (
            "response_format" in ctx.payload
            and _is_json_schema_format(ctx.payload.get("response_format"))
            and ctx.allow_json_object_fallback
            and "json_object" not in ctx.lower
            and (
                ctx.mentions(_SCHEMA_SPECIFIC_MARKERS)
                or ("strict" in ctx.lower and "schema" in ctx.lower)
            )
        )

    def apply(self, ctx: RejectionContext) -> str | None:
        ctx.payload["response_format"] = {"type": "json_object"}
        return "response_format.json_schema_to_json_object"


@dataclass(frozen=True, slots=True)
class DropFieldRule:
    """Remove one top-level field the error names (optionally only on explicit rejection)."""

    key: str
    markers: tuple[str, ...]
    require_rejection: bool = False

    def matches(self, ctx: RejectionContext) -> bool:
        return (
            self.key in ctx.payload
            and ctx.mentions(self.markers)
            and (not self.require_rejection or ctx.explicitly_rejected)
        )

    def apply(self, ctx: RejectionContext) -> str | None:
        ctx.payload.pop(self.key, None)
        return self.key


def _drops_schema_on_invalid_argument(provider_slug: str) -> bool:
    profile = find_provider_profile(provider_slug)
    return profile is not None and profile.invalid_argument_drops_schema


class GeminiInvalidArgumentSchemaRule:
    """Gemini 400 ``INVALID_ARGUMENT`` on a structured request drops only the schema.

    The documented JSON MIME type and local strict parsing are kept.
    """

    def matches(self, ctx: RejectionContext) -> bool:
        found = ctx.gemini_response_format()
        return (
            found is not None
            and _drops_schema_on_invalid_argument(ctx.provider_slug)
            and "schema" in found[1]
            and _is_gemini_invalid_argument(ctx.error_text)
        )

    def apply(self, ctx: RejectionContext) -> str | None:
        _config, text_config = ctx.gemini_response_format()  # type: ignore[misc]
        text_config.pop("schema", None)
        return "generationConfig.responseFormat.text.schema_invalid_argument"


class GeminiResponseFormatRejectedRule:
    """An explicitly rejected ``responseFormat``: drop its schema, else the whole field."""

    def matches(self, ctx: RejectionContext) -> bool:
        return (
            ctx.gemini_response_format() is not None
            and "responseformat" in ctx.lower
            and ctx.explicitly_rejected
        )

    def apply(self, ctx: RejectionContext) -> str | None:
        config, text_config = ctx.gemini_response_format()  # type: ignore[misc]
        if "schema" in text_config and "schema" in ctx.lower:
            text_config.pop("schema", None)
            return "generationConfig.responseFormat.text.schema"
        config.pop("responseFormat", None)
        return "generationConfig.responseFormat"


class GeminiTextSchemaRejectedRule:
    """An explicitly rejected ``responseFormat.text.schema``."""

    def matches(self, ctx: RejectionContext) -> bool:
        found = ctx.gemini_response_format()
        return (
            found is not None
            and "schema" in found[1]
            and "schema" in ctx.lower
            and ctx.explicitly_rejected
        )

    def apply(self, ctx: RejectionContext) -> str | None:
        _config, text_config = ctx.gemini_response_format()  # type: ignore[misc]
        text_config.pop("schema", None)
        return "generationConfig.responseFormat.text.schema"


@dataclass(frozen=True, slots=True)
class GenerationConfigDropRule:
    """Remove one explicitly rejected ``generationConfig`` field."""

    key: str
    markers: tuple[str, ...]

    def matches(self, ctx: RejectionContext) -> bool:
        config = ctx.generation_config()
        return (
            config is not None
            and self.key in config
            and ctx.mentions(self.markers)
            and ctx.explicitly_rejected
        )

    def apply(self, ctx: RejectionContext) -> str | None:
        config = ctx.generation_config()
        assert config is not None
        config.pop(self.key, None)
        return f"generationConfig.{self.key}"


class MaxTokensToMaxCompletionTokensRule:
    """``max_tokens`` rejected in favour of ``max_completion_tokens``."""

    def matches(self, ctx: RejectionContext) -> bool:
        return (
            "max_tokens" in ctx.payload
            and "max_tokens" in ctx.lower
            and "max_completion_tokens" in ctx.lower
            and ctx.mentions(_MAX_TOKENS_RENAME_MARKERS)
        )

    def apply(self, ctx: RejectionContext) -> str | None:
        ctx.payload["max_completion_tokens"] = ctx.payload.pop("max_tokens")
        return "max_tokens_to_max_completion_tokens"


class MaxCompletionTokensToMaxTokensRule:
    """``max_completion_tokens`` rejected: fall back to ``max_tokens``."""

    def matches(self, ctx: RejectionContext) -> bool:
        return (
            "max_completion_tokens" in ctx.payload
            and "max_completion_tokens" in ctx.lower
            and ctx.explicitly_rejected
            and "max_tokens" not in ctx.payload
        )

    def apply(self, ctx: RejectionContext) -> str | None:
        ctx.payload["max_tokens"] = ctx.payload.pop("max_completion_tokens")
        return "max_completion_tokens_to_max_tokens"


class OutputCapClampRule:
    """Clamp the output budget to a smaller cap the provider stated."""

    _KEYS = ("max_tokens", "max_completion_tokens")

    def matches(self, ctx: RejectionContext) -> bool:
        return any(_int_budget(ctx.payload.get(key)) is not None for key in self._KEYS)

    def apply(self, ctx: RejectionContext) -> str | None:
        for budget_key in self._KEYS:
            current_budget = _int_budget(ctx.payload.get(budget_key))
            if current_budget is None:
                continue
            cap_match = _OUTPUT_CAP_ERROR_RE.search(ctx.error_text)
            if cap_match is None:
                continue
            cap_val = int(cap_match.group(1))
            if 0 < cap_val < current_budget:
                ctx.payload[budget_key] = cap_val
                return f"{budget_key}_clamped"
        return None


def _int_budget(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


class SystemInstructionFoldRule:
    """Gemini rejected ``systemInstruction``: fold it into the first user turn.

    The field is removed even when there is no user turn to fold into; the
    messages rule below then gets its chance (historic behaviour, pinned by
    ``tests/test_llm_characterization.py``).
    """

    def matches(self, ctx: RejectionContext) -> bool:
        return ctx.mentions(_SYSTEM_REJECTION_MARKERS) and "systemInstruction" in ctx.payload

    def apply(self, ctx: RejectionContext) -> str | None:
        sys_obj = ctx.payload.pop("systemInstruction")
        sys_parts = (sys_obj.get("parts") if isinstance(sys_obj, dict) else None) or []
        sys_text = "\n".join(
            str(part.get("text", ""))
            for part in sys_parts
            if isinstance(part, dict) and part.get("text")
        )
        first_part = _first_user_part(ctx.payload.get("contents"))
        if first_part is None:
            return None
        first_part["text"] = fold_system_into_user(sys_text, str(first_part.get("text", "")))
        return "systemInstruction.folded_into_user"


def _first_user_part(contents: object) -> dict | None:
    if not isinstance(contents, list) or not contents:
        return None
    first_turn = contents[0]
    if not isinstance(first_turn, dict):
        return None
    parts = first_turn.get("parts")
    if isinstance(parts, list) and parts and isinstance(parts[0], dict):
        return parts[0]
    return None


class SystemMessagesFoldRule:
    """OpenAI-style ``system`` messages rejected: fold them into the first user message."""

    def matches(self, ctx: RejectionContext) -> bool:
        return ctx.mentions(_SYSTEM_REJECTION_MARKERS) and isinstance(
            ctx.payload.get("messages"), list
        )

    def apply(self, ctx: RejectionContext) -> str | None:
        sys_chunks: list[str] = []
        remaining: list[dict[str, Any]] = []
        for msg in ctx.payload["messages"]:
            if isinstance(msg, dict) and msg.get("role") == "system":
                sys_chunks.append(str(msg.get("content", "")))
            elif isinstance(msg, dict):
                remaining.append(msg)
        if not (sys_chunks and remaining):
            return None
        sys_text = "\n\n".join(chunk for chunk in sys_chunks if chunk.strip())
        for msg in remaining:
            if msg.get("role") == "user":
                msg["content"] = fold_system_into_user(sys_text, str(msg.get("content", "")))
                ctx.payload["messages"] = remaining
                return "messages.system_folded_into_user"
        return None


#: Evaluation order is part of the contract: the first rule whose ``apply``
#: returns a name wins, and only that one field changes per rejected request.
REJECTION_RULES: tuple[RejectionRule, ...] = (
    NoEndpointsRule(),
    SchemaToJsonObjectRule(),
    DropFieldRule("response_format", _RESPONSE_FORMAT_MARKERS),
    DropFieldRule("reasoning", _REASONING_MARKERS),
    DropFieldRule("reasoning_effort", _REASONING_EFFORT_MARKERS),
    DropFieldRule("provider", ("provider",), require_rejection=True),
    GeminiInvalidArgumentSchemaRule(),
    GeminiResponseFormatRejectedRule(),
    GeminiTextSchemaRejectedRule(),
    GenerationConfigDropRule("thinkingConfig", _THINKING_CONFIG_MARKERS),
    GenerationConfigDropRule("temperature", ("temperature",)),
    MaxTokensToMaxCompletionTokensRule(),
    MaxCompletionTokensToMaxTokensRule(),
    OutputCapClampRule(),
    DropFieldRule("temperature", ("temperature",), require_rejection=True),
    SystemInstructionFoldRule(),
    SystemMessagesFoldRule(),
)


def _adjust_rejected_request_param(
    payload: dict,
    error_text: str,
    *,
    allow_json_object_fallback: bool = True,
    provider_slug: str = "",
) -> str | None:
    """Adjust a request field after an explicit 400/404/422 parameter rejection.

    Gemini compatibility is narrowly scoped to rejected documented fields: a
    400 ``INVALID_ARGUMENT`` on a structured request removes only its optional
    schema, retaining the JSON MIME type for local parsing. Explicitly rejected
    request-shape fields are removed one at a time, within the global bounded
    adjustment budget (:data:`MAX_COMPATIBILITY_ADJUSTMENTS`, enforced by the
    caller). Rules are evaluated in :data:`REJECTION_RULES` order.
    """
    ctx = RejectionContext(
        payload=payload,
        error_text=error_text,
        allow_json_object_fallback=allow_json_object_fallback,
        provider_slug=provider_slug,
    )
    for rule in REJECTION_RULES:
        if rule.matches(ctx):
            adjustment = rule.apply(ctx)
            if adjustment is not None:
                return adjustment
    return None


_STREAM_OPTIONS_MARKERS: tuple[str, ...] = ("stream_options", "include_usage")
_STREAMING_UNSUPPORTED_MARKERS: tuple[str, ...] = (
    "streaming is not supported",
    "stream is not supported",
    "streaming not supported",
    "cannot stream",
)


def stream_options_rejected(err_lower: str) -> bool:
    """The provider rejected ``stream_options`` (usage-in-stream) on a streamed request."""
    return any(marker in err_lower for marker in _STREAM_OPTIONS_MARKERS)


def streaming_rejected(err_lower: str) -> bool:
    """The provider does not support streaming for this request."""
    return any(marker in err_lower for marker in _STREAMING_UNSUPPORTED_MARKERS)
