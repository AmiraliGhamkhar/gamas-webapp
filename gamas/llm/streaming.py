"""Streaming (SSE) completion for one route.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import aiohttp

from ..config import NoteRoute, Settings
from ..llm_profiles import (
    get_provider_profile,
)
from ._json import (
    _loads,
)
from .dialects import (
    _parse_response,
    request_payload_output_tokens,
)
from .errors import (
    LLMResponseError,
    _error_from_payload,
    _error_from_response,
    _has_error_content,
    _infer_in_body_error_status,
    _raise_if_in_body_error,
    _TTFBTimeoutError,
)
from .telemetry import (
    _log_usage,
)
from . import transport as _transport
from .transport import (
    LLM_CONNECT_TIMEOUT_SECONDS,
    _read_bounded_body,
)

logger = logging.getLogger("gamas.llm")


def _stream_text(value: object) -> str:
    """The text of a streamed ``content`` value, in either gateway shape.

    Some gateways stream ``content`` as a list of text parts (the same shape the
    non-streaming body uses). ``str(value)`` on that would ship a Python repr to
    the note parser, so the parts are joined exactly like ``parse_response``.
    """
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "".join(
            str(part.get("text", ""))
            for part in value
            if isinstance(part, dict)
            and part.get("type") not in ("thinking", "reasoning")
            and part.get("thought") is not True
        )
    if isinstance(value, dict):
        return str(value.get("text", "")) if "text" in value else ""
    return str(value)


#: Sentinel returned by :func:`_parse_sse_line` for a ``data:`` line whose
#: payload is not a JSON object, so the stream reader can count it (a distinct
#: value from ``None``, which means "nothing to parse here").
_UNPARSED_SSE: dict = {"__gamas_unparsed_sse__": True}


def _parse_sse_line(line: bytes | str) -> dict | None:
    """One SSE data line as an object; ``None`` for comments, ``[DONE]`` and junk.

    A line that carries a ``data:`` payload but does not parse as a JSON object
    is *counted* by the caller (:func:`_complete_streaming_on_route`) rather than
    silently discarded: a corrupt middle line means a piece of the answer was
    lost, which is exactly the case that must not look like a complete answer.
    """
    if isinstance(line, (bytes, bytearray)):
        raw = bytes(line).strip()
        if not raw or raw.startswith(b":"):
            return None
        if raw.startswith(b"data:"):
            raw = raw[5:].strip()
        if not raw or raw == b"[DONE]":
            return None
        try:
            parsed = _loads(raw)
        except (ValueError, TypeError):
            return _UNPARSED_SSE
        return parsed if isinstance(parsed, dict) else _UNPARSED_SSE
    text = str(line).strip()
    if not text or text.startswith(":"):
        return None
    if text.startswith("data:"):
        text = text[5:].strip()
    if not text or text == "[DONE]":
        return None
    try:
        parsed = _loads(text.encode("utf-8"))
    except (ValueError, TypeError):
        return _UNPARSED_SSE
    return parsed if isinstance(parsed, dict) else _UNPARSED_SSE


def _gemini_sse_url(url: str) -> str:
    """Convert a Gemini ``:generateContent`` URL into ``:streamGenerateContent?alt=sse``."""
    stream_url = url.replace(":generateContent", ":streamGenerateContent")
    if "alt=sse" in stream_url:
        return stream_url
    sep = "&" if "?" in stream_url else "?"
    return f"{stream_url}{sep}alt=sse"


async def _complete_streaming_on_route(
    route: NoteRoute,
    session: aiohttp.ClientSession,
    settings: Settings,
    *,
    url: str,
    headers: dict[str, str],
    payload: dict,
    timeout_seconds: float,
    include_stream_options: bool | None = None,
) -> str:
    """Parse an SSE response incrementally under a hard body-size ceiling."""
    ttfb_timeout = float(getattr(settings, "note_ttfb_timeout", 0.0) or 0.0)
    profile = get_provider_profile(route.slug)
    is_gemini = route.style == "gemini"
    if is_gemini:
        stream_url = _gemini_sse_url(url)
        stream_payload = payload
    else:
        stream_url = url
        stream_payload = dict(payload)
        stream_payload["stream"] = True
        if (
            not profile.supports_streaming_with_json_schema
            and isinstance(stream_payload.get("response_format"), dict)
            and stream_payload["response_format"].get("type") == "json_schema"
        ):
            stream_payload["response_format"] = {"type": "json_object"}
        use_stream_opts = (
            profile.supports_stream_options(route)
            if include_stream_options is None
            else include_stream_options
        )
        if use_stream_opts:
            stream_payload["stream_options"] = {"include_usage": True}

    requested_output_tokens = request_payload_output_tokens(stream_payload)
    started = time.perf_counter()
    ttfb_ms = 0.0
    text_parts: list[str] = []
    refusal_parts: list[str] = []
    finish_reason = ""
    native_finish_reason = ""
    usage: dict[str, Any] = {}
    saw_thought = False
    saw_reasoning = False
    saw_candidate = False
    prompt_feedback: dict[str, Any] | None = None
    model_version = ""
    served_model = ""
    raw_fallback_body: bytes | None = None
    non_sse_buffer = bytearray()
    saw_sse_prefix = False
    parsed_chunks = 0
    unparsed_lines = 0
    response_bytes = 0

    async with session.post(
        stream_url,
        headers=headers,
        json=stream_payload,
        timeout=aiohttp.ClientTimeout(
            total=timeout_seconds,
            sock_connect=LLM_CONNECT_TIMEOUT_SECONDS,
        ),
        allow_redirects=False,
    ) as response:
        if response.status != 200:
            raise await _error_from_response(route.label, response, route.api_key or None)
        resp_headers = getattr(response, "headers", None)

        def consume_line(line: bytes | str, *, count_bytes: bool = True) -> None:
            nonlocal parsed_chunks, unparsed_lines, response_bytes, finish_reason, native_finish_reason
            nonlocal usage, saw_thought, saw_reasoning, saw_candidate, prompt_feedback
            nonlocal model_version, served_model, saw_sse_prefix
            line_bytes_obj = (
                bytes(line)
                if isinstance(line, (bytes, bytearray))
                else str(line).encode("utf-8")
            )
            if count_bytes:
                response_bytes += len(line_bytes_obj)
                if response_bytes > _transport.MAX_LLM_RESPONSE_BYTES:
                    raise LLMResponseError(
                        "حجم پاسخ سرویس تولید جزوه بیش از حد مجاز بود."
                    )
            stripped_raw = line_bytes_obj.lstrip()
            if stripped_raw.startswith((b"data:", b"event:", b":")):
                saw_sse_prefix = True
            elif parsed_chunks == 0 and not saw_sse_prefix and len(non_sse_buffer) < 2 * 1024 * 1024:
                non_sse_buffer.extend(line_bytes_obj)
                non_sse_buffer.append(ord("\n"))

            chunk = _parse_sse_line(line)
            if chunk is None:
                return
            if chunk is _UNPARSED_SSE:
                # A `data:` line that is not a JSON object: a piece of the
                # answer was lost mid-stream. Count it; the assembly below
                # refuses to call such a stream complete.
                unparsed_lines += 1
                return
            parsed_chunks += 1
            error_obj = chunk.get("error")
            if _has_error_content(error_obj):
                status = _infer_in_body_error_status(error_obj)
                raise _error_from_payload(
                    route.label, status, {"error": error_obj}, resp_headers,
                    route.api_key or None,
                )
            if is_gemini:
                if isinstance(chunk.get("usageMetadata"), dict):
                    usage = chunk["usageMetadata"]
                if isinstance(chunk.get("modelVersion"), str):
                    model_version = chunk["modelVersion"]
                if isinstance(chunk.get("promptFeedback"), dict):
                    prompt_feedback = chunk["promptFeedback"]
                candidates = chunk.get("candidates")
                if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict):
                    saw_candidate = True
                    first_cand = candidates[0]
                    if first_cand.get("finishReason"):
                        finish_reason = str(first_cand["finishReason"])
                    content_obj = first_cand.get("content")
                    parts = content_obj.get("parts") if isinstance(content_obj, dict) else None
                    if isinstance(parts, list):
                        for part in parts:
                            if not isinstance(part, dict):
                                continue
                            if part.get("thought") is True:
                                saw_thought = True
                                continue
                            if "text" in part and part.get("text") is not None:
                                text_parts.append(str(part.get("text", "")))
                return

            if isinstance(chunk.get("model"), str) and chunk["model"]:
                served_model = chunk["model"]
            if isinstance(chunk.get("usage"), dict):
                usage = chunk["usage"]
            choices = chunk.get("choices")
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                choice = choices[0]
                if _has_error_content(choice.get("error")):
                    status = _infer_in_body_error_status(choice["error"])
                    raise _error_from_payload(
                        route.label, status, {"error": choice["error"]},
                        resp_headers, route.api_key or None,
                    )
                if choice.get("finish_reason"):
                    finish_reason = str(choice["finish_reason"])
                if choice.get("native_finish_reason"):
                    native_finish_reason = str(choice["native_finish_reason"])
                delta = choice.get("delta")
                if isinstance(delta, dict):
                    if delta.get("content"):
                        text_parts.append(_stream_text(delta["content"]))
                    for r_key in ("reasoning", "reasoning_content"):
                        r_val = delta.get(r_key)
                        if isinstance(r_val, str) and r_val.strip():
                            saw_reasoning = True
                    r_details = delta.get("reasoning_details")
                    if isinstance(r_details, list) and len(r_details) > 0:
                        saw_reasoning = True
                    refusal_val = delta.get("refusal")
                    if isinstance(refusal_val, str) and refusal_val:
                        refusal_parts.append(refusal_val)
                elif isinstance(choice.get("message"), dict):
                    msg_dict = choice["message"]
                    if msg_dict.get("content"):
                        text_parts.append(_stream_text(msg_dict["content"]))
                    for r_key in ("reasoning", "reasoning_content"):
                        r_val = msg_dict.get(r_key)
                        if isinstance(r_val, str) and r_val.strip():
                            saw_reasoning = True
                    r_details = msg_dict.get("reasoning_details")
                    if isinstance(r_details, list) and len(r_details) > 0:
                        saw_reasoning = True
                    refusal_val = msg_dict.get("refusal")
                    if isinstance(refusal_val, str) and refusal_val:
                        refusal_parts.append(refusal_val)

        content = getattr(response, "content", None)
        iter_chunked = getattr(content, "iter_chunked", None) if content is not None else None
        if callable(iter_chunked):
            chunk_iter = iter_chunked(16384).__aiter__()
            try:
                if ttfb_timeout > 0:
                    first_raw = await asyncio.wait_for(
                        chunk_iter.__anext__(), timeout=ttfb_timeout
                    )
                else:
                    first_raw = await chunk_iter.__anext__()
            except asyncio.TimeoutError as exc:
                raise _TTFBTimeoutError(
                    f"{route.label} در مهلت نخستین بایت پاسخ نداد.",
                    may_have_completed=True,
                ) from exc
            except StopAsyncIteration:
                first_raw = None
            ttfb_ms = (time.perf_counter() - started) * 1000.0
            line_buf = bytearray()

            def _feed_chunk(raw_bytes: bytes) -> None:
                nonlocal response_bytes
                response_bytes += len(raw_bytes)
                if response_bytes > _transport.MAX_LLM_RESPONSE_BYTES:
                    raise LLMResponseError(
                        "حجم پاسخ سرویس تولید جزوه بیش از حد مجاز بود."
                    )
                line_buf.extend(raw_bytes)
                while True:
                    nl = line_buf.find(b"\n")
                    if nl < 0:
                        break
                    one_line = bytes(line_buf[:nl])
                    del line_buf[: nl + 1]
                    consume_line(one_line, count_bytes=False)

            if first_raw is not None:
                _feed_chunk(first_raw)
                async for raw_chunk in chunk_iter:
                    _feed_chunk(raw_chunk)
                if line_buf:
                    consume_line(bytes(line_buf), count_bytes=False)
        elif content is not None and hasattr(content, "__aiter__"):
            iterator = content.__aiter__()
            try:
                if ttfb_timeout > 0:
                    first_line = await asyncio.wait_for(
                        iterator.__anext__(), timeout=ttfb_timeout
                    )
                else:
                    first_line = await iterator.__anext__()
            except asyncio.TimeoutError as exc:
                raise _TTFBTimeoutError(
                    f"{route.label} در مهلت نخستین بایت پاسخ نداد.",
                    may_have_completed=True,
                ) from exc
            except StopAsyncIteration:
                first_line = None
            ttfb_ms = (time.perf_counter() - started) * 1000.0
            if first_line is not None:
                consume_line(first_line)
                async for line in iterator:
                    consume_line(line)
        else:  # Compatibility for doubles exposing only read().
            raw_fallback_body = await _read_bounded_body(
                response, _transport.MAX_LLM_RESPONSE_BYTES
            )
            response_bytes = len(raw_fallback_body)
            ttfb_ms = (time.perf_counter() - started) * 1000.0
            for line in raw_fallback_body.splitlines():
                consume_line(line, count_bytes=False)

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    fallback_bytes = raw_fallback_body or (bytes(non_sse_buffer) if non_sse_buffer else None)
    if parsed_chunks == 0 and fallback_bytes:
        try:
            fallback_dict = _loads(fallback_bytes)
            if isinstance(fallback_dict, dict):
                _log_usage(
                    route, fallback_dict, headers=resp_headers,
                    ttfb_ms=ttfb_ms, elapsed_ms=elapsed_ms,
                    requested_output_tokens=requested_output_tokens,
                )
                _raise_if_in_body_error(route.label, fallback_dict, resp_headers, route.api_key or None)
                return _parse_response(fallback_dict, route.style)
        except (ValueError, TypeError):
            pass

    # A stream that ends without a terminal reason did not *say* it finished:
    # it merely stopped. Reporting it as STOP/stop would let a dropped
    # connection pass the truncation guard, so the missing/unparsed evidence is
    # kept explicit and the regular response guard rejects it below.
    lost_stream_evidence = bool(unparsed_lines) or (parsed_chunks > 0 and not finish_reason)
    if is_gemini:
        assembled_parts: list[dict[str, object]] = []
        if saw_thought:
            assembled_parts.append({"thought": True, "text": ""})
        if text_parts:
            assembled_parts.append({"text": "".join(text_parts)})
        assembled: dict[str, Any] = {"usageMetadata": usage}
        if saw_candidate or not prompt_feedback:
            assembled["candidates"] = [{
                "content": {"parts": assembled_parts},
                "finishReason": finish_reason or ("INCOMPLETE_STREAM" if lost_stream_evidence else "STOP"),
            }]
        if prompt_feedback:
            assembled["promptFeedback"] = prompt_feedback
        if model_version:
            assembled["modelVersion"] = model_version
        if served_model:
            assembled["model"] = served_model
    else:
        assembled_msg: dict[str, Any] = {"content": "".join(text_parts)}
        if saw_reasoning:
            assembled_msg["reasoning"] = "[present]"
        if refusal_parts:
            assembled_msg["refusal"] = "".join(refusal_parts)
        assembled_choice: dict[str, Any] = {
            "message": assembled_msg,
            "finish_reason": finish_reason or ("incomplete_stream" if lost_stream_evidence else "stop"),
        }
        if native_finish_reason:
            assembled_choice["native_finish_reason"] = native_finish_reason
        assembled = {
            "choices": [assembled_choice],
            "usage": usage,
        }
        if served_model:
            assembled["model"] = served_model
    _log_usage(
        route, assembled, headers=resp_headers,
        ttfb_ms=ttfb_ms, elapsed_ms=elapsed_ms,
        requested_output_tokens=requested_output_tokens,
    )
    _raise_if_in_body_error(route.label, assembled, resp_headers, route.api_key or None)
    if lost_stream_evidence:
        logger.warning(
            "LLM stream ended without a terminal reason provider=%s unparsed_lines=%d chunks=%d",
            route.slug,
            unparsed_lines,
            parsed_chunks,
        )
        raise LLMResponseError(
            "جریان پاسخ سرویس تولید جزوه پیش از پایان قطع شد "
            f"({unparsed_lines} خط ناخوانا از {parsed_chunks} بسته)."
        )
    return _parse_response(assembled, route.style)
