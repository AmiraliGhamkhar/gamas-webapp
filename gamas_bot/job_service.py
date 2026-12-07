"""Transport-neutral normalized job submission and processing core.

This module intentionally has **zero** imports from ``telethon`` or Telegram
adapter modules. Both Web API endpoints and Telegram bot handlers share these
payload contracts, validators, backpressure policies, and the durable
``TextBookletProcessor``.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
import copy
from dataclasses import dataclass
from datetime import datetime
import hashlib
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any
import uuid

from .db_core import InsufficientBalanceError, UserBannedError
from .db_jobs import (
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_MAX_PAYLOAD_BYTES,
    PRIORITY_NORMAL,
    EnqueueResult,
    InvalidJobPayloadError,
    JobRecord,
    QueueCapacityError,
    QueueFullError,
    UserJobLimitError,
    normalize_source,
)
from .job_worker import (
    JobContext,
    JobHandler,
    JobHandlerRegistry,
    PermanentJobError,
)
from .metrics import METRICS

if TYPE_CHECKING:
    from aiohttp import ClientSession

    from .config import Settings
    from .db import Database

logger = logging.getLogger("gamas_bot.job_service")

JOB_TYPE_TEXT_BOOKLET = "text_booklet"
JOB_TYPE_MEDIA_TRANSCRIPTION = "media_transcription"
JOB_TYPE_PRESENTATION_BOOKLET = "presentation_booklet"
JOB_TYPE_DOCUMENT_BOOKLET = "document_booklet"

ALL_JOB_TYPES: frozenset[str] = frozenset(
    {
        JOB_TYPE_TEXT_BOOKLET,
        JOB_TYPE_MEDIA_TRANSCRIPTION,
        JOB_TYPE_PRESENTATION_BOOKLET,
        JOB_TYPE_DOCUMENT_BOOKLET,
    }
)

VALID_OUTPUT_FORMATS: frozenset[str] = frozenset({"pdf", "docx", "md", "html", "txt"})
VALID_MEDIA_TYPES: frozenset[str] = frozenset({"audio", "video", "voice", "document"})
DEFAULT_BOOKLET_CREDIT_SECONDS = 600


def booklet_price_seconds(payload: dict[str, Any] | None = None) -> int:
    """The server-side price of one booklet generation, in ledger seconds.

    The tariff is flat (``DEFAULT_BOOKLET_CREDIT_SECONDS``) and is defined here,
    once, for every transport. It is deliberately independent of the request
    body: a client can neither buy a cheaper job nor be charged more than the
    published tariff. ``payload`` is accepted for signature stability and to
    document that nothing in it is authoritative.
    """
    del payload
    return int(DEFAULT_BOOKLET_CREDIT_SECONDS)


DEFAULT_INLINE_TEXT_LIMIT_BYTES = 32_768
DEFAULT_MAX_TEXT_BYTES = 2 * 1024 * 1024
MAX_TITLE_CHARS = 200
MAX_FILENAME_CHARS = 255
MAX_EXTERNAL_REF_KEYS = 12


def _reject_control_chars(value: str, *, field_name: str, allow_newlines: bool = False) -> str:
    if "\x00" in value:
        raise InvalidJobPayloadError(f"{field_name} must not contain NUL bytes")
    if not allow_newlines and ("\r" in value or "\n" in value):
        value = value.replace("\r", " ").replace("\n", " ")
    return value


def _clean_optional_str(
    raw: Any,
    *,
    field_name: str,
    max_len: int,
    default: str = "",
    allow_newlines: bool = False,
) -> str:
    if raw is None:
        return default
    if not isinstance(raw, str):
        raise InvalidJobPayloadError(f"{field_name} must be a string")
    cleaned = _reject_control_chars(raw, field_name=field_name, allow_newlines=allow_newlines).strip()
    if len(cleaned) > max_len:
        raise InvalidJobPayloadError(f"{field_name} exceeds {max_len} characters")
    return cleaned


def _clean_non_negative_int(
    raw: Any, *, field_name: str, default: int = 0, maximum: int | None = None
) -> int:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise InvalidJobPayloadError(f"{field_name} must be an integer")
    if raw < 0:
        raise InvalidJobPayloadError(f"{field_name} must be >= 0")
    if maximum is not None and raw > maximum:
        raise InvalidJobPayloadError(f"{field_name} exceeds maximum {maximum}")
    return raw


def _clean_filename(raw: Any, *, field_name: str = "file_name", required: bool = True) -> str:
    value = _clean_optional_str(raw, field_name=field_name, max_len=MAX_FILENAME_CHARS)
    if not value:
        if required:
            raise InvalidJobPayloadError(f"{field_name} is required")
        return ""
    base = Path(value.replace("\\", "/")).name.strip()
    if not base or base in {".", ".."}:
        raise InvalidJobPayloadError(f"{field_name} must be a valid basename")
    return base


def _clean_storage_path(raw: Any, *, field_name: str = "storage_path") -> str:
    value = _clean_optional_str(raw, field_name=field_name, max_len=1024)
    if not value:
        raise InvalidJobPayloadError(f"{field_name} must be a non-empty path")
    parts = Path(value.replace("\\", "/")).parts
    if ".." in parts:
        raise InvalidJobPayloadError(f"{field_name} must not contain '..' segments")
    return value


def _clean_plain_ref(raw: Any, *, field_name: str) -> dict[str, Any]:
    """Validate a small transport-neutral reference dict (no Telethon/ORM objects)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise InvalidJobPayloadError(f"{field_name} must be an object")
    if len(raw) > MAX_EXTERNAL_REF_KEYS:
        raise InvalidJobPayloadError(f"{field_name} has too many keys")
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not k.strip() or len(k) > 64:
            raise InvalidJobPayloadError(f"{field_name} keys must be short strings")
        if v is None or isinstance(v, (bool, int)):
            out[k] = v
        elif isinstance(v, str):
            out[k] = _clean_optional_str(v, field_name=f"{field_name}.{k}", max_len=256)
        else:
            raise InvalidJobPayloadError(
                f"{field_name}.{k} must be a JSON scalar (no transport objects)"
            )
    return out


