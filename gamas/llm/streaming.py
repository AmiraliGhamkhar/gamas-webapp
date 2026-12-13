"""Streaming (SSE) completion for one route.
"""

from __future__ import annotations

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
)
from .telemetry import (
    _log_usage,
)
from .transport import ResponseLineReader, open_post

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


def _sse_data(line: bytes | str) -> bytes | str | None:
    """The payload of one SSE line; ``None`` for blanks, comments and ``[DONE]``."""
    if isinstance(line, (bytes, bytearray)):
        raw = bytes(line).strip()
        if not raw or raw.startswith(b":"):
            return None
        if raw.startswith(b"data:"):
            raw = raw[5:].strip()
        return None if not raw or raw == b"[DONE]" else raw
    text = str(line).strip()
    if not text or text.startswith(":"):
        return None
    if text.startswith("data:"):
        text = text[5:].strip()
    return None if not text or text == "[DONE]" else text


def _parse_sse_line(line: bytes | str) -> dict | None:
    """One SSE data line as an object; ``None`` for comments, ``[DONE]`` and junk.

    A line that carries a ``data:`` payload but does not parse as a JSON object
    is *counted* by the caller (:func:`_complete_streaming_on_route`) rather than
    silently discarded: a corrupt middle line means a piece of the answer was
    lost, which is exactly the case that must not look like a complete answer.
    """
    data = _sse_data(line)
    if data is None:
        return None
    try:
        parsed = _loads(data if isinstance(data, bytes) else data.encode("utf-8"))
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


#: A ``non-SSE`` body is buffered (bounded) so a gateway that ignored
#: ``stream: true`` and answered with one JSON document can still be parsed.
_NON_SSE_BUFFER_LIMIT = 2 * 1024 * 1024


def _raise_chunk_error(route: NoteRoute, error_obj: object, headers: Any) -> None:
    if _has_error_content(error_obj):
        status = _infer_in_body_error_status(error_obj)
        raise _error_from_payload(
            route.label, status, {"error": error_obj}, headers, route.api_key or None,
        )


class _StreamAccumulator:
    """Shared SSE bookkeeping; subclasses read their dialect's chunk shape."""

    def __init__(self, route: NoteRoute, headers: Any) -> None:
        self.route = route
        self.headers = headers
        self.text_parts: list[str] = []
        self.finish_reason = ""
        self.usage: dict[str, Any] = {}
        self.served_model = ""
        self.parsed_chunks = 0
        self.unparsed_lines = 0
        self.non_sse_buffer = bytearray()
        self.saw_sse_prefix = False

    def consume_line(self, line: bytes | str) -> None:
        line_bytes = (
            bytes(line) if isinstance(line, (bytes, bytearray)) else str(line).encode("utf-8")
        )
        if line_bytes.lstrip().startswith((b"data:", b"event:", b":")):
            self.saw_sse_prefix = True
        elif (
            self.parsed_chunks == 0
            and not self.saw_sse_prefix
            and len(self.non_sse_buffer) < _NON_SSE_BUFFER_LIMIT
        ):
            self.non_sse_buffer.extend(line_bytes)
            self.non_sse_buffer.append(ord("\n"))
        chunk = _parse_sse_line(line)
        if chunk is None:
            return
        if chunk is _UNPARSED_SSE:
            # A `data:` line that is not a JSON object: a piece of the answer
            # was lost mid-stream. Count it; the assembly refuses to call such a
            # stream complete.
            self.unparsed_lines += 1
            return
        self.parsed_chunks += 1
        _raise_chunk_error(self.route, chunk.get("error"), self.headers)
        self.consume_chunk(chunk)

    def consume_chunk(self, chunk: dict) -> None:
        raise NotImplementedError

    def lost_stream_evidence(self) -> bool:
        # A stream that ends without a terminal reason did not *say* it
        # finished: it merely stopped. Reporting it as STOP/stop would let a
        # dropped connection pass the truncation guard.
        return bool(self.unparsed_lines) or (self.parsed_chunks > 0 and not self.finish_reason)

    def assemble(self) -> dict[str, Any]:
        raise NotImplementedError


