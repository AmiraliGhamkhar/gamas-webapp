"""Bounded request-parameter adjustments after an explicit provider rejection.
"""

from __future__ import annotations

import re
from typing import Any

from ..llm_profiles import (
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
    adjustment budget.
    """
    lower = error_text.lower()
    rejected_markers = (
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
    if "no endpoints found" in lower:
        resp_fmt = payload.get("response_format")
        if isinstance(resp_fmt, dict) and resp_fmt.get("type") == "json_schema":
            if allow_json_object_fallback:
                payload["response_format"] = {"type": "json_object"}
                return "response_format.json_schema_to_json_object"
            payload.pop("response_format", None)
            return "response_format"
        if "provider" in payload:
            payload.pop("provider", None)
            return "provider"
        if "reasoning" in payload:
            payload.pop("reasoning", None)
            return "reasoning"
        if "reasoning_effort" in payload:
            payload.pop("reasoning_effort", None)
            return "reasoning_effort"
        if "response_format" in payload:
            payload.pop("response_format", None)
            return "response_format"

    if "response_format" in payload:
        resp_fmt = payload.get("response_format")
        is_schema_fmt = isinstance(resp_fmt, dict) and resp_fmt.get("type") == "json_schema"
        schema_specific_markers = (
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
        if (
            is_schema_fmt
            and allow_json_object_fallback
            and "json_object" not in lower
            and (
                any(marker in lower for marker in schema_specific_markers)
                or ("strict" in lower and "schema" in lower)
            )
        ):
            payload["response_format"] = {"type": "json_object"}
            return "response_format.json_schema_to_json_object"
        if any(
            marker in lower
            for marker in (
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
        ):
            payload.pop("response_format", None)
            return "response_format"

    if "reasoning" in payload and any(
        marker in lower
        for marker in (
            "reasoning",
            "thinking_level",
            "thinking_budget",
            "reasoning is mandatory",
            "reasoning is not supported",
        )
    ):
        payload.pop("reasoning", None)
        return "reasoning"

    if "reasoning_effort" in payload and any(
        marker in lower
        for marker in (
            "reasoning_effort",
            "reasoning effort",
            "thinking_level",
            "thinking_budget",
            "reasoning is mandatory",
            "reasoning is not supported",
        )
    ):
        payload.pop("reasoning_effort", None)
        return "reasoning_effort"

    if (
        "provider" in payload
        and "provider" in lower
        and any(marker in lower for marker in rejected_markers)
    ):
        payload.pop("provider", None)
        return "provider"

    generation_config = payload.get("generationConfig")
    if isinstance(generation_config, dict):
        response_format = generation_config.get("responseFormat")
        if isinstance(response_format, dict):
            response_text = response_format.get("text")
            text_config = response_text if isinstance(response_text, dict) else {}
            if (
                provider_slug == "gemini"
                and "schema" in text_config
                and _is_gemini_invalid_argument(error_text)
            ):
                # Keep the documented JSON MIME type and local strict parsing;
                # only the provider-rejected optional schema is removed.
                text_config.pop("schema", None)
                return "generationConfig.responseFormat.text.schema_invalid_argument"
            if (
                "responseformat" in lower
                and any(marker in lower for marker in rejected_markers)
            ):
                if "schema" in text_config and "schema" in lower:
                    text_config.pop("schema", None)
                    return "generationConfig.responseFormat.text.schema"
                generation_config.pop("responseFormat", None)
                return "generationConfig.responseFormat"
            if (
                "schema" in text_config
                and "schema" in lower
                and any(marker in lower for marker in rejected_markers)
            ):
                text_config.pop("schema", None)
                return "generationConfig.responseFormat.text.schema"
        if (
            "thinkingConfig" in generation_config
            and any(
                marker in lower
                for marker in (
                    "thinkingconfig",
                    "thinking_config",
                    "thinkinglevel",
                    "thinking_level",
                )
            )
            and any(marker in lower for marker in rejected_markers)
        ):
            generation_config.pop("thinkingConfig", None)
            return "generationConfig.thinkingConfig"
        if (
            "temperature" in generation_config
            and "temperature" in lower
            and any(marker in lower for marker in rejected_markers)
        ):
            generation_config.pop("temperature", None)
            return "generationConfig.temperature"
    if (
        "max_tokens" in payload
        and "max_tokens" in lower
        and "max_completion_tokens" in lower
        and any(
            marker in lower
            for marker in (
                "unsupported",
                "not supported",
                "unknown parameter",
                "unrecognized",
                "not allowed",
            )
        )
    ):
        payload["max_completion_tokens"] = payload.pop("max_tokens")
        return "max_tokens_to_max_completion_tokens"
    if (
        "max_completion_tokens" in payload
        and "max_completion_tokens" in lower
        and any(marker in lower for marker in rejected_markers)
        and "max_tokens" not in payload
    ):
        payload["max_tokens"] = payload.pop("max_completion_tokens")
        return "max_completion_tokens_to_max_tokens"
    for budget_key in ("max_tokens", "max_completion_tokens"):
        current_budget = payload.get(budget_key)
        if isinstance(current_budget, int) and not isinstance(current_budget, bool):
            cap_match = _OUTPUT_CAP_ERROR_RE.search(error_text)
            if cap_match is not None:
                cap_val = int(cap_match.group(1))
                if 0 < cap_val < current_budget:
                    payload[budget_key] = cap_val
                    return f"{budget_key}_clamped"
    if (
        "temperature" in payload
        and "temperature" in lower
        and any(marker in lower for marker in rejected_markers)
    ):
        payload.pop("temperature", None)
        return "temperature"

    system_rejection_markers = (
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
    if any(marker in lower for marker in system_rejection_markers):
        if "systemInstruction" in payload:
            sys_obj = payload.pop("systemInstruction")
            sys_parts = (
                sys_obj.get("parts") if isinstance(sys_obj, dict) else None
            ) or []
            sys_text = "\n".join(
                str(part.get("text", ""))
                for part in sys_parts
                if isinstance(part, dict) and part.get("text")
            )
            contents = payload.get("contents")
            if isinstance(contents, list) and contents:
                first_turn = contents[0]
                if isinstance(first_turn, dict):
                    parts = first_turn.get("parts")
                    if isinstance(parts, list) and parts and isinstance(parts[0], dict):
                        user_text = str(parts[0].get("text", ""))
                        parts[0]["text"] = fold_system_into_user(sys_text, user_text)
                        return "systemInstruction.folded_into_user"
        messages = payload.get("messages")
        if isinstance(messages, list):
            sys_chunks: list[str] = []
            remaining: list[dict[str, Any]] = []
            for msg in messages:
                if isinstance(msg, dict) and msg.get("role") == "system":
                    sys_chunks.append(str(msg.get("content", "")))
                elif isinstance(msg, dict):
                    remaining.append(msg)
            if sys_chunks and remaining:
                sys_text = "\n\n".join(chunk for chunk in sys_chunks if chunk.strip())
                for msg in remaining:
                    if msg.get("role") == "user":
                        msg["content"] = fold_system_into_user(
                            sys_text, str(msg.get("content", ""))
                        )
                        payload["messages"] = remaining
                        return "messages.system_folded_into_user"
    return None
