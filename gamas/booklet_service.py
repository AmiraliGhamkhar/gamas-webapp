"""Transport-neutral entry to the existing transcript booklet pipeline.

This service does not admit jobs, bill, persist artifacts, or deliver results.
Callers must implement those lifecycle responsibilities before exposing it to
untrusted requests. Generation failures are propagated to the caller.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from .booklet.pipeline import FinalizedBooklet, finalize, generate
from .booklet.telemetry import enter_job_scope, exit_job_scope
from .document_model import NormalizedDocument
from .notes import StructuringError

if TYPE_CHECKING:
    from aiohttp import ClientSession

    from .config import Settings


async def generate_transcript_booklet(
    source: str | NormalizedDocument,
    settings: Settings,
    session: ClientSession,
    *,
    submission_id: int,
    on_stage: Any = None,
    on_incomplete: Any = None,
    generate_fn: Callable[..., Any] = generate,
    structure_transcript_fn: Any = None,
) -> FinalizedBooklet:
    """Generate and finalize through the existing pipeline, without a transport.

    ``on_stage`` and ``on_incomplete`` are optional callbacks supplied by a
    caller; this function does not construct transport-specific work items or messages.
    It does not hide provider or quality failures as successful results.
    """
    scope = enter_job_scope(submission_id)
    try:
        notes = await generate_fn(
            source,
            settings,
            session,
            mode=settings.note_mode,
            on_merged=None,
            on_stage=on_stage,
            on_incomplete=on_incomplete,
            structure_transcript_fn=structure_transcript_fn,
        )
    finally:
        exit_job_scope(scope)
    text = source.text if isinstance(source, NormalizedDocument) else source
    result = finalize(
        notes,
        text,
        settings=settings,
        mode=settings.note_mode,
        stage="generation_boundary",
        verify=False,
    )
    if result.notes is None:
        raise StructuringError("booklet structure is invalid")
    return result
