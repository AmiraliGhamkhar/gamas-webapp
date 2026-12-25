"""Booklet structure repair, chunk/compile budgets, section checkpoints and the topic-local section writer.

Part of :mod:`gamas.notes`; import public names from there.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import aiohttp
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field as dataclass_field, replace
from typing import Any

from ..document_model import ContentPlan, NormalizedDocument, PlannedTopic
from .._prompt_block import (
    SINGLE_CHUNK_HEADER,
    build_chunk_message,
    section_writer_system_prompt,
    synthesis_system_prompt,
)
from ..booklet.telemetry import record_lineage_event
from ..config import Settings
from ..llm import LLMError, booklet_input_budget, build_chunk_budget
from ..textnorm import to_persian_digits
from ..semantic_segments import SemanticRecovery, SemanticSource, SemanticUnit
from ..textnorm import normalize_for_compare
from ..booklet.fallback import _fallback_title, deterministic_fallback_notes, is_usable_transcript
from ..booklet.merge import _combine_sections, merge_structured_notes
from ..booklet.models import (
    _GENERIC_BOOKLET_TITLES,
    section_plain_text,
    QUALITY_DEGRADED,
    QUALITY_REPAIRED,
    QUALITY_VERIFIED,
    FailedSection,
    NoteSection,
    StructuredNotes,
    StructuringError,
)
from .. import notes as _facade
from ._base import _load_json_payload, _response_schema

logger = logging.getLogger("gamas.notes")


def ensure_structured_booklet(notes: StructuredNotes, source: str) -> StructuredNotes:
    """Repair mandatory booklet structure locally, preserving source content.

    A malformed/empty model shape is replaced with a source-preserving outline;
    optional sections are never invented. The function is intentionally local
    and deterministic so schema/format problems do not require another provider
    call or turn a usable transcript into a failed job.
    """
    source_usable = is_usable_transcript(source)
    if not source_usable and not any(section.has_content for section in notes.sections):
        raise StructuringError("متن پیاده‌سازی‌شده برای ساخت جزوه محتوای قابل‌استفاده‌ای نداشت.")
    sections: list[NoteSection] = []
    changed = False
    for index, section in enumerate(notes.sections, start=1):
        body = section_plain_text(replace(section, heading="")).strip()
        if not section.has_content or not body:
            changed = True
            continue
        heading = section.heading.strip() or f"بخش {to_persian_digits(index)}"
        if heading != section.heading:
            changed = True
        sections.append(replace(section, heading=heading))
    if not sections:
        if not source_usable:
            raise StructuringError("متن پیاده‌سازی‌شده برای ساخت جزوه محتوای قابل‌استفاده‌ای نداشت.")
        return deterministic_fallback_notes(source)

    title = notes.title.strip()
    if not title or normalize_for_compare(title) in _GENERIC_BOOKLET_TITLES:
        if source_usable:
            title = _fallback_title(source)
        else:
            title = sections[0].heading.strip() if sections else "جزوهٔ گاماس"
        changed = True

    # A final review is mandatory for a delivered full booklet. When a provider
    # omits it, reuse already source-grounded material rather than fabricate a
    # new recap or spend another whole-booklet request.
    final_review = tuple(item for item in notes.final_review if item.strip())
    if not final_review:
        candidates = list(notes.key_points)
        if not candidates:
            candidates = [point for section in sections for point in section.key_points]
        if not candidates:
            candidates = [
                value
                for section in reversed(sections)
                for value in (*section.paragraphs, *section.bullets)
                if value.strip()
            ]
        final_review = tuple(dict.fromkeys(candidates[:8]))
        changed = True
    if changed and notes.quality_state == QUALITY_VERIFIED:
        state = QUALITY_REPAIRED
    else:
        state = notes.quality_state
    return replace(
        notes,
        title=title,
        sections=tuple(sections),
        final_review=final_review,
        quality_state=state,
    )


# ===========================================================================
# The map-reduce pipeline
# ===========================================================================


def effective_chunk_chars(
    settings: Settings, *, system_prompt: str, extra_reserve_chars: int = 0
) -> int:
    """Return the authoritative safe source-character ceiling for one request."""
    budget = build_chunk_budget(
        settings, system=system_prompt,
        user_metadata=" " * max(0, extra_reserve_chars),
        schema=_response_schema(settings), task="BOOKLET_GENERATION",
    )
    if budget.input_tokens <= 0 or budget.chunk_char_ceiling <= 0:
        raise StructuringError(
            "پنجرهٔ زمینهٔ مدل پس از کسر دستور، قالب، سقف پاسخ و حاشیهٔ ایمنی، فضایی برای متن ورودی ندارد."
        )
    return budget.chunk_char_ceiling


def effective_compile_max_chars(
    settings: Settings, *, mode: str = "full", presentation: bool = False
) -> int:
    """Editorial character ceiling; route dispatch also checks actual token budgets."""
    from ..booklet.synthesis import synthesis_schema

    available_tokens = booklet_input_budget(
        settings, system=synthesis_system_prompt(), user_metadata="",
        schema=synthesis_schema() if settings.note_structured_output else None, task="BOOKLET_COMPILE",
    )
    if available_tokens <= 0:
        return 0
    derived = min(int(available_tokens * settings.llm_token_estimation_chars_per_token), _facade.COMPILE_HARD_MAX_CHARS)
    if settings.note_compile_max_chars > 0:
        return min(settings.note_compile_max_chars, derived)
    return derived


MAX_NOTE_CONCURRENCY = 8


def _note_semaphore(settings: Settings, chunks: int) -> asyncio.Semaphore:
    """Bound map concurrency by the setting *and* the number of chunks.

    A semaphore of ``NOTE_CONCURRENCY`` over two chunks is two idle slots, and
    over a hundred chunks it is a rate-limit generator; the useful limit is the
    smaller of the configured value and the actual work, capped at
    :data:`MAX_NOTE_CONCURRENCY`.
    """
    configured = max(1, int(getattr(settings, "note_concurrency", 1) or 1))
    return asyncio.Semaphore(max(1, min(configured, MAX_NOTE_CONCURRENCY, max(1, chunks))))




_SectionKey = tuple[str, int, int]


def _section_key(unit: SemanticUnit) -> _SectionKey:
    return unit.topic_id, unit.source_range.start_offset, unit.source_range.end_offset


@dataclass(slots=True)
class SectionCheckpoint:
    """Job-local progress. Serialize via a caller-owned, trusted checkpoint store.

    It is not a booklet artifact. Only verified response shapes are retained;
    local fallback and failed provider replies are not cached as successes.
    """

    fingerprint: str = ""
    plan: ContentPlan | None = None
    completed: dict[_SectionKey, StructuredNotes] = dataclass_field(default_factory=dict)
    split_reasons: dict[_SectionKey, str] = dataclass_field(default_factory=dict)
    lineage_events: list[dict[str, Any]] = dataclass_field(default_factory=list)

    def record_event(self, **event: Any) -> None:
        record_lineage_event(self.lineage_events, **event)

    def to_payload(self) -> dict:
        return {
            "version": 2, "fingerprint": self.fingerprint,
            "plan": self.plan.to_payload() if self.plan is not None else None,
            "completed": [[list(key), notes.to_payload()] for key, notes in sorted(self.completed.items())],
            "splits": [[list(key), reason] for key, reason in sorted(self.split_reasons.items())],
            "lineage_events": list(self.lineage_events),
        }

    @classmethod
    def from_payload(cls, payload: object) -> SectionCheckpoint:
        if (not isinstance(payload, dict) or payload.get("version") not in (1, 2)
                or not isinstance(payload.get("fingerprint"), str)):
            raise ValueError("invalid section checkpoint")
        plan = ContentPlan.from_payload(payload["plan"]) if payload.get("plan") is not None else None
        checkpoint = cls(payload["fingerprint"], plan)
        if payload.get("version") == 2:
            events = payload.get("lineage_events")
            if not isinstance(events, list):
                raise ValueError("invalid lineage event list")
            for event in events:
                if (not isinstance(event, dict)
                        or not isinstance(event.get("stage"), str)
                        or not isinstance(event.get("event"), str)
                        or not isinstance(event.get("status"), str)
                        or type(event.get("sequence")) is not int or event["sequence"] < 1
                        or any(not isinstance(event.get(field, ""), str)
                               for field in ("unit_id", "request_id", "reason"))
                        or any(not isinstance(event.get(field, []), list)
                               or any(not isinstance(value, str) for value in event.get(field, []))
                               for field in ("topic_ids", "source_block_ids", "section_ids"))
                        or (event.get("source_range") is not None
                            and (not isinstance(event["source_range"], list)
                                 or len(event["source_range"]) != 2
                                 or any(type(value) is not int for value in event["source_range"])) )):
                    raise ValueError("invalid lineage event")
                # Rebuild from the strict, content-free fields only. This keeps
                # checkpoint payloads from becoming a source/prompt side channel.
                checkpoint.lineage_events.append({
                    "sequence": event["sequence"],
                    "stage": event["stage"],
                    "event": event["event"],
                    "status": event["status"],
                    "unit_id": str(event.get("unit_id") or ""),
                    "request_id": str(event.get("request_id") or ""),
                    "topic_ids": [str(value) for value in event.get("topic_ids", ())],
                    "source_range": event.get("source_range"),
                    "source_block_ids": [str(value) for value in event.get("source_block_ids", ())],
                    "section_ids": [str(value) for value in event.get("section_ids", ())],
                    "reason": str(event.get("reason") or "")[:80],
                })
        for field in ("completed", "splits"):
            items = payload.get(field)
            if not isinstance(items, list):
                raise ValueError("invalid section checkpoint entries")
            seen: set[_SectionKey] = set()
            for item in items:
                if not isinstance(item, list) or len(item) != 2:
                    raise ValueError("invalid section checkpoint entry")
                key, data = item
                if (not isinstance(key, list) or len(key) != 3 or not isinstance(key[0], str)
                        or type(key[1]) is not int or type(key[2]) is not int or not 0 <= key[1] < key[2]):
                    raise ValueError("invalid section checkpoint range key")
                identity = (key[0], key[1], key[2])
                if identity in seen:
                    raise ValueError("duplicate section checkpoint range key")
                seen.add(identity)
                if field == "completed" and isinstance(data, dict):
                    checkpoint.completed[identity] = _load_json_payload(data)
                elif field == "splits" and data in ("context_overflow", "output_truncation"):
                    checkpoint.split_reasons[identity] = data
                else:
                    raise ValueError("invalid section checkpoint entry value")
        if checkpoint.completed.keys() & checkpoint.split_reasons.keys():
            raise ValueError("completed section cannot also require splitting")
        if not checkpoint.fingerprint and (checkpoint.completed or checkpoint.split_reasons):
            raise ValueError("unbound section checkpoint")
        return checkpoint


class SectionGenerationError(StructuringError):
    """An incomplete map can be resumed, never delivered as a complete booklet.

    ``partial_notes`` is a degraded diagnostic artifact containing only valid
    completed sections. The checkpoint is the authoritative resume payload;
    callers may retain the partial draft but must not claim complete coverage.
    """

    def __init__(self, failures: tuple[FailedSection, ...], checkpoint: SectionCheckpoint) -> None:
        super().__init__("یک یا چند موضوع ساخته نشد؛ جزوهٔ ناقص به‌عنوان خروجی کامل تحویل داده نمی‌شود.")
        self.failures = failures
        self.checkpoint = checkpoint
        completed = [checkpoint.completed[key] for key in sorted(checkpoint.completed)]
        self.partial_notes = (
            replace(
                merge_structured_notes(completed),
                quality_state=QUALITY_DEGRADED,
                failed_sections=failures,
            )
            if completed else None
        )


CheckpointCallback = Callable[[SectionCheckpoint], Awaitable[None]]


_SECTION_LOCATOR_LINE = re.compile(
    r"(?m)^[ \t]*\[((?:صفحهٔ|اسلاید|بخش|page|slide|section)[ \t]+[^\]\n]{1,100})\][ \t]*$", re.I,
)


def _section_provenance(
    notes: StructuredNotes, source: SemanticSource, unit: SemanticUnit,
    plan: ContentPlan | None = None,
) -> StructuredNotes:
    # Bind to real blocks, even if an oversized page was split after its
    # locator line. Bracket delimiters are input syntax, not the stored label.
    refs = unit.source_range.block_ids
    locators = dict.fromkeys(
        " ".join(label.strip("[]").split())
        for block_id in refs
        for label in ((source.locators_by_id[block_id],) if block_id in source.locators_by_id else
                      _SECTION_LOCATOR_LINE.findall(source.blocks_by_id[block_id].text))
    )
    allowed = tuple(locators)
    topics = {topic.id: topic for topic in plan.topics} if plan is not None else {}
    covered = [topics[key] for key in unit.covered_topic_ids if key in topics]
    sections: list[NoteSection] = []
    for index, section in enumerate(notes.sections, 1):
        selected = topics.get(unit.topic_id)
        if covered:
            heading = normalize_for_compare(section.heading)
            exact_matches = [topic for topic in covered if normalize_for_compare(topic.title) == heading]
            if len(exact_matches) == 1:
                selected = exact_matches[0]
            elif len(covered) == len(notes.sections):
                # Packed generation requests are instructed to return one
                # section per topic. Position is a deterministic fallback when
                # headings are editorial variants rather than exact titles.
                selected = covered[index - 1]
        topic_id = selected.id if selected is not None else unit.topic_id
        parent_id = selected.parent_id if selected is not None else unit.parent_id
        sections.append(replace(
            section, source_locators=allowed, topic_id=topic_id, parent_topic_id=parent_id,
            section_id=f"{topic_id}:{unit.source_range.start_offset}:{unit.source_range.end_offset}:{index}",
            source_block_ids=refs,
        ))
    return replace(notes, input_ranges=(unit.source_range,), sections=tuple(sections))


_MAX_SHARED_TERMINOLOGY = 16


def _chapter_for_topic(topic: PlannedTopic, plan: ContentPlan) -> dict[str, str] | None:
    """Resolve chapter identity directly from the canonical ContentPlan."""
    if topic.chapter_id or topic.chapter_title:
        return {"id": topic.chapter_id, "title": topic.chapter_title}
    by_id = {item.id: item for item in plan.topics}
    root = topic
    seen: set[str] = {root.id}
    while root.parent_id and root.parent_id in by_id and root.parent_id not in seen:
        root = by_id[root.parent_id]
        seen.add(root.id)
    if root.title:
        return {"id": root.id, "title": root.title}
    return None


def _section_prompt_metadata(
    topic: PlannedTopic,
    plan: ContentPlan,
    position: int,
    *,
    strict: bool,
    packed_topics: Sequence[PlannedTopic] = (),
    source_body: str = "",
) -> str:
    # The plan projection is deliberately structural. No other topic's prose,
    # examples, numbers, or source text is included in this writer's request.
    # The explicit content expectations the section must not drop -- critical
    # terminology and important numbers -- travel under ``must_preserve`` so the
    # writer knows exactly what has to survive into the section, instead of
    # being left to notice every term or number on its own. Source-grounded
    # facts (``important_facts``) are deliberately omitted here: they are full
    # source sentences already carried in the source body, and repeating them
    # would inflate the request budget without adding new information.
    #
    # For a packed or split unit the expectations are aggregated across only the
    # topics whose source ranges are actually in this unit (``packed_topics``),
    # never a sibling topic whose blocks were not assigned here. When the
    # unit's source body is available, expectations are further scoped to the
    # signals that actually appear in that body, so a split leaf is never asked
    # to preserve a term or number from a block it does not own. Only non-empty
    # expectations are included; an empty list means the source had none, never
    # that one was lost.
    scoped = packed_topics or (topic,)
    terms: list[str] = []
    numbers: list[str] = []
    dimensions: list[str] = []
    for item in scoped:
        terms.extend(item.critical_terms)
        numbers.extend(item.important_numbers)
        dimensions.extend(item.required_dimensions)
    if source_body:
        terms = [term for term in terms if term in source_body]
        numbers = [number for number in numbers if number in source_body]
    must_preserve: dict[str, tuple[str, ...]] = {}
    if terms:
        must_preserve["terms"] = tuple(dict.fromkeys(terms))
    if numbers:
        must_preserve["numbers"] = tuple(dict.fromkeys(numbers))
    # The dimensions the plan derived from the source are a *minimum* content
    # contract, not a hint. They travel next to ``must_preserve`` for the same
    # reason: the writer must not have to rediscover, on its own, that this
    # range explains a mechanism, carries an example, or states an exception.
    required_dimensions = tuple(dict.fromkeys(dimensions))
    if required_dimensions:
        must_preserve["dimensions"] = required_dimensions

    by_id = {item.id: item for item in plan.topics}
    prev_topic = plan.topics[position - 2] if position > 1 else None
    next_topic = plan.topics[position] if position < len(plan.topics) else None

    dependencies = [
        {"id": dep_id, "title": by_id[dep_id].title}
        for dep_id in topic.depends_on
        if dep_id in by_id and by_id[dep_id].title
    ]

    # Collect compact shared canonical terminology: only terms that appear in
    # at least two topics across the plan (genuinely shared booklet terms), so
    # single-topic tokens never leak into an unrelated unit's prompt.
    term_counts: dict[str, int] = {}
    for item in plan.topics:
        for term in dict.fromkeys(item.critical_terms):
            if term:
                term_counts[term] = term_counts.get(term, 0) + 1
    shared_terms: list[str] = []
    for neighbor in (
        *(by_id[d] for d in topic.depends_on if d in by_id),
        *(item for item in (prev_topic, next_topic) if item is not None),
        *plan.topics,
    ):
        for term in neighbor.critical_terms:
            if term and term_counts.get(term, 0) >= 2 and term not in shared_terms:
                shared_terms.append(term)
                if len(shared_terms) >= _MAX_SHARED_TERMINOLOGY:
                    break
        if len(shared_terms) >= _MAX_SHARED_TERMINOLOGY:
            break

    topic_payload: dict[str, object] = {
        "id": topic.id,
        "title": topic.title,
        "parent_id": topic.parent_id,
        "dimensions_if_evidenced": topic.required_dimensions,
        "must_preserve": must_preserve,
    }
    if dependencies:
        topic_payload["depends_on"] = dependencies

    plan_payload: dict[str, object] = {
        "position": position,
        "topic_count": len(plan.topics),
        "previous_id": prev_topic.id if prev_topic is not None else None,
        "next_id": next_topic.id if next_topic is not None else None,
    }
    if prev_topic is not None and prev_topic.title:
        plan_payload["previous_title"] = prev_topic.title
    if next_topic is not None and next_topic.title:
        plan_payload["next_title"] = next_topic.title
    chapter = _chapter_for_topic(topic, plan)
    if chapter is not None:
        plan_payload["chapter"] = chapter
    if shared_terms:
        plan_payload["shared_terminology"] = tuple(shared_terms)

    payload: dict[str, object] = {
        "topic": topic_payload,
        "plan": plan_payload,
        "strict_grounding": strict,
    }
    if topic.description and (not source_body or topic.description in source_body):
        topic_payload["expected_content"] = topic.description
    if len(packed_topics) > 1:
        payload["packed_topics"] = [
            {"id": item.id, "title": item.title, **({"parent_id": item.parent_id} if item.parent_id else {})}
            for item in packed_topics
        ]
    return "موضوع و طرح (فقط ساختار): " + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class SectionWriter:
    """Bind topic-local generation to the existing provider router and semaphore."""

    def __init__(
        self, settings: Settings, session: aiohttp.ClientSession, *, mode: str = "full",
        semaphore: asyncio.Semaphore | None = None, checkpoint: SectionCheckpoint | None = None,
        on_checkpoint: CheckpointCallback | None = None,
    ) -> None:
        self.settings = settings
        self.session = session
        self.mode = mode
        self.semaphore = semaphore or _note_semaphore(settings, settings.note_concurrency)
        self.checkpoint = checkpoint if checkpoint is not None else SectionCheckpoint()
        self.recoveries: list[SemanticRecovery] = []
        self.failures: list[FailedSection] = []
        self._binding: tuple[NormalizedDocument, ContentPlan] | None = None
        self._on_checkpoint = on_checkpoint
        self._checkpoint_lock = asyncio.Lock()

    async def save_checkpoint(self) -> None:
        if self._on_checkpoint is not None:
            async with self._checkpoint_lock:
                try:
                    await self._on_checkpoint(self.checkpoint)
                except Exception as exc:
                    logger.warning("section checkpoint store failed error=%s", type(exc).__name__)

    def bind(self, document: NormalizedDocument, plan: ContentPlan, units: Sequence[SemanticUnit] = ()) -> None:
        if self._binding is not None and self._binding[0] is document and self._binding[1] is plan:
            return
        digest = hashlib.sha256(document.text.encode("utf-8", errors="surrogatepass"))
        digest.update(plan.to_json().encode("utf-8", errors="surrogatepass"))
        digest.update(section_writer_system_prompt().encode("utf-8"))
        digest.update(str((self.mode, self.settings.note_strict_grounding)).encode("ascii"))
        for unit in units:
            digest.update(repr(_section_key(unit)).encode("utf-8"))
        fingerprint = digest.hexdigest()
        if self.checkpoint.fingerprint and self.checkpoint.fingerprint != fingerprint:
            raise ValueError("section checkpoint belongs to a different source or plan")
        self.checkpoint.fingerprint = fingerprint
        self.checkpoint.plan = plan
        self._binding = (document, plan)

    def failure(self, source: SemanticSource, unit: SemanticUnit, exc: Exception) -> StructuredNotes:
        recovered: StructuredNotes | None = None
        if self.settings.note_enable_deterministic_fallback:
            try:
                recovered = deterministic_fallback_notes(source.body(unit), title=unit.title)
            except StructuringError:
                pass
        failure = FailedSection(unit.topic_id, unit.source_range, type(exc).__name__, recovered is not None)
        self.failures.append(failure)
        logger.warning("section writer topic=%s range=%d:%d outcome=%s error=%s", unit.topic_id,
                       unit.source_range.start_offset, unit.source_range.end_offset,
                       "FALLBACK" if recovered is not None else "FAILED", failure.error_type)
        if recovered is None:
            # The provider-failure branch records its failure before checkpoint
            # persistence; avoid appending a duplicate post-persist lineage event.
            raise SectionGenerationError((failure,), self.checkpoint) from exc
        if unit.title and recovered.sections and recovered.sections[0].heading.startswith("بخش "):
            recovered = replace(
                recovered,
                sections=(replace(recovered.sections[0], heading=unit.title), *recovered.sections[1:]),
            )
        recovered = _section_provenance(
            recovered, source, unit, plan=self._binding[1] if self._binding is not None else None,
        )
        if self.checkpoint is not None:
            self.checkpoint.record_event(
                stage="generated_sections", event="deterministic_fallback", status="recovered",
                unit_id=unit.unit_id, topic_ids=unit.covered_topic_ids,
                source_range=(unit.source_range.start_offset, unit.source_range.end_offset),
                source_block_ids=unit.source_range.block_ids,
                section_ids=tuple(section.section_id for section in recovered.sections),
                reason=failure.error_type,
            )
        return recovered

    @staticmethod
    def topics_for_range(unit: SemanticUnit, plan: ContentPlan) -> tuple[PlannedTopic, ...]:
        ids = set(unit.covered_topic_ids)
        return tuple(topic for topic in plan.topics if topic.id in ids and any(
            span.start_offset < unit.source_range.end_offset
            and unit.source_range.start_offset < span.end_offset
            for span in topic.source_ranges
        ))

    @classmethod
    def rebind_split_unit(cls, unit: SemanticUnit, plan: ContentPlan) -> SemanticUnit:
        """Bind an overflow leaf to the topics its exact source range intersects."""
        topics = cls.topics_for_range(unit, plan)
        if not topics:
            return unit
        first = topics[0]
        return replace(unit, topic_id=first.id, title=first.title, parent_id=first.parent_id,
                       packed_topic_ids=tuple(topic.id for topic in topics) if len(topics) > 1 else (),
                       packed_titles=tuple(topic.title for topic in topics) if len(topics) > 1 else ())

    async def write_unit(
        self, topic: PlannedTopic, source: SemanticSource, unit: SemanticUnit, plan: ContentPlan,
        *, position: int, index: int, total: int, header: str = "", standalone: bool = False,
    ) -> StructuredNotes:
        def render(part: SemanticUnit) -> str:
            body = source.body(part)
            packed_topics = self.topics_for_range(part, plan)
            part_topic = packed_topics[0] if packed_topics else topic
            part_position = plan.topics.index(part_topic) + 1 if part_topic in plan.topics else position
            metadata = _section_prompt_metadata(
                part_topic,
                plan,
                part_position,
                strict=self.settings.note_strict_grounding,
                packed_topics=packed_topics if len(packed_topics) > 1 else (),
                source_body=body,
            )
            # A packed body owns several topics, not just the first one. The
            # plural topic marker makes the writer produce one section per
            # topic; otherwise the model sees one label and silently drops the
            # rest, leaving the verification pass to reconstruct them.
            covered = tuple(item.title for item in packed_topics) if len(packed_topics) > 1 else ()
            if total == 1:
                return build_chunk_message(body, index=1, total=1, topics=covered,
                                           header=(header or SINGLE_CHUNK_HEADER) + "\n" + metadata)
            return build_chunk_message(body, index=index, total=total, topic=part_topic.title,
                                       topics=covered, context_block=metadata, header=header)

        try:
            result = await _facade._structure_piece(
                self.session, self.settings, source, unit, system_prompt=section_writer_system_prompt(),
                mode=self.mode, semaphore=self.semaphore, render=render, recovery_events=self.recoveries,
                writer=self, standalone=standalone,
            )
        except SectionGenerationError:
            raise
        except (LLMError, StructuringError) as exc:
            # A caller-supplied/legacy piece implementation may raise before
            # handing off to the normal leaf failure handler.
            return self.failure(source, unit, exc)
        return result if result.input_ranges else _section_provenance(result, source, unit, plan=plan)


async def generate_section(
    topic: PlannedTopic, document: NormalizedDocument, plan: ContentPlan, router: _facade.SectionWriter,
) -> NoteSection:
    """Write one planned topic, using the same mapper as booklet generation.

    The booklet path retains rich metadata and separate nested sections; the
    one-section adapter combines their typed content for single-topic callers.
    """
    if plan.topic(topic.id) != topic:
        raise ValueError("planned topic is not part of the supplied plan")
    units = _facade.build_semantic_topics(document, plan)
    unit = next((unit for unit in units if unit.topic_id == topic.id), None)
    if unit is None:
        raise ValueError("topic is not an independent semantic unit")
    router.bind(document, plan)
    source = SemanticSource(document)
    position = plan.topics.index(topic) + 1
    metadata = _section_prompt_metadata(topic, plan, position,
                                        strict=router.settings.note_strict_grounding,
                                        source_body=source.body(unit))
    budget = effective_chunk_chars(router.settings, system_prompt=section_writer_system_prompt(),
                                   extra_reserve_chars=len(metadata) + 200)
    units = source.fit([unit], lambda body: len(body) <= budget, max_probe_chars=budget)
    results: list[StructuredNotes] = []
    for start in range(0, len(units), _facade.MAX_NOTE_CHUNKS):
        batch = await asyncio.gather(*(
            router.write_unit(topic, source, part, plan, position=position, index=index,
                              total=len(units), standalone=True)
            for index, part in enumerate(units[start:start + _facade.MAX_NOTE_CHUNKS], start + 1)
        ), return_exceptions=True)
        for result in batch:
            if isinstance(result, BaseException):
                raise result
            results.append(result)
    notes = merge_structured_notes(results)
    section = notes.sections[0]
    for following in notes.sections[1:]:
        section = _combine_sections(section, following)
    return section