class _GeminiStreamAccumulator(_StreamAccumulator):
    def __init__(self, route: NoteRoute, headers: Any) -> None:
        super().__init__(route, headers)
        self.saw_thought = False
        self.saw_candidate = False
        self.prompt_feedback: dict[str, Any] | None = None
        self.model_version = ""

    def consume_chunk(self, chunk: dict) -> None:
        if isinstance(chunk.get("usageMetadata"), dict):
            self.usage = chunk["usageMetadata"]
        if isinstance(chunk.get("modelVersion"), str):
            self.model_version = chunk["modelVersion"]
        if isinstance(chunk.get("promptFeedback"), dict):
            self.prompt_feedback = chunk["promptFeedback"]
        candidates = chunk.get("candidates")
        if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict):
            self._consume_candidate(candidates[0])

    def _consume_candidate(self, candidate: dict) -> None:
        self.saw_candidate = True
        if candidate.get("finishReason"):
            self.finish_reason = str(candidate["finishReason"])
        content_obj = candidate.get("content")
        parts = content_obj.get("parts") if isinstance(content_obj, dict) else None
        if not isinstance(parts, list):
            return
        for part in parts:
            if not isinstance(part, dict):
                continue
            if part.get("thought") is True:
                self.saw_thought = True
                continue
            if "text" in part and part.get("text") is not None:
                self.text_parts.append(str(part.get("text", "")))

    def assemble(self) -> dict[str, Any]:
        assembled_parts: list[dict[str, object]] = []
        if self.saw_thought:
            assembled_parts.append({"thought": True, "text": ""})
        if self.text_parts:
            assembled_parts.append({"text": "".join(self.text_parts)})
        assembled: dict[str, Any] = {"usageMetadata": self.usage}
        if self.saw_candidate or not self.prompt_feedback:
            assembled["candidates"] = [{
                "content": {"parts": assembled_parts},
                "finishReason": self.finish_reason
                or ("INCOMPLETE_STREAM" if self.lost_stream_evidence() else "STOP"),
            }]
        if self.prompt_feedback:
            assembled["promptFeedback"] = self.prompt_feedback
        if self.model_version:
            assembled["modelVersion"] = self.model_version
        if self.served_model:
            assembled["model"] = self.served_model
        return assembled


class _OpenAIStreamAccumulator(_StreamAccumulator):
    def __init__(self, route: NoteRoute, headers: Any) -> None:
        super().__init__(route, headers)
        self.native_finish_reason = ""
        self.saw_reasoning = False
        self.refusal_parts: list[str] = []

    def consume_chunk(self, chunk: dict) -> None:
        if isinstance(chunk.get("model"), str) and chunk["model"]:
            self.served_model = chunk["model"]
        if isinstance(chunk.get("usage"), dict):
            self.usage = chunk["usage"]
        choices = chunk.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            self._consume_choice(choices[0])

    def _consume_choice(self, choice: dict) -> None:
        _raise_chunk_error(self.route, choice.get("error"), self.headers)
        if choice.get("finish_reason"):
            self.finish_reason = str(choice["finish_reason"])
        if choice.get("native_finish_reason"):
            self.native_finish_reason = str(choice["native_finish_reason"])
        delta = choice.get("delta")
        if isinstance(delta, dict):
            self._consume_message(delta)
        elif isinstance(choice.get("message"), dict):
            self._consume_message(choice["message"])

    def _consume_message(self, message: dict) -> None:
        if message.get("content"):
            self.text_parts.append(_stream_text(message["content"]))
        for r_key in ("reasoning", "reasoning_content"):
            r_val = message.get(r_key)
            if isinstance(r_val, str) and r_val.strip():
                self.saw_reasoning = True
        r_details = message.get("reasoning_details")
        if isinstance(r_details, list) and len(r_details) > 0:
            self.saw_reasoning = True
        refusal_val = message.get("refusal")
        if isinstance(refusal_val, str) and refusal_val:
            self.refusal_parts.append(refusal_val)

    def assemble(self) -> dict[str, Any]:
        assembled_msg: dict[str, Any] = {"content": "".join(self.text_parts)}
        if self.saw_reasoning:
            assembled_msg["reasoning"] = "[present]"
        if self.refusal_parts:
            assembled_msg["refusal"] = "".join(self.refusal_parts)
        assembled_choice: dict[str, Any] = {
            "message": assembled_msg,
            "finish_reason": self.finish_reason
            or ("incomplete_stream" if self.lost_stream_evidence() else "stop"),
        }
        if self.native_finish_reason:
            assembled_choice["native_finish_reason"] = self.native_finish_reason
        assembled: dict[str, Any] = {"choices": [assembled_choice], "usage": self.usage}
        if self.served_model:
            assembled["model"] = self.served_model
        return assembled