def _clean_output_formats(raw: Any) -> list[str]:
    if raw is None:
        return ["pdf"]
    if not isinstance(raw, list) or not raw:
        raise InvalidJobPayloadError("output_formats must be a non-empty list")
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise InvalidJobPayloadError("output_formats entries must be strings")
        fmt = item.strip().lower()
        if fmt not in VALID_OUTPUT_FORMATS:
            raise InvalidJobPayloadError(f"unsupported output format {fmt!r}")
        if fmt not in seen:
            seen.add(fmt)
            cleaned.append(fmt)
    return cleaned


def validate_text_booklet_payload(
    payload: dict[str, Any], *, max_text_bytes: int = DEFAULT_MAX_TEXT_BYTES
) -> dict[str, Any]:
    """Normalize and validate a ``text_booklet`` job payload."""
    if not isinstance(payload, dict):
        raise InvalidJobPayloadError("payload must be a JSON object")
    raw_text_val = payload.get("raw_text")
    storage_val = payload.get("storage_path")
    source_ref_val = payload.get("source_ref")

    out: dict[str, Any] = {}
    has_text = raw_text_val is not None and str(raw_text_val).strip() != ""
    has_storage = storage_val is not None and str(storage_val).strip() != ""
    has_source_ref = isinstance(source_ref_val, dict) and bool(source_ref_val)
    if not (has_text or has_storage or has_source_ref):
        raise InvalidJobPayloadError(
            "text_booklet requires non-empty raw_text, storage_path, or source_ref"
        )
    if raw_text_val is not None:
        if not isinstance(raw_text_val, str):
            raise InvalidJobPayloadError("raw_text must be a string")
        text = _reject_control_chars(raw_text_val, field_name="raw_text", allow_newlines=True).strip()
        if not text and not (has_storage or has_source_ref):
            raise InvalidJobPayloadError("raw_text must not be blank")
        if len(text.encode("utf-8")) > max_text_bytes:
            raise InvalidJobPayloadError(f"raw_text exceeds {max_text_bytes} bytes")
        if text:
            out["raw_text"] = text
            out["text_bytes"] = len(text.encode("utf-8"))
            out["text_sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if has_storage:
        out["storage_path"] = _clean_storage_path(storage_val)
        if "text_bytes" in payload:
            out["text_bytes"] = _clean_non_negative_int(
                payload.get("text_bytes"), field_name="text_bytes", maximum=max_text_bytes
            )
        if "text_sha256" in payload:
            out["text_sha256"] = _clean_optional_str(
                payload.get("text_sha256"), field_name="text_sha256", max_len=64
            )
    if source_ref_val is not None:
        out["source_ref"] = _clean_plain_ref(source_ref_val, field_name="source_ref")

    out["title"] = _clean_optional_str(
        payload.get("title"), field_name="title", max_len=MAX_TITLE_CHARS
    )
    out["file_name"] = _clean_filename(
        payload.get("file_name") or (out["title"] or "text_booklet.txt"),
        required=False,
    )
    out["language"] = _clean_optional_str(
        payload.get("language"), field_name="language", max_len=16, default="auto"
    ) or "auto"
    out["note_mode"] = _clean_optional_str(
        payload.get("note_mode"), field_name="note_mode", max_len=32, default=""
    )
    # ``billed_seconds`` is *display only*. The charge is decided server-side by
    # ``booklet_price_seconds`` at admission and settlement, so a request body
    # can never lower (or raise) the price. The key is kept for older rows so
    # already-persisted payloads stay readable, but it is not trusted.
    out["requested_seconds"] = _clean_non_negative_int(
        payload.get("billed_seconds"),
        field_name="billed_seconds",
        default=0,
        maximum=86_400,
    )
    out["output_formats"] = _clean_output_formats(payload.get("output_formats"))
    if out["language"] not in {"auto", "fa", "fa-IR"}:
        raise InvalidJobPayloadError("booklet output currently supports Persian only")
    if out["note_mode"] not in {"", "full"}:
        raise InvalidJobPayloadError("only full booklet generation is supported")
    if set(out["output_formats"]) - {"pdf", "docx"}:
        raise InvalidJobPayloadError("text booklet exports support PDF and DOCX only")
    if payload.get("external_ref") is not None:
        out["external_ref"] = _clean_plain_ref(
            payload.get("external_ref"), field_name="external_ref"
        )
    return out


def validate_media_transcription_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize and validate a ``media_transcription`` job payload."""
    if not isinstance(payload, dict):
        raise InvalidJobPayloadError("payload must be a JSON object")
    storage_val = payload.get("storage_path")
    source_ref_val = payload.get("source_ref")
    has_storage = storage_val is not None and str(storage_val).strip() != ""
    has_source_ref = isinstance(source_ref_val, dict) and bool(source_ref_val)
    if not (has_storage or has_source_ref):
        raise InvalidJobPayloadError(
            "media_transcription requires storage_path or source_ref"
        )
    out: dict[str, Any] = {
        "file_name": _clean_filename(payload.get("file_name"), required=True),
        "mime_type": _clean_optional_str(
            payload.get("mime_type"), field_name="mime_type", max_len=128
        ),
        "file_size": _clean_non_negative_int(
            payload.get("file_size"), field_name="file_size", default=0
        ),
        "duration_seconds": _clean_non_negative_int(
            payload.get("duration_seconds"),
            field_name="duration_seconds",
            default=0,
            maximum=86_400,
        ),
        "media_type": _clean_optional_str(
            payload.get("media_type"),
            field_name="media_type",
            max_len=24,
            default="audio",
        ).lower()
        or "audio",
        "title": _clean_optional_str(
            payload.get("title"), field_name="title", max_len=MAX_TITLE_CHARS
        ),
        "language": _clean_optional_str(
            payload.get("language"), field_name="language", max_len=16, default="auto"
        )
        or "auto",
        "note_mode": _clean_optional_str(
            payload.get("note_mode"), field_name="note_mode", max_len=32, default=""
        ),
        "generate_booklet": bool(payload.get("generate_booklet", True)),
        "content_hash": _clean_optional_str(
            payload.get("content_hash"), field_name="content_hash", max_len=128
        ),
    }
    if out["media_type"] not in VALID_MEDIA_TYPES:
        raise InvalidJobPayloadError(f"unsupported media_type {out['media_type']!r}")
    if has_storage:
        out["storage_path"] = _clean_storage_path(storage_val)
    if source_ref_val is not None:
        out["source_ref"] = _clean_plain_ref(source_ref_val, field_name="source_ref")
    if payload.get("external_ref") is not None:
        out["external_ref"] = _clean_plain_ref(
            payload.get("external_ref"), field_name="external_ref"
        )
    return out


def validate_presentation_booklet_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize and validate a ``presentation_booklet`` job payload."""
    if not isinstance(payload, dict):
        raise InvalidJobPayloadError("payload must be a JSON object")
    storage_val = payload.get("storage_path")
    source_ref_val = payload.get("source_ref")
    has_storage = storage_val is not None and str(storage_val).strip() != ""
    has_source_ref = isinstance(source_ref_val, dict) and bool(source_ref_val)
    if not (has_storage or has_source_ref):
        raise InvalidJobPayloadError(
            "presentation_booklet requires storage_path or source_ref"
        )
    out: dict[str, Any] = {
        "file_name": _clean_filename(payload.get("file_name"), required=True),
        "mime_type": _clean_optional_str(
            payload.get("mime_type"), field_name="mime_type", max_len=128
        ),
        "file_size": _clean_non_negative_int(
            payload.get("file_size"), field_name="file_size", default=0
        ),
        "slide_count": _clean_non_negative_int(
            payload.get("slide_count"),
            field_name="slide_count",
            default=0,
            maximum=5_000,
        ),
        "title": _clean_optional_str(
            payload.get("title"), field_name="title", max_len=MAX_TITLE_CHARS
        ),
        "source_type": _clean_optional_str(
            payload.get("source_type"),
            field_name="source_type",
            max_len=32,
            default="slides",
        ).lower()
        or "slides",
        "note_mode": _clean_optional_str(
            payload.get("note_mode"), field_name="note_mode", max_len=32, default=""
        ),
        "content_hash": _clean_optional_str(
            payload.get("content_hash"), field_name="content_hash", max_len=128
        ),
    }
    if has_storage:
        out["storage_path"] = _clean_storage_path(storage_val)
    if source_ref_val is not None:
        out["source_ref"] = _clean_plain_ref(source_ref_val, field_name="source_ref")
    if payload.get("external_ref") is not None:
        out["external_ref"] = _clean_plain_ref(
            payload.get("external_ref"), field_name="external_ref"
        )
    return out


def validate_document_booklet_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize and validate a ``document_booklet`` job payload."""
    if not isinstance(payload, dict):
        raise InvalidJobPayloadError("payload must be a JSON object")
    storage_val = payload.get("storage_path")
    source_ref_val = payload.get("source_ref")
    document_id = payload.get("document_id")
    has_storage = storage_val is not None and str(storage_val).strip() != ""
    has_source_ref = isinstance(source_ref_val, dict) and bool(source_ref_val)
    has_doc_id = isinstance(document_id, int) and not isinstance(document_id, bool) and document_id > 0
    if not (has_storage or has_source_ref or has_doc_id):
        raise InvalidJobPayloadError(
            "document_booklet requires document_id, storage_path, or source_ref"
        )
    out: dict[str, Any] = {
        "file_name": _clean_filename(
            payload.get("file_name") or (f"document-{document_id}" if has_doc_id else ""),
            required=True,
        ),
        "mime_type": _clean_optional_str(
            payload.get("mime_type"), field_name="mime_type", max_len=128
        ),
        "file_size": _clean_non_negative_int(
            payload.get("file_size"), field_name="file_size", default=0
        ),
        "page_count": _clean_non_negative_int(
            payload.get("page_count"),
            field_name="page_count",
            default=0,
            maximum=5_000,
        ),
        "title": _clean_optional_str(
            payload.get("title"), field_name="title", max_len=MAX_TITLE_CHARS
        ),
        "content_hash": _clean_optional_str(
            payload.get("content_hash"), field_name="content_hash", max_len=128
        ),
    }
    if isinstance(document_id, int) and not isinstance(document_id, bool) and document_id > 0:
        out["document_id"] = document_id
    if has_storage:
        out["storage_path"] = _clean_storage_path(storage_val)
    if source_ref_val is not None:
        out["source_ref"] = _clean_plain_ref(source_ref_val, field_name="source_ref")
    if payload.get("external_ref") is not None:
        out["external_ref"] = _clean_plain_ref(
            payload.get("external_ref"), field_name="external_ref"
        )
    return out


PAYLOAD_VALIDATORS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    JOB_TYPE_TEXT_BOOKLET: validate_text_booklet_payload,
    JOB_TYPE_MEDIA_TRANSCRIPTION: validate_media_transcription_payload,
    JOB_TYPE_PRESENTATION_BOOKLET: validate_presentation_booklet_payload,
    JOB_TYPE_DOCUMENT_BOOKLET: validate_document_booklet_payload,
}


def validate_job_payload(job_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize *payload* for a built-in ``job_type``."""
    key = str(job_type or "").strip().lower()
    validator = PAYLOAD_VALIDATORS.get(key)
    if validator is None:
        if not isinstance(payload, dict):
            raise InvalidJobPayloadError("payload must be a JSON object")
        return copy.deepcopy(payload)
    return validator(payload)


def _resolve_safe_path(raw_path: str, storage_root: Path | None) -> Path:
    candidate = Path(raw_path)
    if storage_root is not None:
        root_resolved = storage_root.resolve()
        if not candidate.is_absolute():
            resolved = (root_resolved / candidate).resolve()
        else:
            resolved = candidate.resolve()
        if resolved != root_resolved and root_resolved not in resolved.parents:
            raise PermanentJobError(
                "storage_path escapes allowed storage_root",
                error_code="invalid_storage_path",
                safe_message="مسیر فایل ورودی نامعتبر است.",
            )
        return resolved
    return candidate.resolve()


@dataclass(frozen=True)
class BookletInput:
    """Validated worker input; identity comes from the durable job, not its body.

    The current engine writes formal Persian, and only full notes are supported.
    Structured Web content remains available as the stored notes_json model.
    """

    user_id: int
    job_id: str
    transcript: str
    source_title: str
    language: str
    output_formats: tuple[str, ...]
    note_mode: str
    metadata: dict[str, Any]

    @classmethod
    def from_job(cls, ctx: JobContext, transcript: str, *, max_text_bytes: int) -> BookletInput:
        payload = validate_text_booklet_payload(
            {**ctx.payload, "raw_text": transcript}, max_text_bytes=max_text_bytes
        )
        formats = tuple(payload["output_formats"])
        return cls(ctx.user_id, ctx.job_id, transcript, payload["title"],
                   payload["language"], formats, "full", payload.get("external_ref", {}))


class TextBookletProcessor:
    """Transport-neutral durable processor for ``text_booklet`` jobs.

    Reuses :func:`gamas_bot.booklet_service.generate_transcript_booklet`,
    :meth:`gamas_bot.db_billing.BillingRepositoryMixin.ensure_submission_hold`,
    and :meth:`gamas_bot.db_billing.BillingRepositoryMixin.settle_hold` so
    retries and expired-lease recoveries are billing-idempotent.
    """

    def __init__(
        self,
        settings: Settings,
        http_session: ClientSession,
        *,
        storage_root: Path | None = None,
        max_text_bytes: int = DEFAULT_MAX_TEXT_BYTES,
        generate_fn: Callable[..., Any] | None = None,
        structure_transcript_fn: Any = None,
    ) -> None:
        self._settings = settings
        self._http_session = http_session
        self._storage_root = storage_root
        self._max_text_bytes = max(1, int(max_text_bytes))
        self._generate_fn = generate_fn
        self._structure_transcript_fn = structure_transcript_fn

    def _load_text(self, payload: dict[str, Any]) -> str:
        raw_text = payload.get("raw_text")
        if isinstance(raw_text, str) and raw_text.strip():
            return raw_text.strip()
        storage_path = payload.get("storage_path")
        if not isinstance(storage_path, str) or not storage_path.strip():
            raise PermanentJobError(
                "text_booklet payload missing raw_text and storage_path",
                error_code="missing_input",
                safe_message="متن ورودی جزوه یافت نشد.",
            )
        path = _resolve_safe_path(storage_path, self._storage_root)
        if not path.is_file():
            raise PermanentJobError(
                "text_booklet storage file missing",
                error_code="missing_input_file",
                safe_message="فایل متن ورودی یافت نشد یا حذف شده است.",
            )
        size = path.stat().st_size
        if size > self._max_text_bytes:
            raise PermanentJobError(
                "text_booklet storage file exceeds max size",
                error_code="input_too_large",
                safe_message="حجم متن ورودی بیش از حد مجاز است.",
            )
        with path.open("rb") as stream:
            content = stream.read(self._max_text_bytes + 1)
        if len(content) > self._max_text_bytes:
            raise InvalidJobPayloadError("stored transcript exceeds size limit")
        expected_hash = payload.get("text_sha256")
        if expected_hash and hashlib.sha256(content).hexdigest() != expected_hash:
            raise InvalidJobPayloadError("stored transcript checksum mismatch")
        text = content.decode("utf-8").strip()
        if not text:
            raise PermanentJobError(
                "text_booklet storage file is empty",
                error_code="empty_input",
                safe_message="فایل متن ورودی خالی است.",
            )
        return text

    async def __call__(self, ctx: JobContext) -> dict[str, Any]:
        from .booklet_service import generate_transcript_booklet
        from .document_model import NormalizedDocument

        ctx.ensure_active()
        title = str(ctx.payload.get("title") or "").strip()
        file_name = str(ctx.payload.get("file_name") or title or "text_booklet.txt")
        # Price from the server, never from the persisted client payload.
        billed_seconds = booklet_price_seconds(ctx.payload)

        await ctx.report_progress(10, stage="loading_input", message="خواندن متن ورودی")
        from .fileio import run_file_io

        raw_text = await run_file_io(self._load_text, ctx.payload)
        request = BookletInput.from_job(ctx, raw_text, max_text_bytes=self._max_text_bytes)
        normalized = NormalizedDocument.from_source_text(
            raw_text, source_type="txt", title=title
        )
        if not normalized.text.strip():
            raise PermanentJobError(
                "normalized text is empty",
                error_code="empty_input",
                safe_message="متن قابل پردازشی در ورودی یافت نشد.",
            )

        submission_id = ctx.submission_id
        if submission_id is None:
            submission_id = await ctx.db.create_submission(
                ctx.user_id, "text_booklet", file_name
            )
        owner = await ctx.db.submission(submission_id)
        if owner is None or owner.user_id != ctx.user_id:
            raise InvalidJobPayloadError("submission ownership mismatch")
        await ctx.db.set_submission_status(submission_id, "processing")

        # Save the complete input transcript before any model operation.
        await ctx.db.save_transcription(
            submission_id,
            engine="direct_text",
            text=raw_text,
            notes_json="",
        )

        # Idempotent billing hold: retries / recovered leases reuse open holds
        # and never double-charge an already settled hold.
        hold_state = "none"
        if billed_seconds > 0:
            # Admission already reserved this tariff; re-checking/top-up keeps
            # replayed attempts and worker recovery exactly-once.
            hold_state = await ctx.db.ensure_reservation(
                ctx.user_id, submission_id, billed_seconds
            )

        await ctx.report_progress(
            25, stage="generating_notes", message="تولید جزوهٔ علمی ساختاریافته"
        )
        ctx.ensure_active()

        async def _on_stage(stage_name: str, *_args: Any) -> None:
            ctx.ensure_active()
            pct_map = {
                "outline": 35,
                "chunking": 40,
                "structuring": 55,
                "merging": 70,
                "verifying": 80,
                "repairing": 85,
            }
            pct = pct_map.get(str(stage_name).strip().lower(), max(ctx.progress, 45))
            await ctx.report_progress(pct, stage=str(stage_name)[:64])

        kwargs: dict[str, Any] = {
            "submission_id": submission_id,
            "on_stage": _on_stage,
        }
        if self._generate_fn is not None:
            kwargs["generate_fn"] = self._generate_fn
        if self._structure_transcript_fn is not None:
            kwargs["structure_transcript_fn"] = self._structure_transcript_fn

        finalized = await generate_transcript_booklet(
            normalized,
            self._settings,
            self._http_session,
            **kwargs,
        )
        ctx.ensure_active()
        notes = finalized.notes
        if notes is None:
            raise PermanentJobError(
                "booklet finalization returned no notes",
                error_code="note_structure",
                safe_message="ساختار جزوهٔ تولیدشده معتبر نیست.",
            )
        notes_json = notes.to_json()

        await ctx.report_progress(90, stage="saving_result", message="ذخیرهٔ نتیجهٔ جزوه")
        await ctx.db.save_transcription(
            submission_id,
            engine="direct_text",
            text=raw_text,
            notes_json=notes_json,
            speaker_turns_json=None,
            diarization_attempted=False,
            overlap_count=0,
        )
        from .booklet_output import persist_booklet_outputs

        await ctx.db.jobs.assert_lease_active(
            ctx.job.job_id, worker_id=ctx.worker_id, lease_token=ctx.lease_token
        )
        outputs = await persist_booklet_outputs(
            ctx, notes, submission_id=submission_id, title=title,
            file_name=file_name, output_formats=request.output_formats,
            pdf_engine=getattr(self._settings, "note_pdf_engine", "typst"),
        )
        ctx.ensure_active()
        if billed_seconds > 0 and hold_state in {"reserved", "held"}:
            await ctx.db.settle_hold_for_job(
                submission_id,
                billed_seconds,
                job_id=ctx.job.job_id,
                worker_id=ctx.worker_id,
                lease_token=ctx.lease_token,
            )
        else:
            await ctx.db.jobs.assert_lease_active(
                ctx.job.job_id, worker_id=ctx.worker_id, lease_token=ctx.lease_token
            )
        await ctx.db.study_packs.study_pack_finalize(
            ctx.user_id, outputs["pack_id"], status="ready",
        )
        await ctx.db.set_submission_status(submission_id, "done")

        return {
            **outputs,
            "kind": JOB_TYPE_TEXT_BOOKLET,
            "submission_id": submission_id,
            "title": getattr(notes, "title", "") or title or file_name,
            "text_chars": len(normalized.text),
            "notes_chars": len(notes_json),
            "billed_seconds": billed_seconds if hold_state in {"reserved", "held", "settled"} else 0,
            "hold_state": hold_state,
        }


def register_default_handlers(
    registry: JobHandlerRegistry,
    *,
    settings: Settings,
    http_session: ClientSession,
    storage_root: Path | None = None,
    media_handler: JobHandler | None = None,
    presentation_handler: JobHandler | None = None,
    document_handler: JobHandler | None = None,
    replace: bool = False,
) -> None:
    """Register transport-neutral built-in handlers on *registry*."""
    registry.register(
        JOB_TYPE_TEXT_BOOKLET,
        TextBookletProcessor(
            settings,
            http_session,
            storage_root=storage_root,
        ),
        validator=validate_text_booklet_payload,
        replace=replace,
    )
    if media_handler is not None:
        registry.register(
            JOB_TYPE_MEDIA_TRANSCRIPTION,
            media_handler,
            validator=validate_media_transcription_payload,
            replace=replace,
        )
    if presentation_handler is not None:
        registry.register(
            JOB_TYPE_PRESENTATION_BOOKLET,
            presentation_handler,
            validator=validate_presentation_booklet_payload,
            replace=replace,
        )
    if document_handler is not None:
        registry.register(
            JOB_TYPE_DOCUMENT_BOOKLET,
            document_handler,
            validator=validate_document_booklet_payload,
            replace=replace,
        )


def _write_private_text(directory: Path, job_id: str, text: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = directory / f"{job_id}.txt"
    tmp = directory / f".{job_id}.{uuid.uuid4().hex[:6]}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def can_retry_booklet(job: JobRecord) -> bool:
    return (
        job.job_type == JOB_TYPE_TEXT_BOOKLET and job.status == "failed"
        and job.error_code in {"timeout", "connection_error", "database_busy",
                               "http_transport", "llm_transient", "io_error", "lease_expired"}
        and job.billing_status in {"released", "none"}
    )


class JobSubmissionService:
    """Clean transport-neutral facade for admitting, inspecting, and cancelling jobs."""

    def __init__(
        self,
        db: Database,
        *,
        max_active_per_user: int | None = None,
        max_queued_global: int | None = None,
        max_active_global: int | None = None,
        default_max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
        text_storage_dir: Path | None = None,
        inline_text_limit_bytes: int = DEFAULT_INLINE_TEXT_LIMIT_BYTES,
        on_enqueued: Callable[[], None] | None = None,
    ) -> None:
        self._db = db
        self.max_active_per_user = max_active_per_user
        self.max_queued_global = max_queued_global
        self.max_active_global = max_active_global
        self.default_max_attempts = max(1, int(default_max_attempts))
        self.max_payload_bytes = max(1024, int(max_payload_bytes))
        self.text_storage_dir = text_storage_dir
        self.inline_text_limit_bytes = max(512, int(inline_text_limit_bytes))
        self._on_enqueued = on_enqueued

    @classmethod
    def from_settings(
        cls,
        db: Database,
        settings: Settings,
        *,
        text_storage_dir: Path | None = None,
        on_enqueued: Callable[[], None] | None = None,
    ) -> JobSubmissionService:
        return cls(
            db,
            max_active_per_user=settings.job_max_pending_per_user,
            max_queued_global=settings.max_queued_jobs,
            max_active_global=settings.max_queued_jobs + settings.max_active_jobs,
            default_max_attempts=settings.job_default_max_attempts,
            max_payload_bytes=settings.job_max_payload_bytes,
            text_storage_dir=text_storage_dir,
            on_enqueued=on_enqueued,
        )

    async def submit_job(
        self,
        *,
        user_id: int,
        job_type: str,
        payload: dict[str, Any],
        source: str = "web",
        priority: int = PRIORITY_NORMAL,
        max_attempts: int | None = None,
        available_at: datetime | None = None,
        idempotency_key: str | None = None,
        submission_id: int | None = None,
        create_submission: bool = False,
        submission_kind: str | None = None,
        submission_filename: str | None = None,
        create_study_pack: bool = False,
        study_pack_source_type: str | None = None,
        job_id: str | None = None,
        on_duplicate: str = "return",
        check_banned: bool = True,
        validate_builtin: bool = True,
        reserved_seconds: int | None = None,
    ) -> EnqueueResult:
        """Validate, check backpressure, price, deduplicate, and durably enqueue.

        The credit reservation is part of the same SQLite transaction as the
        submission, the optional Study Pack and the ``jobs`` row, so a request
        either owns its credits and its job or has no side effect at all.

        ``reserved_seconds`` is the *server* tariff for non-booklet job types;
        callers never pass a client-supplied number. Leaving it ``None`` applies
        the published booklet tariff for booklet jobs and reserves nothing for
        job types that are billed by their own worker.
        """
        clean_source = normalize_source(source)
        if check_banned and await self._db.is_banned(user_id):
            METRICS.record_job_rejected()
            raise UserBannedError(user_id)
        normalized_payload = (
            validate_job_payload(job_type, payload)
            if validate_builtin
            else copy.deepcopy(payload)
        )
        # The backend decides what the operation costs; nothing in ``payload``
        # can change this number. Booklet jobs always pay the flat tariff;
        # other types reserve nothing here because their worker reserves the
        # measured amount through the same ledger before doing the work.
        if reserved_seconds is None:
            reserved_seconds = (
                booklet_price_seconds(normalized_payload)
                if str(job_type).strip().lower() == JOB_TYPE_TEXT_BOOKLET
                else 0
            )
        else:
            reserved_seconds = int(reserved_seconds)
            if reserved_seconds < 0:
                raise ValueError("reserved_seconds must not be negative")
        attempts = (
            self.default_max_attempts if max_attempts is None else int(max_attempts)
        )
        try:
            if create_submission:
                resolved_filename = submission_filename or normalized_payload.get("file_name")
                pack_title = (
                    (normalized_payload.get("title") or resolved_filename or "بستهٔ مطالعاتی")
                    if create_study_pack
                    else None
                )
                result = await self._db.jobs.enqueue_with_submission(
                    user_id=user_id,
                    job_type=job_type,
                    submission_kind=submission_kind or job_type,
                    filename=resolved_filename,
                    payload=normalized_payload,
                    source=clean_source,
                    priority=priority,
                    max_attempts=attempts,
                    available_at=available_at,
                    idempotency_key=idempotency_key,
                    job_id=job_id,
                    pack_title=pack_title,
                    pack_source_type=study_pack_source_type,
                    max_active_per_user=self.max_active_per_user,
                    max_queued_global=self.max_queued_global,
                    max_active_global=self.max_active_global,
                    max_payload_bytes=self.max_payload_bytes,
                    on_duplicate=on_duplicate,
                    reserved_seconds=reserved_seconds,
                )
            else:
                result = await self._db.jobs.enqueue(
                    user_id=user_id,
                    job_type=job_type,
                    payload=normalized_payload,
                    source=clean_source,
                    priority=priority,
                    max_attempts=attempts,
                    available_at=available_at,
                    idempotency_key=idempotency_key,
                    submission_id=submission_id,
                    job_id=job_id,
                    max_active_per_user=self.max_active_per_user,
                    max_queued_global=self.max_queued_global,
                    max_active_global=self.max_active_global,
                    max_payload_bytes=self.max_payload_bytes,
                    on_duplicate=on_duplicate,
                )
            if result.created and not create_submission and submission_id is not None:
                # The job row already exists (caller-managed submission), so the
                # reservation is stamped on it in its own write transaction.
                # ``reserve_for_job`` is idempotent for a replayed attempt.
                await self._db.reserve_for_job(
                    job_id=result.job.job_id,
                    submission_id=int(submission_id),
                    user_id=int(user_id),
                    seconds=reserved_seconds,
                )
        except UserJobLimitError:
            METRICS.record_job_rejected()
            raise
        except (QueueCapacityError, QueueFullError):
            METRICS.record_job_rejected()
            raise
        except InsufficientBalanceError:
            METRICS.record_job_rejected()
            raise

        if result.created:
            stats = await self._db.jobs.queue_stats()
            METRICS.record_job_queued(queued_now=int(stats.get("pending", 0)))
            if self._on_enqueued is not None:
                self._on_enqueued()
        return result

    async def submit_text_booklet(
        self,
        *,
        user_id: int,
        raw_text: str,
        title: str = "",
        file_name: str | None = None,
        language: str = "auto",
        note_mode: str = "",
        billed_seconds: int = DEFAULT_BOOKLET_CREDIT_SECONDS,
        output_formats: list[str] | None = None,
        source: str = "web",
        priority: int = PRIORITY_NORMAL,
        max_attempts: int | None = None,
        idempotency_key: str | None = None,
        create_submission: bool = True,
        create_study_pack: bool = False,
        external_ref: dict[str, Any] | None = None,
        on_duplicate: str = "return",
    ) -> EnqueueResult:
        """Submit a normalized ``text_booklet`` job from Web, Telegram, or CLI."""
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise InvalidJobPayloadError("raw_text must be a non-empty string")
        cleaned_text = _reject_control_chars(
            raw_text, field_name="raw_text", allow_newlines=True
        ).strip()
        text_bytes = cleaned_text.encode("utf-8")
        if len(text_bytes) > DEFAULT_MAX_TEXT_BYTES:
            raise InvalidJobPayloadError(
                f"raw_text exceeds {DEFAULT_MAX_TEXT_BYTES} bytes"
            )

        assigned_job_id = f"job-{uuid.uuid4().hex}"
        written_path: Path | None = None
        payload: dict[str, Any] = {
            "title": title,
            "file_name": file_name or (f"{title[:80]}.txt" if title.strip() else "text_booklet.txt"),
            "language": language,
            "note_mode": note_mode,
            "billed_seconds": billed_seconds,
            "output_formats": ["pdf"] if output_formats is None else output_formats,
        }
        if external_ref is not None:
            payload["external_ref"] = external_ref

        if (
            self.text_storage_dir is not None
            and len(text_bytes) > self.inline_text_limit_bytes
        ):
            from .fileio import run_file_io_resource

            written_path = await run_file_io_resource(
                _write_private_text, lambda path: path.unlink(missing_ok=True),
                self.text_storage_dir, assigned_job_id, cleaned_text,
            )
            payload["storage_path"] = str(written_path)
            payload["text_bytes"] = len(text_bytes)
            payload["text_sha256"] = hashlib.sha256(text_bytes).hexdigest()
        else:
            payload["raw_text"] = cleaned_text

        try:
            result = await self.submit_job(
                user_id=user_id,
                job_type=JOB_TYPE_TEXT_BOOKLET,
                payload=payload,
                source=source,
                priority=priority,
                max_attempts=max_attempts,
                idempotency_key=idempotency_key,
                create_submission=create_submission,
                submission_kind="text_booklet",
                submission_filename=payload["file_name"],
                create_study_pack=create_study_pack,
                study_pack_source_type="text",
                job_id=assigned_job_id,
                on_duplicate=on_duplicate,
            )
        except BaseException:
            if written_path is not None:
                written_path.unlink(missing_ok=True)
            raise
        if result.deduplicated and written_path is not None:
            written_path.unlink(missing_ok=True)
        return result

    async def submit_media_job(
        self,
        *,
        user_id: int,
        file_name: str,
        storage_path: str | None = None,
        source_ref: dict[str, Any] | None = None,
        mime_type: str = "",
        file_size: int = 0,
        duration_seconds: int = 0,
        media_type: str = "audio",
        title: str = "",
        language: str = "auto",
        note_mode: str = "",
        generate_booklet: bool = True,
        content_hash: str = "",
        source: str = "web",
        priority: int = PRIORITY_NORMAL,
        max_attempts: int | None = None,
        idempotency_key: str | None = None,
        create_submission: bool = True,
        create_study_pack: bool = False,
        on_duplicate: str = "return",
    ) -> EnqueueResult:
        payload: dict[str, Any] = {
            "file_name": file_name,
            "mime_type": mime_type,
            "file_size": file_size,
            "duration_seconds": duration_seconds,
            "media_type": media_type,
            "title": title,
            "language": language,
            "note_mode": note_mode,
            "generate_booklet": generate_booklet,
            "content_hash": content_hash,
        }
        if storage_path is not None:
            payload["storage_path"] = storage_path
        if source_ref is not None:
            payload["source_ref"] = source_ref
        return await self.submit_job(
            user_id=user_id,
            job_type=JOB_TYPE_MEDIA_TRANSCRIPTION,
            payload=payload,
            source=source,
            priority=priority,
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
            create_submission=create_submission,
            submission_kind=media_type,
            submission_filename=file_name,
            create_study_pack=create_study_pack,
            study_pack_source_type=media_type,
            on_duplicate=on_duplicate,
        )

    async def submit_presentation_job(
        self,
        *,
        user_id: int,
        file_name: str,
        storage_path: str | None = None,
        source_ref: dict[str, Any] | None = None,
        mime_type: str = "",
        file_size: int = 0,
        slide_count: int = 0,
        title: str = "",
        source_type: str = "slides",
        note_mode: str = "",
        content_hash: str = "",
        source: str = "web",
        priority: int = PRIORITY_NORMAL,
        max_attempts: int | None = None,
        idempotency_key: str | None = None,
        create_submission: bool = True,
        create_study_pack: bool = False,
        on_duplicate: str = "return",
    ) -> EnqueueResult:
        payload: dict[str, Any] = {
            "file_name": file_name,
            "mime_type": mime_type,
            "file_size": file_size,
            "slide_count": slide_count,
            "title": title,
            "source_type": source_type,
            "note_mode": note_mode,
            "content_hash": content_hash,
        }
        if storage_path is not None:
            payload["storage_path"] = storage_path
        if source_ref is not None:
            payload["source_ref"] = source_ref
        return await self.submit_job(
            user_id=user_id,
            job_type=JOB_TYPE_PRESENTATION_BOOKLET,
            payload=payload,
            source=source,
            priority=priority,
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
            create_submission=create_submission,
            submission_kind="presentation",
            submission_filename=file_name,
            create_study_pack=create_study_pack,
            study_pack_source_type=source_type,
            on_duplicate=on_duplicate,
        )

    async def submit_document_job(
        self,
        *,
        user_id: int,
        file_name: str,
        document_id: int | None = None,
        storage_path: str | None = None,
        source_ref: dict[str, Any] | None = None,
        mime_type: str = "",
        file_size: int = 0,
        page_count: int = 0,
        title: str = "",
        content_hash: str = "",
        source: str = "web",
        priority: int = PRIORITY_NORMAL,
        max_attempts: int | None = None,
        idempotency_key: str | None = None,
        create_submission: bool = True,
        create_study_pack: bool = False,
        on_duplicate: str = "return",
    ) -> EnqueueResult:
        payload: dict[str, Any] = {
            "file_name": file_name,
            "mime_type": mime_type,
            "file_size": file_size,
            "page_count": page_count,
            "title": title,
            "content_hash": content_hash,
        }
        if document_id is not None:
            payload["document_id"] = document_id
        if storage_path is not None:
            payload["storage_path"] = storage_path
        if source_ref is not None:
            payload["source_ref"] = source_ref
        return await self.submit_job(
            user_id=user_id,
            job_type=JOB_TYPE_DOCUMENT_BOOKLET,
            payload=payload,
            source=source,
            priority=priority,
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
            create_submission=create_submission,
            submission_kind="document",
            submission_filename=file_name,
            create_study_pack=create_study_pack,
            study_pack_source_type="document",
            on_duplicate=on_duplicate,
        )

    async def retry_text_booklet(self, job_id: str, *, user_id: int) -> EnqueueResult:
        """A manual retry is a fresh admission, never a reset of ledger history.

        One successor per failed job; concurrent/replayed retries deduplicate.
        Permanent input/quality/auth failures and cancelled jobs are ineligible.
        """
        from .db_jobs import JobNotFoundError

        job = await self._db.jobs.get(job_id, user_id=user_id)
        if job is None:
            raise JobNotFoundError(job_id)
        if not can_retry_booklet(job):
            raise InvalidJobPayloadError("job_not_retryable")
        return await self.submit_job(
            user_id=user_id, job_type=JOB_TYPE_TEXT_BOOKLET,
            payload=job.payload, source="web", create_submission=True,
            submission_kind="text_booklet",
            submission_filename=job.payload.get("file_name"),
            idempotency_key=f"retry:{job.job_id}",
        )

    async def get_job(
        self, job_id: str, *, user_id: int | None = None
    ) -> JobRecord | None:
        return await self._db.jobs.get(job_id, user_id=user_id)

    async def list_user_jobs(
        self,
        user_id: int,
        *,
        statuses: Collection[str] | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> list[JobRecord]:
        return await self._db.jobs.list_for_user(
            user_id, statuses=statuses, limit=limit, offset=offset
        )

    async def cancel_job(
        self,
        job_id: str,
        *,
        user_id: int | None = None,
        reason_code: str = "cancelled_by_user",
    ) -> JobRecord:
        # Cancellation is a terminal outcome: the linked submission is closed
        # and its reservation released in the same transaction, so a cancelled
        # job can never keep credits locked.
        return await self._db.jobs.cancel(
            job_id,
            user_id=user_id,
            reason_code=reason_code,
            close_submission=True,
        )

    async def queue_stats(self) -> dict[str, Any]:
        return await self._db.jobs.queue_stats()
