"""HTTP transport helpers: bounded body reads, streamed line reads and timeouts.
"""

from __future__ import annotations

from typing import Any

from ._json import (
    _loads,
)
from .errors import (
    LLMResponseError,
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
        return body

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
