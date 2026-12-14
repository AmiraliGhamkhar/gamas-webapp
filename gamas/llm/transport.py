"""HTTP transport helpers: bounded body reads, streamed line reads and timeouts.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any, cast

import aiohttp

from ._json import (
    _loads,
)
from .errors import (
    LLMResponseError,
    _TTFBTimeoutError,
)

MAX_LLM_RESPONSE_BYTES = 16 * 1024 * 1024


async def _read_bounded_body(response: Any, max_bytes: int) -> bytes:
    """Read at most ``max_bytes + 1`` bytes, using the response stream if present."""
    headers = getattr(response, "headers", None) or {}
    try:
        declared = int(headers.get("Content-Length", ""))
    except (TypeError, ValueError):
        declared = None
    if declared is not None and declared > max_bytes:
        raise LLMResponseError("حجم پاسخ سرویس تولید جزوه بیش از حد مجاز بود.")

    content = getattr(response, "content", None)
    reader = getattr(content, "read", None)
    if not callable(reader):
        # Compatibility for tiny test doubles; a real aiohttp response always
        # exposes ``content.read`` and follows the bounded streaming branch.
        body = await response.read()
        if len(body) > max_bytes:
            raise LLMResponseError("حجم پاسخ سرویس تولید جزوه بیش از حد مجاز بود.")
        return cast(bytes, body)

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await reader(min(64 * 1024, max_bytes + 1 - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if total > max_bytes:
            raise LLMResponseError("حجم پاسخ سرویس تولید جزوه بیش از حد مجاز بود.")
    return b"".join(chunks)


async def _read_json_body(response: Any) -> Any:
    """Parse a bounded response body via :data:`_loads`.

    One narrow compatibility fallback: if the bytes parse to an empty object,
    ``response.json()`` is consulted for test doubles whose ``read()`` is a
    stub. Real aiohttp parses the same cached bytes.
    """
    raw = await _read_bounded_body(response, MAX_LLM_RESPONSE_BYTES)
    result = _loads(raw)
    if isinstance(result, dict) and not result:
        json_method = getattr(response, "json", None)
        if json_method is not None:
            try:
                alternative = await json_method(content_type=None)
            except (ValueError, TypeError):
                alternative = None
            if alternative:
                return alternative
    return result

#: A hung note-provider request must not inherit an unbounded read timeout.
#: This is the hard fallback for a request whose settings carry no deadline;
#: the operator's ``NOTE_REQUEST_TIMEOUT_SECONDS`` is the one in use
#: (``Settings.note_request_timeout``), because the right deadline depends on
#: how long the configured output budget takes to produce on the gateway.
LLM_REQUEST_TIMEOUT_SECONDS = 300.0

#: Connection establishment has a much shorter budget than a valid long-form
#: completion. A dead route must not consume the whole note request deadline
#: before the provider chain can try its next eligible leg.
LLM_CONNECT_TIMEOUT_SECONDS = 10.0


_OVERSIZED_RESPONSE = "حجم پاسخ سرویس تولید جزوه بیش از حد مجاز بود."


def open_post(
    session: Any,
    url: str,
    *,
    headers: dict[str, str],
    payload: dict,
    timeout_seconds: float,
) -> Any:
    """The one provider POST shape: JSON body, bounded connect/total, no redirects."""
    return session.post(
        url,
        headers=headers,
        json=payload,
        timeout=aiohttp.ClientTimeout(
            total=timeout_seconds,
            sock_connect=LLM_CONNECT_TIMEOUT_SECONDS,
        ),
        allow_redirects=False,
    )


class ResponseLineReader:
    """Read a streamed provider body line by line under the response-size ceiling.

    Supports the three response shapes the client meets: aiohttp's
    ``content.iter_chunked`` (production), an async line iterator, and test
    doubles exposing only ``read()``. The first chunk/line is awaited under the
    time-to-first-byte guard; ``ttfb_ms`` and ``raw_fallback_body`` are
    recorded for the caller.
    """

    def __init__(self, response: Any, *, label: str, ttfb_timeout: float, started: float) -> None:
        self._response = response
        self._label = label
        self._ttfb_timeout = ttfb_timeout
        self._started = started
        self.ttfb_ms = 0.0
        self.raw_fallback_body: bytes | None = None
        self.response_bytes = 0

    def _count(self, size: int) -> None:
        self.response_bytes += size
        if self.response_bytes > MAX_LLM_RESPONSE_BYTES:
            raise LLMResponseError(_OVERSIZED_RESPONSE)

    async def _first(self, iterator: Any) -> Any:
        try:
            if self._ttfb_timeout > 0:
                first = await asyncio.wait_for(iterator.__anext__(), timeout=self._ttfb_timeout)
            else:
                first = await iterator.__anext__()
        except asyncio.TimeoutError as exc:
            raise _TTFBTimeoutError(
                f"{self._label} در مهلت نخستین بایت پاسخ نداد.",
                may_have_completed=True,
            ) from exc
        except StopAsyncIteration:
            first = None
        self.ttfb_ms = (time.perf_counter() - self._started) * 1000.0
        return first

    async def lines(self) -> AsyncIterator[bytes | str]:
        content = getattr(self._response, "content", None)
        iter_chunked = getattr(content, "iter_chunked", None) if content is not None else None
        if callable(iter_chunked):
            source = self._chunked_lines(iter_chunked(16384).__aiter__())
        elif content is not None and hasattr(content, "__aiter__"):
            source = self._iterated_lines(content.__aiter__())
        else:  # Compatibility for doubles exposing only read().
            source = self._read_lines()
        async for line in source:
            yield line

    async def _chunked_lines(self, chunk_iter: Any) -> AsyncIterator[bytes | str]:
        first_raw = await self._first(chunk_iter)
        if first_raw is None:
            return
        line_buf = bytearray()
        raw_chunk = first_raw
        while True:
            self._count(len(raw_chunk))
            line_buf.extend(raw_chunk)
            while (nl := line_buf.find(b"\n")) >= 0:
                one_line = bytes(line_buf[:nl])
                del line_buf[: nl + 1]
                yield one_line
            try:
                raw_chunk = await chunk_iter.__anext__()
            except StopAsyncIteration:
                break
        if line_buf:
            yield bytes(line_buf)

    async def _iterated_lines(self, iterator: Any) -> AsyncIterator[bytes | str]:
        line = await self._first(iterator)
        if line is None:
            return
        while True:
            line_bytes = bytes(line) if isinstance(line, (bytes, bytearray)) else str(line).encode("utf-8")
            self._count(len(line_bytes))
            yield line
            try:
                line = await iterator.__anext__()
            except StopAsyncIteration:
                break

    async def _read_lines(self) -> AsyncIterator[bytes | str]:
        body = await _read_bounded_body(self._response, MAX_LLM_RESPONSE_BYTES)
        self.raw_fallback_body = body
        self.response_bytes = len(body)
        self.ttfb_ms = (time.perf_counter() - self._started) * 1000.0
        for line in body.splitlines():
            yield line
