"""Deliverables are fetched, not pushed: the results screen and its buttons.

The pipeline used to end by pushing the raw transcript file, a chat preview of it
and then the booklet. That made the chat a log instead of a workspace, and it
made a transcript that arrived *after* the booklet read like a second,
contradictory answer.

Now a finished job ends with exactly one message: what exists, who spoke, and a
button per artifact. Nothing is sent unasked.

Where the bytes come from is the only subtle part, and it differs per artifact
because the costs differ:

* **Transcript text** — regenerated from the stored transcription row. It is a
  pure function of bytes already in the database (paragraphing plus the chosen
  profile), so the tenth fetch is identical to the first, needs no model call,
  and costs nothing. Regenerating is also what makes the button work months
  later, when a temporary work directory is long gone.
* **Key points** — read from the stored ``notes_json``. Same argument: the notes
  are already persisted, so the list is free and stable.
 * **Booklet PDF / DOCX** — rendered once from the validated stored-note model
  at completion and persisted as owner-scoped binary artifacts. Fetch callbacks
  only send those exact bytes: they never invoke a renderer or a model.


Everything here is deterministic and side-effect free, which is why it is a
module instead of another method on the pipeline.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from typing import Any

logger = logging.getLogger(__name__)

#: The artifacts a finished submission can offer. ``txt`` is the plain-text
#: *file* download; ``transcript`` is the same text rendered in chat. They are
#: independent buttons because a student may want to read it now or save it.
KIND_BOOKLET = "booklet"   # PDF (primary student deliverable)
KIND_DOCX = "docx"         # editable Word version
KIND_REVIEW_HTML = "review_html"  # offline interactive review sheet (self-contained HTML)
KIND_TRANSCRIPT = "transcript"
KIND_TXT = "txt"
KIND_KEYPOINTS = "keypoints"
KIND_QUIZ = "quiz"
KINDS = (
    KIND_BOOKLET,
    KIND_DOCX,
    KIND_REVIEW_HTML,
    KIND_TRANSCRIPT,
    KIND_TXT,
    KIND_KEYPOINTS,
    KIND_QUIZ,
)

def reference_for(submission_id: int) -> str:
    """Stable display reference for a stored submission."""
    return f"GMS-{int(submission_id)}"


def key_points_of(notes_json: str | None) -> list[str]:
    """Read the key points out of a stored notes document.

    The stored blob is whatever the notes model produced; anything unreadable is
    reported as "no key points" rather than raised, because a corrupt notes
    document must not break a delivery button that is otherwise fine.
    """
    if not notes_json:
        return []
    try:
        payload = json.loads(notes_json)
    except (TypeError, ValueError):
        logger.warning("stored notes are not readable JSON; key points unavailable")
        return []
    if not isinstance(payload, dict):
        return []
    raw = payload.get("key_points")
    if raw is None:
        raw = payload.get("keyPoints")
    if not isinstance(raw, Iterable) or isinstance(raw, (str, bytes, dict)):
        return []
    points = [str(item).strip() for item in raw]
    return [point for point in points if point]


async def transcript_artifact(db: Any, submission_id: int, profile: str) -> str | None:
    """Rebuild the raw transcript text for one submission, or ``None``.

    Rebuilding — instead of keeping a copy — is deliberate: the transcript is a
    deterministic transformation of a row that is already persisted, so the
    copy would be a second source of truth that can drift. It also means the
    button keeps working after the job's scratch directory is deleted.
    """
    from .transcript import Paragraph, TranscriptDocument, render

    row = await db.transcription(int(submission_id))
    if not row:
        return None
    text = str(row.get("text") or "").strip()
    if not text:
        return None
    # The stored text is already cleaned and paragraphed; re-paragraphing it
    # directly (rather than re-running the paragrapher over words, which are not
    # stored) reproduces the delivered body deterministically.
    paragraphs = [
        Paragraph(text=part.strip())
        for part in text.split("\n\n")
        if part.strip()
    ]
    document = TranscriptDocument(tuple(paragraphs))
    return render(document, profile)


async def keypoints_artifact(db: Any, submission_id: int) -> str | None:
    row = await db.transcription(int(submission_id))
    if not row:
        return None
    points = key_points_of(row.get("notes_json"))
    if not points:
        return None
    body = [f"• {point}" for point in points[:12] if str(point).strip()]
    return "\n".join(
        [f"⭐ نکات کلیدی — {reference_for(submission_id)}", "", *body]
    )
