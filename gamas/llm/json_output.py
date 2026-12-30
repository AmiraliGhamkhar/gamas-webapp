"""Extraction and strict parsing of the JSON object in a model answer.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ._json import (
    _orjson,
)
from .errors import (
    LLMResponseError,
)

_THINK_TAG_RE = re.compile(
    r"<think(?:ing)?>.*?</think(?:ing)?>",
    re.IGNORECASE | re.DOTALL,
)
_ORPHAN_THINK_END_RE = re.compile(
    r"^.*?</think(?:ing)?>\s*",
    re.IGNORECASE | re.DOTALL,
)
_JSON_FENCE_RE = re.compile(
    r"```(?:json|JSON)?\s*(.*?)```",
    re.DOTALL,
)


def _balanced_object_end(text: str, start: int) -> int | None:
    """Return the index past the matching ``}`` for ``text[start] == '{'``."""
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index + 1
    return None


#: Top-level keys every model task actually asks for (notes/plan/quiz/cards/
#: office/review/verify). A model answer can legitimately contain more than one
#: balanced JSON object — a reasoning draft, a set-notation fragment, or the
#: documented contract example echoed before the real payload. Preferring the
#: first balanced object would then hand a *placeholder* to the caller, so the
#: payload-shaped object is chosen explicitly and ambiguity is an error.
#: ``items`` is deliberately excluded: it is too generic to be a tie-breaker
#: and appears inside unrelated prose objects.
_PAYLOAD_KEYS = frozenset(
    {
        "sections", "title", "summary", "glossary", "topics", "questions",
        "cards", "verdicts", "headers", "rows", "lines", "issues", "plan",
        "paragraphs", "key_points", "answer", "explanation",
    }
)


def _is_payload_object(parsed: object) -> bool:
    """True when a parsed object carries at least one task-level payload key."""
    return isinstance(parsed, dict) and bool(_PAYLOAD_KEYS.intersection(parsed))


def _first_duplicate_key(text: str) -> str:
    """The first key a JSON document repeats, or ``""`` when keys are unique.

    ``json.loads`` (and ``orjson``) silently keep the last value of a repeated
    key. For a note payload that means a whole duplicated ``sections`` array can
    disappear without a trace, so the answer is checked for it explicitly.
    """
    try:
        pairs = json.loads(
            text,
            object_pairs_hook=lambda items: items,
            parse_constant=lambda value: value,
        )
    except (ValueError, TypeError, RecursionError):
        return ""
    stack = [pairs]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            if node and isinstance(node[0], tuple) and len(node[0]) == 2:
                seen: set[str] = set()
                for key, value in node:
                    if key in seen:
                        return str(key)
                    seen.add(key)
                    stack.append(value)
            else:
                stack.extend(node)
    return ""


def _strip_think_blocks(text: str) -> str:
    cleaned = _THINK_TAG_RE.sub("", text or "").strip()
    if "</think" in cleaned.lower():
        cleaned = _ORPHAN_THINK_END_RE.sub("", cleaned).strip()
    return cleaned


def _candidate_regions(cleaned: str) -> list[str]:
    """Fenced JSON blocks first, then an unfenced whole answer, then the raw text."""
    regions: list[str] = [
        m.group(1).strip() for m in _JSON_FENCE_RE.finditer(cleaned) if m.group(1).strip()
    ]
    if cleaned.startswith("```"):
        unfenced = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", cleaned)
        unfenced = re.sub(r"\s*```$", "", unfenced).strip()
        regions.append(unfenced)
    regions.append(cleaned)
    return regions


def _scan_region_for_payloads(region: str, payload_candidates: list[str]) -> bool:
    """Collect top-level payload-shaped objects of *region*; True if it has a ``{``."""
    saw_opening_brace = False
    search_from = 0
    while (brace_idx := region.find("{", search_from)) >= 0:
        saw_opening_brace = True
        end_idx = _balanced_object_end(region, brace_idx)
        if end_idx is None:
            search_from = brace_idx + 1
            continue
        candidate = region[brace_idx:end_idx]
        try:
            parsed = json.loads(candidate)
        except ValueError:
            search_from = brace_idx + 1
            continue
        # Only *top-level* objects compete: a nested section object carries
        # payload keys too, but it is part of the document, not a second
        # answer. Past a balanced object, scanning resumes after it.
        if _is_payload_object(parsed) and candidate not in payload_candidates:
            payload_candidates.append(candidate)
        search_from = end_idx
    return saw_opening_brace


def _first_balanced_object(regions: list[str]) -> str | None:
    """The first balanced ``{...}`` in *regions* that parses as a JSON object."""
    for region in regions:
        brace_idx = region.find("{")
        while brace_idx >= 0:
            end_idx = _balanced_object_end(region, brace_idx)
            if end_idx is not None:
                candidate = region[brace_idx:end_idx]
                try:
                    if isinstance(json.loads(candidate), dict):
                        return candidate
                except ValueError:
                    pass
            brace_idx = region.find("{", brace_idx + 1)
    return None


def extract_json_object(text: str) -> str:
    """Extract the outermost payload-shaped JSON object from a model answer.

    Strips inline ``<think>...</think>`` reasoning blocks, prioritizes fenced
    JSON blocks, and skips non-JSON ``{...}`` prose fragments (e.g. set notation
    before the real payload). Among several balanced objects, the one carrying
    a task-level key (see :data:`_PAYLOAD_KEYS`) wins; two *different* such
    objects make the answer ambiguous and are rejected instead of silently
    picking one — a placeholder contract example next to the real answer must
    never be delivered as the answer.
    """
    regions = _candidate_regions(_strip_think_blocks(text))

    payload_candidates: list[str] = []
    saw_opening_brace = False
    for region in regions:
        if _scan_region_for_payloads(region, payload_candidates):
            saw_opening_brace = True

    distinct_payloads = list(dict.fromkeys(payload_candidates))
    if len(distinct_payloads) > 1:
        # Two complete answers in one response: choosing one would silently drop
        # the other, so the caller must retry/fail over instead.
        raise LLMResponseError("پاسخ مدل چند شیء JSON متفاوت داشت و قابل انتخاب نبود.")

    if distinct_payloads:
        return distinct_payloads[0]

    # No payload-shaped object: keep the historical behaviour of returning the
    # first balanced object (a shape the domain validator then rejects).
    first = _first_balanced_object(regions)
    if first is not None:
        return first

    if saw_opening_brace:
        raise LLMResponseError("شیء JSON در پاسخ مدل کامل نبود.")
    raise LLMResponseError("پاسخ مدل شامل هیچ شیء JSON نبود.")


def _parse_json_object(text: str, *, strict: bool = False) -> dict:
    """Parse JSON and enforce the object shape used by note prompts.

    Duplicate object keys are rejected in both modes: ``json`` (and ``orjson``)
    keep the last value, so a repeated ``sections`` array would drop a whole
    half of the answer without any error.
    """
    if not strict and _orjson is not None and isinstance(text, str):
        stripped = text.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                fast_payload = _orjson.loads(stripped)
            except ValueError:
                pass
            else:
                if isinstance(fast_payload, dict) and not _first_duplicate_key(stripped):
                    return fast_payload

    def reject_constant(value: str) -> None:
        raise ValueError(f"non-standard JSON constant: {value}")

    def unique_keys(pairs: list[tuple[str, Any]]) -> dict:
        payload: dict = {}
        for key, value in pairs:
            if key in payload:
                raise ValueError("duplicate JSON object key")
            payload[key] = value
        return payload

    try:
        payload = json.loads(
            text if strict else extract_json_object(text),
            parse_constant=reject_constant,
            object_pairs_hook=unique_keys,
        )
    except (LLMResponseError, ValueError, TypeError, RecursionError) as exc:
        raise LLMResponseError("پاسخ مدل شامل JSON معتبر نبود.") from exc
    if not isinstance(payload, dict):
        raise LLMResponseError("پاسخ مدل باید یک شیء JSON باشد.")
    return payload
