"""Provider wire-format dialects: request building and response parsing.
"""

from __future__ import annotations

import logging
import re
from typing import Any, NoReturn
from urllib.parse import quote, urlsplit, urlunsplit

from ..config import NoteRoute, Settings, note_routes
from ..http.provider_errors import sanitize_error_text as _sanitize_error_text
from ..llm_profiles import (
    fold_system_into_user,
    get_provider_profile,
    to_gemini_response_format_schema,
)
from ..protocols import LLMProviderDialect
from .errors import (
    LLMAuthError,
    LLMOutputBudgetError,
    LLMResponseError,
)
from .redaction import (
    _sanitize_prompt_text,
)
from .state import (
    _sampling_temperature,
)

logger = logging.getLogger("gamas.llm")


def _endpoint(base_url: str, suffix: str) -> str:
    """Append an API path without breaking an exact endpoint's query string."""
    parsed = urlsplit(base_url)
    base_path = parsed.path.rstrip("/")
    suffix_path = "/" + suffix.strip("/")
    if base_path.endswith("/chat/completions") and suffix_path != "/chat/completions":
        base_path = base_path[: -len("/chat/completions")].rstrip("/")
    if base_path.endswith("/models") and suffix_path.startswith("/models/"):
        base_path = base_path[: -len("/models")].rstrip("/")
    path = base_path if base_path.endswith(suffix_path) else base_path + suffix_path
    return urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, parsed.fragment))


def _clean_api_key(key: str | None) -> str:
    raw = (key or "").strip()
    if not raw:
        return ""
    return re.sub(r"^bearer\s+", "", raw, flags=re.IGNORECASE).strip()


def _gemini_model_id(model: str) -> str:
    """Normalize a Gemini model name for ``/v1beta/models/<id>`` URL paths."""
    raw = model.strip().removeprefix("models/")
    for suffix in (":generateContent", ":streamGenerateContent"):
        if raw.endswith(suffix):
            raw = raw[: -len(suffix)]
    return quote(raw.strip(), safe="")


def _openrouter_model_path(model: str) -> str:
    """Encode an OpenRouter ``author/slug[:variant]`` model id for URL paths."""
    parts = [part for part in model.strip().split("/") if part]
    return "/".join(quote(part, safe=":-._~") for part in parts)


def _gemini_response_format_schema(node: object) -> object:
    """Convert JSON Schema for Gemini 3.x native ``responseFormat.text.schema``."""
    return to_gemini_response_format_schema(node)


#: Gemini FinishReason values that report safety, policy or recitation blocks
#: (https://ai.google.dev/api/generate-content#FinishReason).
GEMINI_BLOCKED_FINISH_REASONS = frozenset(
    {
        "SAFETY",
        "RECITATION",
        "PROHIBITED_CONTENT",
        "BLOCKLIST",
        "SPII",
        "LANGUAGE",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
        "IMAGE_RECITATION",
        "ESCALATION",
        "PUP_LIMITED_DISABLED",
    }
)

#: Gemini FinishReason values that report a malformed generation or signature error.
GEMINI_MALFORMED_FINISH_REASONS = frozenset(
    {
        "MALFORMED_FUNCTION_CALL",
        "MALFORMED_RESPONSE",
        "UNEXPECTED_TOOL_CALL",
        "TOO_MANY_TOOL_CALLS",
        "MISSING_THOUGHT_SIGNATURE",
    }
)

#: OpenAI/OpenRouter finish_reason / native_finish_reason values for content filters.
OPENAI_BLOCKED_FINISH_REASONS = frozenset(
    {
        "content_filter",
        "safety",
        "recitation",
        "prohibited_content",
        "blocklist",
        "spii",
    }
)


#: Finish reasons that mean "the model stopped because the answer was done".
#: Every *other* reason (a documented block, a documented truncation, a stream
#: that never reported one, or a value a future provider adds) is handled
#: explicitly: an unrecognised reason is not evidence of a complete answer.
GEMINI_COMPLETE_FINISH_REASONS = frozenset({"STOP", "FINISH_REASON_UNSPECIFIED"})
OPENAI_COMPLETE_FINISH_REASONS = frozenset({"stop", "end_turn", "eos", "eos_token"})


