"""Note pipeline limits, repair codes, heading topic keys, response schema and the deterministic lecture context.

Part of :mod:`gamas.notes`; import public names from there.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from ..document_model import ContentPlan, SourceRange
from .._prompt_block import (
    CONTEXT_DIGEST_MAX_CHARS,
    CONTEXT_HEAD_CHARS,
    NEIGHBOUR_CONTEXT_CHARS,
    PRESENTATION_CHUNK_TOPIC_MAX_CHARS,
)
from ..config import Settings
from ..textnorm import to_persian_digits
from ..booklet.models import StructuredNotes, StructuringError, _compare_key


#: A merge below this size is not worth an editorial compile call.
COMPILE_MIN_NOTES_CHARS = 400
#: Worst-case size of the editorial message scaffolding (headings, separators,
#: the digest wrapper and the JSON envelope) that is neither the system prompt
#: nor the booklet body. The compile budget reserves it explicitly instead of
#: assuming the topic digest is the only other material in the window.
EDIT_MESSAGE_RESERVE_CHARS = 4096
#: Absolute ceiling on the compile request, however large the configured
#: window is: a larger merged booklet is delivered as the deterministic merge
#: rather than re-sent as one enormous request. The operative budget below
#: that ceiling is derived from the context window per request (see
#: :func:`effective_compile_max_chars`); ``NOTE_COMPILE_MAX_CHARS`` can further
#: lower that budget when an operator sets it explicitly.
COMPILE_HARD_MAX_CHARS = 160000
#: The deterministic digest/neighbour bounds. They live in the prompt module
#: because the chunk-context reserve is derived from them; ``notes`` re-exports
#: them so existing callers keep one import site.
#: (see ``gamas._prompt_block``: CONTEXT_HEAD_CHARS,
#: PRESENTATION_CHUNK_TOPIC_MAX_CHARS, CONTEXT_DIGEST_MAX_CHARS,
#: NEIGHBOUR_CONTEXT_CHARS)

#: How many times one oversized request may be halved before the step gives up
#: (1 → 2 → 4 → 8 → 16 requests, each cut at a paragraph/sentence boundary).
MAX_CONTEXT_SPLITS = 4
#: Maximum number of section tasks scheduled at once, not a source-size cap.
#: Provider concurrency is separately bounded by the note semaphore.
MAX_NOTE_CHUNKS = 200

#: Hard ceiling on practical tips in one booklet; a long lecture may contain
#: more advice than a study document should surface at once.
#: How many missing signals one repair request may carry. The windows are
#: bounded, so the repair request stays far below the compile budget.
MAX_REPAIR_SIGNALS = 40
#: Source characters of context handed to the repair pass per missing signal.
REPAIR_WINDOW_CHARS = 160
# Normalized, command-driven repair codes. They deliberately describe an
# operation rather than a generic "repair the booklet" request, which makes a
# bounded edit auditable and lets the repair prompt carry only the affected
# sections and source windows.
REPAIR_UNSUPPORTED_CLAIM = "REPAIR_UNSUPPORTED_CLAIM"
REPAIR_MISSING_NUMBER = "REPAIR_MISSING_NUMBER"
REPAIR_MISSING_TERM = "REPAIR_MISSING_TERM"
REPAIR_MISSING_CONTENT = "REPAIR_MISSING_CONTENT"
REPAIR_WRONG_NUMBER = "REPAIR_WRONG_NUMBER"
REPAIR_WRONG_TERM = "REPAIR_WRONG_TERM"
REPAIR_TABLE = "REPAIR_TABLE"
REPAIR_LOCATOR = "REPAIR_LOCATOR"
REPAIR_COVERAGE = "REPAIR_COVERAGE"

REPAIR_CRITICAL_CODES = frozenset(
    {REPAIR_UNSUPPORTED_CLAIM, REPAIR_WRONG_NUMBER, REPAIR_WRONG_TERM}
)
REPAIR_COVERAGE_CODES = frozenset(
    {REPAIR_MISSING_NUMBER, REPAIR_MISSING_TERM, REPAIR_MISSING_CONTENT, REPAIR_COVERAGE}
)










# ===========================================================================
# Note model
# ===========================================================================






#: The kinds a practical tip may carry. The label is the lecturer's stance,
#: which the evidence layer can check against the basis sentence.




















# ===========================================================================
# Backend-artifact scrubbing (ported verbatim: the patterns are the contract)
# ===========================================================================




#: A line this short, with no sentence terminator, is a raw backend report
#: (``HTTP 429 rate limit``) rather than a sentence someone wrote about the
#: subject. Only such lines are treated as diagnostic plumbing.








#: Legacy marker kept for compatibility with consumers of older artifacts.
#: New parsed fields are no longer shortened to per-field character limits.
TRUNCATION_MARKER = " …"


#: Keys a model uses when it wraps a single text value in an object although the
#: contract asks for a plain string (``{"text": …}``, ``{"content": …}``).










# ===========================================================================
# Heading topic identity (the merge's definition of "the same topic")
# ===========================================================================

MIN_SHARED_TOPIC_WORDS = 2

#: Combining marks that trail a continuation word: the Persian ezafe
#: («ادامهٔ …» = «ادامه» + U+0654), harakat and ZWNJ.
_CONTINUATION_MARKS = "\u064b-\u065f\u200c"

_CONTINUATION_PREFIX = re.compile(
    r"^(?:\(?\s*(?:ادامه|دنباله|تکمله|بخش\s+(?:بعد|دوم|۲|2)|part\s*(?:2|ii)|cont(?:inued)?)"
    r"\s*\)?[\s.:،\-—»" + _CONTINUATION_MARKS + r"]*)+",
    re.IGNORECASE,
)
_CONTINUATION_SUFFIX = re.compile(
    r"[\s(«\[:،\-—" + _CONTINUATION_MARKS + r"]*(?:ادامه|دنباله|تکمله|بخش\s+بعد|continued|cont\.?|part\s+(?:2|ii))[\s)»\]:،\-—.]*$",
    re.IGNORECASE,
)
_HEADING_STOPWORDS = frozenset(
    {
        "و", "در", "به", "از", "با", "بر", "برای", "که", "این", "آن", "های",
        "ها", "یک", "یا", "تا", "را", "هم", "می", "شود", "است", "اسلاید",
        "the", "of", "and", "a", "an", "to", "in", "on", "for", "with", "part",
        "section", "slide",
    }
)




def heading_topic_key(heading: str) -> str:
    """Topic identity of a heading, with continuation markers removed.

    «مقدمه», «ادامهٔ مقدمه», «مقدمه (ادامه)» are the same topic written three
    ways; the merge needs exactly one definition of that identity.
    """
    key = _compare_key(heading)
    if not key:
        return ""
    previous = None
    while previous != key:
        previous = key
        key = _CONTINUATION_PREFIX.sub("", key)
        key = _CONTINUATION_SUFFIX.sub("", key)
        key = key.strip(" .:،-—»«()[]")
    return key


def heading_topic_words(heading: str) -> frozenset[str]:
    key = heading_topic_key(heading) or _compare_key(heading)
    words = re.findall(r"[^\W_]+", key, re.UNICODE)
    return frozenset(
        word
        for word in words
        if word not in _HEADING_STOPWORDS and (len(word) > 1 or word.isdigit())
    )


def _heading_numbers(heading: str) -> tuple[str, ...]:
    key = heading_topic_key(heading) or _compare_key(heading)
    return tuple(re.findall(r"\d+", key))


def headings_share_a_topic(first: str, second: str, *, minimum: int = MIN_SHARED_TOPIC_WORDS) -> bool:
    """Do two headings clearly describe one topic? (conservative)"""
    key_a = heading_topic_key(first)
    key_b = heading_topic_key(second)
    if key_a and key_a == key_b:
        return True
    words_a = heading_topic_words(first)
    words_b = heading_topic_words(second)
    if not words_a or not words_b:
        return False
    if words_a == words_b:
        return True
    shared = words_a & words_b
    if len(shared) < minimum:
        return False
    return words_a <= words_b or words_b <= words_a


def headings_overlap(first: str, second: str, *, threshold: float = 0.5) -> bool:
    """A looser topic test, used *only* across a chunk boundary."""
    nums_a = _heading_numbers(first)
    nums_b = _heading_numbers(second)
    if nums_a and nums_b and nums_a != nums_b:
        return False
    words_a = heading_topic_words(first)
    words_b = heading_topic_words(second)
    if not words_a or not words_b:
        return False
    shared = words_a & words_b
    if len(shared) < MIN_SHARED_TOPIC_WORDS:
        return False
    return len(shared) / len(words_a | words_b) >= threshold


# ===========================================================================
# Prompt-facing helpers and the response schema
# ===========================================================================

#: CR-3: FULL is the single source of truth, and the note-generation ``mode``
#: parameter is kept on the public builders for backward compatibility.
#:
#: The prompt text itself lives in :mod:`gamas._prompt_block`: one static
#: agent prompt, one static editorial prompt, and the two user-message
#: builders. It is deliberately not assembled here any more — the assembled
#: form differed per chunk (context block, source locators) and per source
#: kind, which made every request of a job an uncached prompt on a provider
#: that caches by prefix. See that module for the contract itself.

def notes_response_schema() -> dict:
    """Strict JSON Schema for the canonical educational booklet contract.

    The provider-facing shape deliberately has no transcript identity, turn or
    timing fields.  Optional instructional structures remain optional because
    a source cannot justify every kind of table, formula, example or warning.
    """
    text_array = {"type": "array", "items": {"type": "string"}}
    definition = {
        "type": "object",
        "properties": {
            "term": {"type": "string"},
            "term_en": {"type": "string"},
            "definition": {"type": "string"},
        },
        "additionalProperties": False,
    }
    table = {
        "type": "object",
        "properties": {
            "caption": {"type": "string"},
            "headers": text_array,
            "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
        },
        "additionalProperties": False,
    }
    section = {
        "type": "object",
        "properties": {
            "heading": {"type": "string"},
            "source_locators": {"type": "array", "items": {"type": "string"}},
            "paragraphs": text_array,
            "bullets": text_array,
            "definitions": {"type": "array", "items": definition},
            "examples": text_array,
            "steps": text_array,
            "formulas": text_array,
            "key_points": text_array,
            "tables": {"type": "array", "items": table},
            "callouts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"kind": {"type": "string"}, "text": {"type": "string"}},
                    "additionalProperties": False,
                },
            },
        },
        "required": ["heading"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "subtitle": {"type": "string"},
            "summary": {"type": "string"},
            "learning_objectives": text_array,
            "sections": {"type": "array", "items": section},
            "practical_tips": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "basis": {"type": "string"},
                        "kind": {"type": "string"},
                    },
                    "additionalProperties": False,
                },
            },
            "key_points": text_array,
            "practice_questions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "question": {"type": "string"},
                        "answer": {"type": "string"},
                        "kind": {"type": "string"},
                    },
                    "additionalProperties": False,
                },
            },
            "review_questions": text_array,
            "common_mistakes": text_array,
            "final_review": text_array,
            "glossary": {"type": "array", "items": definition},
        },
        "required": ["sections"],
        "additionalProperties": False,
    }

def _response_schema(settings: Settings) -> dict | None:
    """The schema to send, or ``None`` when structured output is off."""
    return notes_response_schema() if getattr(settings, "note_structured_output", False) else None


# ===========================================================================
# Deterministic merge (ported verbatim: conservative, no re-summarising)
# ===========================================================================










































# ===========================================================================
# JSON parsing
# ===========================================================================


def _load_json_payload(payload: dict, *, mode: str = "full") -> StructuredNotes:
    try:
        notes = StructuredNotes.from_payload(payload, provider_reply=True)
    except (KeyError, TypeError) as exc:
        raise StructuringError("پاسخ سرویس تولید جزوه ساختار معتبری نداشت.") from exc
    if not notes.sections:
        raise StructuringError("ساختار پاسخ جزوه بخش آموزشیِ قابل‌خواندن نداشت.")
    return notes


# ===========================================================================
# Deterministic lecture context (no LLM call: chunk openings)
# ===========================================================================

_SLIDE_TOPIC_HEADING_RE = re.compile(
    r"(?m)^###\s+((?:ادامهٔ\s+)?اسلاید\s+[0-9۰-۹٠-٩]+(?:\s*[—–-]\s*[^\n]+)?|"
    r"(?:ادامهٔ\s+)?گفتار بدون نگاشت مطمئن به اسلاید)"
)
_LEADING_WRAPPER_HEADINGS_RE = re.compile(r"^(?:\s*#{1,6}\s+[^\n]+\n+)+")


@dataclass(frozen=True, slots=True)
class LectureContext:
    """Bounded chunk orientation, separate from the complete content plan."""

    title: str = ""
    topics: tuple[str, ...] = ()
    plan: ContentPlan | None = None

    @property
    def is_empty(self) -> bool:
        return not (self.title or self.topics)

    def topic_for(self, index: int, total: int) -> str:
        if 0 < index <= len(self.topics):
            return self.topics[index - 1]
        return ""


_SENTENCE_SPAN = re.compile(r"(?:[!?؟…]+|؛|(?<!\d)\.(?!\d))[»)\]”\"']*")


def _chunk_topic_summary(chunk: str) -> str:
    """Summarize the topics of one chunk from its slide headings or opening sentence."""
    slide_headings = [
        " ".join(match.split())
        for match in _SLIDE_TOPIC_HEADING_RE.findall(chunk)
        if match.strip()
    ]
    slide_headings = list(dict.fromkeys(slide_headings))
    if slide_headings:
        summary = "؛ ".join(slide_headings)
        if len(summary) > PRESENTATION_CHUNK_TOPIC_MAX_CHARS:
            summary = summary[:PRESENTATION_CHUNK_TOPIC_MAX_CHARS].rsplit("؛", 1)[0] + "؛ …"
        return summary
    stripped = chunk.strip()
    unwrapped = _LEADING_WRAPPER_HEADINGS_RE.sub("", stripped).strip() or stripped
    opening = unwrapped[:CONTEXT_HEAD_CHARS]
    first_sentence = opening
    match = _SENTENCE_SPAN.search(opening)
    if match and match.end() >= 10:
        first_sentence = opening[: match.end()]
    return " ".join(first_sentence.split())


def build_context(
    chunks: list[str], *, plan: ContentPlan | None = None,
    source_ranges: Sequence[SourceRange] = (),
) -> LectureContext:
    """Project a full source plan onto the existing positional prompt digest.

    Callers without source ranges keep the original slide/opening hints.
    Prompt limits never truncate or change the canonical plan.
    """
    if plan is not None and len(source_ranges) != len(chunks):
        raise ValueError("context source ranges must align with chunks")
    by_block = {
        block_id: topic.title for topic in (plan.topics if plan is not None else ())
        for block_id in topic.source_block_ids
    }
    topics: list[str] = []
    used_chars = 0
    for index, chunk in enumerate(chunks):
        topic = ""
        if plan is not None:
            titles = dict.fromkeys(by_block[block_id] for block_id in source_ranges[index].block_ids if block_id in by_block)
            for title in titles:
                addition = ("؛ " if topic else "") + title
                if len(topic) + len(addition) > PRESENTATION_CHUNK_TOPIC_MAX_CHARS:
                    break
                topic += addition
        if not topic:
            topic = _chunk_topic_summary(chunk)
        if not topic:
            # Keep one slot per input chunk: topic_for(index) is positional.
            topics.append("")
            continue
        position = to_persian_digits(len(topics) + 1)
        rendered_topic = f"({position}) {topic}"
        separator_chars = 2 if used_chars else 0  # the Persian comma and following space
        addition_chars = separator_chars + len(rendered_topic)
        if used_chars + addition_chars > CONTEXT_DIGEST_MAX_CHARS:
            # Preserve positional alignment even after the digest size cap.
            topics.append("")
            continue
        topics.append(topic)
        used_chars += addition_chars
    return LectureContext(title=plan.title if plan is not None else "", topics=tuple(topics), plan=plan)


def context_block_for(
    context: LectureContext, documents: list[str], index: int
) -> str:
    """The orientation block for part ``index``: the topic map and neighbours.

    The topic of *this* part is not repeated here — the chunk template appends
    it after the text (``build_chunk_message``), so it appears exactly once in
    the request. The neighbour windows are short sentences so a boundary
    sentence can be continued rather than restarted; they are never long enough
    to be noted again.
    """
    total = len(documents)
    lines: list[str] = []
    listed_topics = [
        f"({to_persian_digits(position)}) {topic}"
        for position, topic in enumerate(context.topics, start=1)
        if topic
    ]
    if listed_topics:
        lines.append("موضوع‌های درس به ترتیب: " + "، ".join(listed_topics))
    if index > 1:
        previous_tail = documents[index - 2].strip()[-NEIGHBOUR_CONTEXT_CHARS:].strip()
        if previous_tail:
            lines.append("چند جملهٔ پایانی بخش پیشین (فقط برای پیوند): … " + previous_tail)
    if index < total:
        next_head = documents[index].strip()[:NEIGHBOUR_CONTEXT_CHARS].strip()
        if next_head:
            lines.append("چند جملهٔ آغاز بخش بعدی (فقط برای پیوند): " + next_head + " …")
    return "\n".join(lines)