def _stream_request(
    route: NoteRoute, url: str, payload: dict, include_stream_options: bool | None
) -> tuple[str, dict]:
    """The streaming variant ``(url, payload)`` of an already built request."""
    profile = get_provider_profile(route.slug)
    if route.style == "gemini":
        return _gemini_sse_url(url), payload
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
    return url, stream_payload


def _parse_non_sse_fallback(
    route: NoteRoute,
    acc: _StreamAccumulator,
    reader: ResponseLineReader,
    *,
    elapsed_ms: float,
    requested_output_tokens: int | None,
) -> str | None:
    """Parse a gateway reply that ignored ``stream`` and sent one JSON document."""
    fallback_bytes = reader.raw_fallback_body or (
        bytes(acc.non_sse_buffer) if acc.non_sse_buffer else None
    )
    if acc.parsed_chunks != 0 or not fallback_bytes:
        return None
    try:
        fallback_dict = _loads(fallback_bytes)
        if isinstance(fallback_dict, dict):
            _log_usage(
                route, fallback_dict, headers=acc.headers,
                ttfb_ms=reader.ttfb_ms, elapsed_ms=elapsed_ms,
                requested_output_tokens=requested_output_tokens,
            )
            _raise_if_in_body_error(route.label, fallback_dict, acc.headers, route.api_key or None)
            return _parse_response(fallback_dict, route.style)
    except (ValueError, TypeError):
        pass
    return None


def _finish_stream(
    route: NoteRoute,
    acc: _StreamAccumulator,
    reader: ResponseLineReader,
    *,
    elapsed_ms: float,
    requested_output_tokens: int | None,
) -> str:
    """Assemble the streamed answer into a body and run the regular guards on it."""
    lost_stream_evidence = acc.lost_stream_evidence()
    assembled = acc.assemble()
    _log_usage(
        route, assembled, headers=acc.headers,
        ttfb_ms=reader.ttfb_ms, elapsed_ms=elapsed_ms,
        requested_output_tokens=requested_output_tokens,
    )
    _raise_if_in_body_error(route.label, assembled, acc.headers, route.api_key or None)
    if lost_stream_evidence:
        logger.warning(
            "LLM stream ended without a terminal reason provider=%s unparsed_lines=%d chunks=%d",
            route.slug,
            acc.unparsed_lines,
            acc.parsed_chunks,
        )
        raise LLMResponseError(
            "جریان پاسخ سرویس تولید جزوه پیش از پایان قطع شد "
            f"({acc.unparsed_lines} خط ناخوانا از {acc.parsed_chunks} بسته)."
        )
    return _parse_response(assembled, route.style)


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
    stream_url, stream_payload = _stream_request(route, url, payload, include_stream_options)
    requested_output_tokens = request_payload_output_tokens(stream_payload)
    started = time.perf_counter()
    async with open_post(
        session, stream_url, headers=headers, payload=stream_payload,
        timeout_seconds=timeout_seconds,
    ) as response:
        if response.status != 200:
            raise await _error_from_response(route.label, response, route.api_key or None)
        resp_headers = getattr(response, "headers", None)
        accumulator_class = (
            _GeminiStreamAccumulator if route.style == "gemini" else _OpenAIStreamAccumulator
        )
        acc = accumulator_class(route, resp_headers)
        reader = ResponseLineReader(
            response, label=route.label, ttfb_timeout=ttfb_timeout, started=started,
        )
        async for line in reader.lines():
            acc.consume_line(line)

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    fallback_text = _parse_non_sse_fallback(
        route, acc, reader, elapsed_ms=elapsed_ms,
        requested_output_tokens=requested_output_tokens,
    )
    if fallback_text is not None:
        return fallback_text
    return _finish_stream(
        route, acc, reader, elapsed_ms=elapsed_ms,
        requested_output_tokens=requested_output_tokens,
    )