def _usage_count(value: object) -> int | None:
    """One token count from a provider usage block, or ``None`` if unusable."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _output_budget_error() -> LLMOutputBudgetError:
    return LLMOutputBudgetError(
        "پاسخ سرویس تولید جزوه پیش از پایان به سقف توکن خروجی رسید "
        "(NOTE_MAX_OUTPUT_TOKENS را افزایش دهید)."
    )


def _blocked_response_error(reason: str) -> LLMResponseError:
    return LLMResponseError(
        f"پاسخ سرویس تولید جزوه مسدود شد ({_sanitize_error_text(reason)})."
    )


def _openai_blocked_reason(finish_reason: str, native_reason: str) -> str:
    """The content-filter reason a choice reports (finish first, then native)."""
    if finish_reason in OPENAI_BLOCKED_FINISH_REASONS:
        return finish_reason
    if native_reason in OPENAI_BLOCKED_FINISH_REASONS:
        return native_reason
    return ""


def _openai_content_text(content: object) -> str:
    """Answer text of an OpenAI ``message.content`` (string or list of parts)."""
    if isinstance(content, list):
        return "".join(
            str(part.get("text", ""))
            for part in content
            if isinstance(part, dict)
            and part.get("type") not in ("thinking", "reasoning")
            and part.get("thought") is not True
        )
    return "" if content is None else str(content)


def _raise_for_unknown_openai_finish(finish_reason: str, native_reason: str) -> None:
    unknown_reason = (
        finish_reason
        if finish_reason and finish_reason not in OPENAI_COMPLETE_FINISH_REASONS
        and finish_reason not in OPENAI_BLOCKED_FINISH_REASONS
        and native_reason not in OPENAI_COMPLETE_FINISH_REASONS
        else ""
    )
    if unknown_reason:
        # "error"/"incomplete"/a future value: the provider did not report a
        # normal end of the answer, so it must not be treated as complete.
        raise LLMResponseError(
            "پاسخ سرویس تولید جزوه با وضعیت پایان ناشناخته برگشت "
            f"({_sanitize_error_text(unknown_reason)})."
        )


def _raise_for_prompt_block(payload: dict[str, Any]) -> None:
    feedback = payload.get("promptFeedback")
    if isinstance(feedback, dict) and isinstance(feedback.get("blockReason"), str):
        reason = _sanitize_error_text(feedback["blockReason"])
        raise LLMResponseError(f"پاسخ سرویس تولید جزوه مسدود شد ({reason}).")


def _raise_for_gemini_stop_reason(finish_reason: str) -> None:
    if finish_reason in GEMINI_BLOCKED_FINISH_REASONS:
        raise _blocked_response_error(finish_reason)
    if finish_reason in GEMINI_MALFORMED_FINISH_REASONS:
        raise LLMResponseError(
            f"پاسخ سرویس تولید جزوه ناقص یا نامعتبر بود ({_sanitize_error_text(finish_reason)})."
        )


def _gemini_answer_text(parts: list) -> tuple[str, bool]:
    """``(answer text, saw a thought part)`` of a Gemini candidate's parts."""
    answer_chunks: list[str] = []
    saw_thought = False
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("thought") is True:
            saw_thought = True
            continue
        if "text" in part and part.get("text") is not None:
            answer_chunks.append(str(part.get("text", "")))
    return "".join(answer_chunks), saw_thought


class OpenAIDialect:
    """OpenAI-compatible wire-format dialect (AvalAI, OpenRouter, generic)."""

    style = "openai"

    def build_post_request(
        self,
        route: NoteRoute,
        settings: Settings,
        system: str,
        user: str,
        *,
        schema: dict[str, Any] | None = None,
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        key = _clean_api_key(route.api_key)
        model = route.model.strip()
        profile = get_provider_profile(route.slug)
        model_profile = profile.model_profile_for(route)
        streaming = (
            model_profile.supports_streaming
            and float(getattr(settings, "note_ttfb_timeout", 0.0) or 0.0) > 0
        )
        max_tokens = profile.clamp_output_tokens(route, settings.note_max_output_tokens, settings)
        headers: dict[str, str] = {"Authorization": f"Bearer {key}"} if key else {}
        for header_name, header_value in profile.extra_headers:
            headers.setdefault(header_name, header_value)
        for header_name, header_value in getattr(route, "extra_headers", ()) or ():
            headers.setdefault(header_name, header_value)
        use_system = (
            bool(system.strip())
            and profile.supports_system_prompt
            and model_profile.supports_system_prompt
        )
        if use_system:
            messages = [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ]
        elif system.strip():
            messages = [
                {"role": "user", "content": fold_system_into_user(system, user)},
            ]
        else:
            messages = [{"role": "user", "content": user}]
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if model_profile.send_sampling_params:
            payload["temperature"] = _sampling_temperature()
        response_format = profile.build_response_format(
            route, settings, schema, streaming=streaming
        )
        if response_format is not None:
            payload["response_format"] = response_format
        profile.apply_openai_extras(payload, route, settings)
        return _endpoint(route.base_url, "chat/completions"), headers, payload

    def build_get_request(
        self,
        route: NoteRoute,
        target: str = "models",
    ) -> tuple[str, dict[str, str]]:
        key = _clean_api_key(route.api_key)
        clean_target = target.strip().strip("/")
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        for header_name, header_value in getattr(route, "extra_headers", ()) or ():
            headers.setdefault(header_name, header_value)
        if clean_target == "model_endpoints":
            model_path = _openrouter_model_path(route.model)
            return _endpoint(route.base_url, f"models/{model_path}/endpoints"), headers
        if clean_target == "model":
            model_path = _openrouter_model_path(route.model)
            return _endpoint(route.base_url, f"models/{model_path}"), headers
        return _endpoint(route.base_url, clean_target or "models"), headers

    def is_output_truncated(self, payload: dict[str, Any]) -> bool:
        try:
            choice = payload["choices"][0]
            finish = str(choice.get("finish_reason") or "").strip().lower()
            native = str(choice.get("native_finish_reason") or "").strip().lower()
            return finish in ("length", "max_tokens", "continuation") or native in (
                "length",
                "max_tokens",
                "continuation",
            )
        except (AttributeError, KeyError, IndexError, TypeError):
            return False

    def is_reasoning_exhausted(self, payload: dict[str, Any]) -> bool:
        usage = payload.get("usage")
        if isinstance(usage, dict):
            details = usage.get("completion_tokens_details")
            if isinstance(details, dict):
                reasoning = _usage_count(details.get("reasoning_tokens"))
                completion = _usage_count(usage.get("completion_tokens"))
                if reasoning is not None and reasoning > 0 and (
                    completion is None or reasoning >= completion
                ):
                    return True
        try:
            message = payload["choices"][0]["message"]
            if isinstance(message, dict):
                for key in ("reasoning", "reasoning_content"):
                    val = message.get(key)
                    if isinstance(val, str) and val.strip():
                        return True
                details_list = message.get("reasoning_details")
                if isinstance(details_list, list) and len(details_list) > 0:
                    return True
        except (AttributeError, KeyError, IndexError, TypeError):
            pass
        return False

    def parse_response(self, payload: dict[str, Any]) -> str:
        choice = payload["choices"][0]
        if not isinstance(choice, dict):
            raise TypeError("choice is not a dict")
        finish_reason_lower = str(choice.get("finish_reason") or "").strip().lower()
        native_reason_lower = str(choice.get("native_finish_reason") or "").strip().lower()
        blocked_reason = _openai_blocked_reason(finish_reason_lower, native_reason_lower)
        message = choice.get("message")
        if not isinstance(message, dict):
            if blocked_reason:
                raise _blocked_response_error(blocked_reason)
            message = choice["message"]
        content = (
            message.get("content")
            if isinstance(message, dict)
            else choice["message"]["content"]
        )
        text = _openai_content_text(content)
        if not text.strip():
            self._raise_for_empty_answer(payload, message, blocked_reason)
        _raise_for_unknown_openai_finish(finish_reason_lower, native_reason_lower)
        return text

    def _raise_for_empty_answer(
        self, payload: dict[str, Any], message: object, blocked_reason: str
    ) -> None:
        if blocked_reason:
            raise _blocked_response_error(blocked_reason)
        refusal = message.get("refusal") if isinstance(message, dict) else None
        if isinstance(refusal, str) and refusal.strip():
            raise LLMResponseError("پاسخ سرویس تولید جزوه مسدود شد (refusal).")
        if self.is_reasoning_exhausted(payload):
            raise _output_budget_error()

    def extract_usage(
        self, payload: dict[str, Any]
    ) -> tuple[str, int | None, int | None, int | None]:
        model = payload.get("model") or payload.get("modelVersion") or ""
        input_tokens = output_tokens = total_tokens = None
        usage = payload.get("usage")
        if isinstance(usage, dict):
            input_tokens = _usage_count(usage.get("prompt_tokens"))
            output_tokens = _usage_count(usage.get("completion_tokens"))
            total_tokens = _usage_count(usage.get("total_tokens"))
        if total_tokens is None and input_tokens is not None and output_tokens is not None:
            total_tokens = input_tokens + output_tokens
        return str(model), input_tokens, output_tokens, total_tokens


class GeminiDialect:
    """Google Gemini ``generateContent`` wire-format dialect."""

    style = "gemini"

    def build_post_request(
        self,
        route: NoteRoute,
        settings: Settings,
        system: str,
        user: str,
        *,
        schema: dict[str, Any] | None = None,
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        key = _clean_api_key(route.api_key)
        if not key:
            raise LLMAuthError("کلید سرویس تولید جزوه تنظیم نشده است.")
        profile = get_provider_profile(route.slug)
        model_profile = profile.model_profile_for(route)
        model_id = _gemini_model_id(route.model.strip())
        url = _endpoint(route.base_url, f"models/{model_id}:generateContent")
        headers: dict[str, str] = {"x-goog-api-key": key}
        for header_name, header_value in profile.extra_headers:
            headers.setdefault(header_name, header_value)
        max_output_tokens = profile.clamp_output_tokens(
            route, settings.note_max_output_tokens, settings
        )
        generation_config: dict[str, Any] = {
            "maxOutputTokens": max_output_tokens,
        }
        if model_profile.send_sampling_params:
            generation_config["temperature"] = _sampling_temperature()
        if model_profile.gemini_response_format_style == "response_format":
            response_text: dict[str, Any] = {"mimeType": "APPLICATION_JSON"}
            if schema is not None and bool(
                getattr(settings, "note_structured_output", True)
            ):
                response_text["schema"] = _gemini_response_format_schema(schema)
            generation_config["responseFormat"] = {"text": response_text}
        if model_profile.gemini_thinking_style == "thinking_level":
            generation_config["thinkingConfig"] = {
                "thinkingLevel": settings.gemini_thinking_level.upper(),
            }
        use_system = (
            bool(system.strip())
            and profile.supports_system_prompt
            and model_profile.supports_system_prompt
        )
        if use_system:
            payload: dict[str, Any] = {
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "systemInstruction": {"parts": [{"text": system}]},
                "generationConfig": generation_config,
            }
        else:
            combined_user = (
                fold_system_into_user(system, user) if system.strip() else user
            )
            payload = {
                "contents": [{"role": "user", "parts": [{"text": combined_user}]}],
                "generationConfig": generation_config,
            }
        return url, headers, payload

    def build_get_request(
        self,
        route: NoteRoute,
        target: str = "models",
    ) -> tuple[str, dict[str, str]]:
        key = _clean_api_key(route.api_key)
        if not key:
            raise LLMAuthError("کلید سرویس تولید جزوه تنظیم نشده است.")
        clean_target = target.strip().strip("/")
        headers = {"x-goog-api-key": key}
        if clean_target == "model":
            model_id = _gemini_model_id(route.model)
            return _endpoint(route.base_url, f"models/{model_id}"), headers
        return _endpoint(route.base_url, clean_target or "models"), headers

    def is_output_truncated(self, payload: dict[str, Any]) -> bool:
        try:
            reason = str(payload["candidates"][0].get("finishReason") or "").strip().upper()
            return reason in ("MAX_TOKENS", "CONTINUATION", "LENGTH")
        except (AttributeError, KeyError, IndexError, TypeError):
            return False

    def is_reasoning_exhausted(self, payload: dict[str, Any]) -> bool:
        usage = payload.get("usageMetadata")
        if isinstance(usage, dict):
            thoughts = _usage_count(usage.get("thoughtsTokenCount"))
            if thoughts is not None and thoughts > 0:
                return True
        return False

    def parse_response(self, payload: dict[str, Any]) -> str:
        candidates = payload.get("candidates")
        if not candidates:
            _raise_for_prompt_block(payload)
            raise LLMResponseError("پاسخ سرویس تولید جزوه خالی یا نامعتبر است.")
        first_candidate = candidates[0]
        if not isinstance(first_candidate, dict):
            raise TypeError("candidate is not a dict")
        finish_reason = str(first_candidate.get("finishReason") or "").strip().upper()
        _raise_for_gemini_stop_reason(finish_reason)
        content_obj = first_candidate.get("content")
        if not isinstance(content_obj, dict) or not isinstance(
            content_obj.get("parts"), list
        ):
            self._raise_for_missing_parts(payload, content_obj)
        text, saw_thought = _gemini_answer_text(content_obj["parts"])
        if not text.strip() and (saw_thought or self.is_reasoning_exhausted(payload)):
            raise _output_budget_error()
        if (finish_reason and finish_reason not in GEMINI_COMPLETE_FINISH_REASONS
                and finish_reason not in GEMINI_BLOCKED_FINISH_REASONS
                and finish_reason not in GEMINI_MALFORMED_FINISH_REASONS
                and finish_reason not in ("MAX_TOKENS", "CONTINUATION", "LENGTH")):
            # A reason this code does not know cannot prove a complete answer
            # ("OTHER", a new enum value, a gateway-specific string).
            raise LLMResponseError(
                "پاسخ سرویس تولید جزوه با وضعیت پایان ناشناخته برگشت "
                f"({_sanitize_error_text(finish_reason)})."
            )
        return text

    def _raise_for_missing_parts(self, payload: dict[str, Any], content_obj: object) -> NoReturn:
        _raise_for_prompt_block(payload)
        if self.is_reasoning_exhausted(payload):
            raise _output_budget_error()
        if content_obj is None or (
            isinstance(content_obj, dict) and "parts" not in content_obj
        ):
            raise LLMResponseError("پاسخ سرویس تولید جزوه خالی بود.")
        raise KeyError("parts")

    def extract_usage(
        self, payload: dict[str, Any]
    ) -> tuple[str, int | None, int | None, int | None]:
        model = payload.get("model") or payload.get("modelVersion") or ""
        input_tokens = output_tokens = total_tokens = None
        usage = payload.get("usageMetadata")
        if isinstance(usage, dict):
            input_tokens = _usage_count(usage.get("promptTokenCount"))
            output_tokens = _usage_count(usage.get("candidatesTokenCount"))
            total_tokens = _usage_count(usage.get("totalTokenCount"))
        if total_tokens is None and input_tokens is not None and output_tokens is not None:
            total_tokens = input_tokens + output_tokens
        return str(model), input_tokens, output_tokens, total_tokens


_DEFAULT_DIALECT: LLMProviderDialect = OpenAIDialect()

#: Wire-format dialects by request style. The approved providers map to these
#: styles in ``config.NOTE_REQUEST_STYLE`` (``avalai``/``openrouter`` ->
#: ``openai``, ``gemini`` -> ``gemini``).
DIALECTS: dict[str, LLMProviderDialect] = {
    "openai": _DEFAULT_DIALECT,
    "gemini": GeminiDialect(),
}


def register_llm_dialect(dialect: LLMProviderDialect) -> None:
    """Register or override a wire-format dialect strategy (OCP extension point)."""
    DIALECTS[dialect.style] = dialect


def get_dialect(style: str) -> LLMProviderDialect:
    """Return the wire-format dialect strategy for *style* (defaults to OpenAI)."""
    return DIALECTS.get(style, _DEFAULT_DIALECT)


def _build_request_for(
    route: NoteRoute,
    settings: Settings,
    system: str,
    user: str,
    *,
    schema: dict | None = None,
) -> tuple[str, dict[str, str], dict]:
    """Build one provider request, filtering technical secrets at the prompt edge."""
    safe_system = _sanitize_prompt_text(system, settings)
    safe_user = _sanitize_prompt_text(user, settings)
    return get_dialect(route.style).build_post_request(
        route, settings, safe_system, safe_user, schema=schema
    )


def _build_request(
    settings: Settings, system: str, user: str, *, route: NoteRoute | None = None
) -> tuple[str, dict[str, str], dict]:
    """Build the POST request for one route — by default the first eligible one."""
    if route is None:
        routes = note_routes(settings)
        if not routes:
            raise LLMAuthError(
                "هیچ سرویس تولید جزوه‌ای پیکربندی نشده است (LLM_PROVIDER / NOTE_PROVIDERS / "
                "GEMINI_API_KEY / AVALAI_API_KEY / OPENROUTER_API_KEY / OPENAI_COMPAT_BASE_URL)."
            )
        route = routes[0]
    return _build_request_for(route, settings, system, user)


def _build_get_request_for(
    route: NoteRoute, target: str = "models"
) -> tuple[str, dict[str, str]]:
    """Build one provider's documented GET metadata request ``(url, headers)``."""
    return get_dialect(route.style).build_get_request(route, target)


def _parse_response(payload: dict, provider: str) -> str:
    """Normalize a provider response to plain text."""
    dialect = get_dialect(provider)
    if dialect.is_output_truncated(payload):
        raise LLMOutputBudgetError(
            "پاسخ سرویس تولید جزوه پیش از پایان به سقف توکن خروجی رسید "
            "(NOTE_MAX_OUTPUT_TOKENS را افزایش دهید)."
        )
    try:
        text = dialect.parse_response(payload)
    except (AttributeError, KeyError, IndexError, TypeError) as exc:
        logger.warning(
            "Note provider returned an unexpected response schema provider=%s error=%s",
            provider,
            type(exc).__name__,
        )
        raise LLMResponseError(
            "پاسخ سرویس تولید جزوه با قرارداد انتظار ما سازگار نبود."
        ) from exc
    text = text.strip()
    if not text:
        raise LLMResponseError("پاسخ سرویس تولید جزوه خالی بود.")
    return text


def _usage_summary(payload: dict, style: str) -> tuple[str, int | None, int | None, int | None]:
    """``(served_model, input_tokens, output_tokens, total_tokens)`` of a reply."""
    return get_dialect(style).extract_usage(payload)


def request_payload_output_tokens(payload: dict) -> int | None:
    """The output budget this *request* actually sends, after provider clamping.

    Read from the built payload rather than ``Settings`` so logs and operator
    probes report the effective value (including per-request overrides and any
    provider-specific cap), not merely what the environment declared.
    """
    for key in ("max_tokens", "max_completion_tokens"):
        value = payload.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    generation_config = payload.get("generationConfig")
    if isinstance(generation_config, dict):
        value = generation_config.get("maxOutputTokens")
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def _usage_detail_counts(payload: dict, style: str) -> tuple[int | None, int | None]:
    """Extract optional ``(cached_tokens, reasoning_tokens)`` from a provider response."""
    cached: int | None = None
    reasoning: int | None = None
    if style == "gemini":
        usage = payload.get("usageMetadata")
        if isinstance(usage, dict):
            cached = _usage_count(usage.get("cachedContentTokenCount"))
            reasoning = _usage_count(usage.get("thoughtsTokenCount"))
        return cached, reasoning
    usage = payload.get("usage")
    if isinstance(usage, dict):
        prompt_details = usage.get("prompt_tokens_details")
        if isinstance(prompt_details, dict):
            cached = _usage_count(prompt_details.get("cached_tokens"))
        if cached is None:
            cached = _usage_count(usage.get("prompt_cache_hit_tokens"))
        comp_details = usage.get("completion_tokens_details")
        if isinstance(comp_details, dict):
            reasoning = _usage_count(comp_details.get("reasoning_tokens"))
    return cached, reasoning
