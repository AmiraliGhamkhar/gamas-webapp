"""SQLite persistence facade for Gamas v3 (SRP, ISP, DIP).

Architecture:

* :mod:`gamas.db_core` — WAL connection, read-only secondary handle,
  ``BEGIN IMMEDIATE`` write lock, numbered additive migrations, and permissions.
* :mod:`gamas.db_users` — ``UsersRepository``: accounts, identity, bans, free tries.
* :mod:`gamas.db_library` — ``LibraryRepository``: submissions, transcripts, library.
* :mod:`gamas.db_documents` — ``DocumentsRepository``: owner-scoped document cache.
* :mod:`gamas.db_learning` — ``LearningRepository``: quizzes.
* :mod:`gamas.db_billing` — ``BillingRepository``: append-only ledger, FIFO lots, holds.
* :mod:`gamas.db_payments` — ``PaymentsRepository``: tariff catalog and receipts.
* :mod:`gamas.db_support` — ``SupportRepository``: tickets and state transitions.
* :mod:`gamas.db_reporting` — ``ReportingRepository``: admin reporting and audit.
* :mod:`gamas.db_referrals` — ``ReferralsRepository``: attribution and rewards.

Composition strategy
--------------------

Each domain is an independent class that receives the shared :class:`DatabaseCore`
(connection, ``BEGIN IMMEDIATE`` transaction, write lock, clock) plus the sibling
repositories it calls, and stores them explicitly. :class:`Database` is a thin
compatibility facade: every method below has the same signature as the
pre-Phase-5 mixin method it replaces and simply delegates, so no call site had
to change.

Three seams need care, because the old code relied on the *composed* object
rather than on delegation:

* ``_flush_balance_dirty_locked`` must run inside the transaction that
  ``DatabaseCore._transaction`` owns. :class:`Database` overrides it to forward
  to the billing slice while that slice is mid-write, which reproduces the old
  ``self._flush_balance_dirty_locked`` lookup exactly.
* ``_balances_ready`` is toggled by ``connect()``/``close()`` on the core, so
  the billing slice reads it from the core rather than caching a copy.
* ``connect()`` calls ``_backfill_*``/``_check_user_balances``/
  ``user_reference_integrity`` on ``self``; those moved out of the core's MRO,
  so the facade overrides them to route to the slices that now own the bodies.

Callers needing a narrow persistence contract (ISP) can depend on the protocol
slices exposed by :attr:`Database.users`, :attr:`Database.billing`,
:attr:`Database.payments`, :attr:`Database.support`, :attr:`Database.library`,
:attr:`Database.documents`, :attr:`Database.learning`, and
:attr:`Database.reporting` (typed in :mod:`gamas.protocols`).
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Collection, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

import aiosqlite

from .db_billing import BillingRepository
from .db_blog import BlogRepository
from .db_core import (
    ADD_COLUMN_RE,
    APPLICATION_TABLES,
    MIGRATIONS_DIR,
    TERMINAL_SUBMISSION_STATUSES,
    DatabaseCore,
    InsufficientBalanceError,
    OpenPaymentError,
    PaymentSnapshotError,
    SubmissionRow,
    TicketStateError,
    TooManyActiveJobsError,
    UserBannedError,
    UserRow,
    _rows,
    iso,
    utc_now,
)
from .db_documents import DocumentsRepository
from .db_explore import ExploreRepository
from .db_jobs import (
    DuplicateJobError,
    EnqueueResult,
    InvalidJobPayloadError,
    InvalidJobTransitionError,
    JobNotFoundError,
    JobQueueError,
    JobRecord,
    JobRepository,
    LeaseLostError,
    QueueCapacityError,
    QueueFullError,
    UserJobLimitError,
)
from .db_learning import LearningRepository
from .db_library import LibraryRepository
from .db_payments import PaymentsRepository
from .db_referrals import ReferralsRepository
from .db_reporting import ReportingRepository
from .db_rewards import RewardRepository
from .db_review import ReviewRepository
from .db_editor import EditorRepository
from .db_editor_exports import ExportRepository
from .db_study_packs import StudyPackRepository
from .db_support import SupportRepository
from .db_users import UsersRepository
from .protocols import (
    BillingStoreProtocol,
    DocumentStoreProtocol,
    LearningStoreProtocol,
    LibraryStoreProtocol,
    PaymentStoreProtocol,
    ReportingStoreProtocol,
    SupportStoreProtocol,
    UserStoreProtocol,
)

logger = logging.getLogger(__name__)


class Database(DatabaseCore):
    """Compatibility facade: one object, every domain, unchanged signatures."""

    # ==================== referrals slice ====================
    async def _credit_referral_for_payment(self, referred_user_id: int, payment_id: int) -> bool:
        """Apply the one first-approved-payment decision in the caller's txn."""
        return await self._referrals._credit_referral_for_payment(referred_user_id, payment_id)

    async def _grant_referral(self,
        referrer_id: int,
        referred_user_id: int,
        *,
        kind: str,
        payment_id: int,
        seconds: int) -> bool:
        """Insert one reward and its ledger credit; caller owns the transaction."""
        return await self._referrals._grant_referral(referrer_id, referred_user_id, kind=kind, payment_id=payment_id, seconds=seconds)

    async def attribute_referral(self, referred_user_id: int, code: str) -> tuple[str, int]:
        """Attribute a first start to *code*; return ``(status, seconds)``."""
        return await self._referrals.attribute_referral(referred_user_id, code)

    async def ensure_referral_code(self, user_id: int) -> str:
        """Return the user's stable invite code, creating it once."""
        return await self._referrals.ensure_referral_code(user_id)

    async def referral_summary(self, user_id: int) -> dict[str, int]:
        """Invited users and reward seconds for one referrer."""
        return await self._referrals.referral_summary(user_id)

    async def referral_totals(self) -> dict[str, int]:
        """Total rewarded invites and seconds across the bot."""
        return await self._referrals.referral_totals()

    async def top_referrers(self, limit: int = 10) -> list[dict[str, Any]]:
        """Read-only top-inviters summary for the administrator referral report."""
        return await self._referrals.top_referrers(limit)


    # ==================== library slice ====================
    @staticmethod
    def _category_kinds(category: str) -> tuple[str, ...]:
        """Delegate to the library slice."""
        return LibraryRepository._category_kinds(category)

    async def _library_columns(self) -> set[str]:
        """Delegate to the library slice."""
        return await self._library._library_columns()

    async def artifact(self, submission_id: int, kind: str) -> dict[str, Any] | None:
        """Delegate to the library slice."""
        return await self._library.artifact(submission_id, kind)

    async def artifact_kinds(self, submission_id: int) -> set[str]:
        """The available kinds across lightweight and persisted file registries."""
        return await self._library.artifact_kinds(submission_id)

    async def artifact_list(self, submission_id: int) -> list[dict[str, Any]]:
        """All lightweight artifact registrations for one submission."""
        return await self._library.artifact_list(submission_id)

    async def artifact_upsert(self,
        submission_id: int,
        user_id: int,
        kind: str,
        *,
        reference: str = '',
        payload: str | None = None,
        available: bool = True) -> None:
        """Register one independently downloadable artifact of a submission."""
        return await self._library.artifact_upsert(submission_id, user_id, kind, reference=reference, payload=payload, available=available)

    async def binary_artifact(self,
        submission_id: int,
        user_id: int,
        kind: str) -> dict[str, Any] | None:
        """Return one owner's persisted booklet artifact, never another user's."""
        return await self._library.binary_artifact(submission_id, user_id, kind)

    async def binary_artifact_delivery_finished(self,
        submission_id: int,
        user_id: int,
        kind: str,
        *,
        succeeded: bool,
        error_kind: str | None = None) -> bool:
        """Finish one outstanding attempt; a crash leaves it visibly unresolved."""
        return await self._library.binary_artifact_delivery_finished(submission_id, user_id, kind, succeeded=succeeded, error_kind=error_kind)

    async def binary_artifact_delivery_started(self,
        submission_id: int,
        user_id: int,
        kind: str) -> bool:
        """Durably record a user-initiated attempt to fetch a stored file."""
        return await self._library.binary_artifact_delivery_started(submission_id, user_id, kind)

    async def binary_artifact_kinds(self,
        submission_id: int,
        user_id: int | None = None) -> set[str]:
        """Available persisted binary kinds (PDF, DOCX, HTML), optionally owner-scoped."""
        return await self._library.binary_artifact_kinds(submission_id, user_id)

    async def binary_artifact_meta(self,
        submission_id: int,
        user_id: int,
        kind: str) -> dict[str, Any] | None:
        """Describe one persisted artifact without loading its bytes."""
        return await self._library.binary_artifact_meta(submission_id, user_id, kind)

    async def binary_artifact_upsert(self,
        submission_id: int,
        user_id: int,
        kind: str,
        *,
        filename: str,
        content_type: str,
        content: bytes,
        revision_id: int | None = None) -> None:
        """Persist a generated PDF/DOCX/HTML so callbacks never render it again."""
        return await self._library.binary_artifact_upsert(submission_id, user_id, kind, filename=filename, content_type=content_type, content=content, revision_id=revision_id)

    async def create_submission(self,
        user_id: int,
        kind: str,
        filename: str | None,
        *,
        active_limit: int | None = None) -> int:
        """Delegate to the library slice."""
        return await self._library.create_submission(user_id, kind, filename, active_limit=active_limit)

    async def expire_transcriptions(self, *, older_than_days: int, batch: int = 200) -> int:
        """Delegate to the library slice."""
        return await self._library.expire_transcriptions(older_than_days=older_than_days, batch=batch)

    async def library_add(self,
        user_id: int,
        kind: str,
        chat_id: int,
        message_id: int,
        submission_id: int | None = None,
        *,
        title: str = '',
        delivered: bool = True,
        artifact_kind: str = '',
        content_text: str | None = None) -> int:
        """Delegate to the library slice."""
        return await self._library.library_add(user_id, kind, chat_id, message_id, submission_id, title=title, delivered=delivered, artifact_kind=artifact_kind, content_text=content_text)

    async def library_category_counts(self, user_id: int) -> dict[str, int]:
        """Return delivered file counts grouped by user-facing library category."""
        return await self._library.library_category_counts(user_id)

    async def library_count(self, user_id: int) -> int:
        """Delegate to the library slice."""
        return await self._library.library_count(user_id)

    async def library_count_category(self, user_id: int, category: str) -> int:
        """Delegate to the library slice."""
        return await self._library.library_count_category(user_id, category)

    async def library_count_kind(self, user_id: int, kind: str) -> int:
        """Delegate to the library slice."""
        return await self._library.library_count_kind(user_id, kind)

    async def library_delete(self, user_id: int, item_id: int) -> bool:
        """Remove a delivered file from the user's library (cascades its stored blob)."""
        return await self._library.library_delete(user_id, item_id)

    async def library_file_blob(self, user_id: int, item_id: int) -> dict[str, Any] | None:
        """Return one owner's persisted library file blob, never another user's."""
        return await self._library.library_file_blob(user_id, item_id)

    async def library_item(self, user_id: int, item_id: int) -> dict[str, Any] | None:
        """Delegate to the library slice."""
        return await self._library.library_item(user_id, item_id)

    async def library_item_detail(self, user_id: int, item_id: int) -> dict[str, Any] | None:
        """Delegate to the library slice."""
        return await self._library.library_item_detail(user_id, item_id)

    async def library_list(self,
        user_id: int,
        limit: int = 6,
        offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the library slice."""
        return await self._library.library_list(user_id, limit, offset)

    async def library_list_category(self,
        user_id: int,
        category: str,
        *,
        limit: int = 6,
        offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the library slice."""
        return await self._library.library_list_category(user_id, category, limit=limit, offset=offset)

    async def library_list_kind(self,
        user_id: int,
        kind: str,
        *,
        limit: int = 6,
        offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the library slice."""
        return await self._library.library_list_kind(user_id, kind, limit=limit, offset=offset)

    async def library_mark_available(self, item_id: int) -> None:
        """Delegate to the library slice."""
        return await self._library.library_mark_available(item_id)

    async def library_mark_unavailable(self, item_id: int) -> bool:
        """Delegate to the library slice."""
        return await self._library.library_mark_unavailable(item_id)

    async def library_prune(self,
        user_id: int,
        keep: int,
        *,
        protected_item_ids: Collection[int] = ()) -> int:
        """Drop the oldest delivered files beyond ``keep`` for one user."""
        return await self._library.library_prune(user_id, keep, protected_item_ids=protected_item_ids)

    async def library_record_delivered_file(self,
        user_id: int,
        kind: str,
        *,
        title: str,
        chat_id: int,
        message_id: int,
        submission_id: int | None = None,
        artifact_kind: str = '',
        content_text: str | None = None,
        filename: str = '',
        content_type: str = '',
        content: bytes | None = None) -> int:
        """Persist one bot-delivered file into the user's library (and optional blob)."""
        return await self._library.library_record_delivered_file(user_id, kind, title=title, chat_id=chat_id, message_id=message_id, submission_id=submission_id, artifact_kind=artifact_kind, content_text=content_text, filename=filename, content_type=content_type, content=content)

    async def library_set_content(self, item_id: int, content_text: str) -> None:
        """Delegate to the library slice."""
        return await self._library.library_set_content(item_id, content_text)

    async def library_set_structured(self, item_id: int, structured_json: str) -> None:
        """Store the canonical structured payload of one booklet item."""
        return await self._library.library_set_structured(item_id, structured_json)

    async def library_source_booklets(self,
        user_id: int,
        *,
        limit: int = 6,
        offset: int = 0) -> list[dict[str, Any]]:
        """Delivered booklets that carry cached text for quiz generation."""
        return await self._library.library_source_booklets(user_id, limit=limit, offset=offset)

    async def library_source_booklets_count(self, user_id: int) -> int:
        """Delegate to the library slice."""
        return await self._library.library_source_booklets_count(user_id)

    async def library_submission_source_item(self,
        user_id: int,
        submission_id: int) -> dict[str, Any] | None:
        """Return an internal/existing booklet source record for one submission."""
        return await self._library.library_submission_source_item(user_id, submission_id)

    async def library_submission_source_text(self, user_id: int, submission_id: int) -> str | None:
        """Return cached booklet text for a submission regardless of delivered flag."""
        return await self._library.library_submission_source_text(user_id, submission_id)

    async def save_transcription(self,
        submission_id: int,
        engine: str,
        text: str,
        notes_json: str,
        *,
        speaker_turns_json: str | None = None,
        diarization_attempted: bool = False,
        overlap_count: int = 0) -> None:
        """Persist the transcript and, when available, its anonymous turns."""
        return await self._library.save_transcription(submission_id, engine, text, notes_json, speaker_turns_json=speaker_turns_json, diarization_attempted=diarization_attempted, overlap_count=overlap_count)

    async def set_speaker_name(self,
        submission_id: int,
        speaker_label: str,
        custom_name: str,
        *,
        role: str | None = None) -> None:
        """Map one stable speaker label to the name (and role) its owner chose."""
        return await self._library.set_speaker_name(submission_id, speaker_label, custom_name, role=role)

    async def set_submission_status(self,
        submission_id: int,
        status: str,
        *,
        error: str | None = None,
        duration_seconds: float | None = None,
        error_kind: str | None = None) -> None:
        """Delegate to the library slice."""
        return await self._library.set_submission_status(submission_id, status, error=error, duration_seconds=duration_seconds, error_kind=error_kind)

    async def speaker_names(self, submission_id: int) -> dict[str, str]:
        """Delegate to the library slice."""
        return await self._library.speaker_names(submission_id)

    async def submission(self, submission_id: int) -> SubmissionRow | None:
        """Delegate to the library slice."""
        return await self._library.submission(submission_id)

    async def transcription(self, submission_id: int) -> dict[str, Any] | None:
        """Delegate to the library slice."""
        return await self._library.transcription(submission_id)

    async def user_submission_count(self, user_id: int) -> int:
        """Delegate to the library slice."""
        return await self._library.user_submission_count(user_id)

    async def user_submissions(self,
        user_id: int,
        limit: int = 20,
        offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the library slice."""
        return await self._library.user_submissions(user_id, limit, offset)


    # ==================== documents slice ====================
    async def document_add(self,
        user_id: int,
        *,
        file_msg_ref: str,
        title: str,
        source_type: str,
        page_count: int,
        sha256: str,
        text: str,
        chunks_json: str,
        library_item_id: int | None = None) -> tuple[int, bool]:
        """Delegate to the documents slice."""
        return await self._documents.document_add(user_id, file_msg_ref=file_msg_ref, title=title, source_type=source_type, page_count=page_count, sha256=sha256, text=text, chunks_json=chunks_json, library_item_id=library_item_id)

    async def document_by_hash(self, user_id: int, sha256: str) -> dict[str, Any] | None:
        """Delegate to the documents slice."""
        return await self._documents.document_by_hash(user_id, sha256)

    async def document_by_library_item(self, user_id: int, item_id: int) -> dict[str, Any] | None:
        """Delegate to the documents slice."""
        return await self._documents.document_by_library_item(user_id, item_id)

    async def document_count(self, user_id: int) -> int:
        """Delegate to the documents slice."""
        return await self._documents.document_count(user_id)

    async def document_ensure_library_item(self,
        user_id: int,
        document_id: int,
        content_text: str,
        *,
        title: str | None = None) -> int:
        """Delegate to the documents slice."""
        return await self._documents.document_ensure_library_item(user_id, document_id, content_text, title=title)

    async def document_get(self, user_id: int, document_id: int) -> dict[str, Any] | None:
        """Delegate to the documents slice."""
        return await self._documents.document_get(user_id, document_id)

    async def document_meta(self, user_id: int, document_id: int) -> dict[str, Any] | None:
        """Return bounded screen metadata without materializing document bodies."""
        return await self._documents.document_meta(user_id, document_id)

    async def document_update_reference(self, user_id: int, document_id: int, ref: str) -> None:
        """Delegate to the documents slice."""
        return await self._documents.document_update_reference(user_id, document_id, ref)

    async def documents_list(self,
        user_id: int,
        limit: int = 6,
        offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the documents slice."""
        return await self._documents.documents_list(user_id, limit, offset)


    # ==================== learning slice ====================
    async def _pack_id_for_item_locked(self, user_id: int, item_id: int) -> int | None:
        """Resolve the Study Pack of a quiz source inside the current transaction."""
        return await self._learning._pack_id_for_item_locked(user_id, item_id)

    async def quiz_admission(self,
        user_id: int,
        *,
        max_active_hours: int,
        max_sessions_per_hour: int) -> str | None:
        """Delegate to the learning slice."""
        return await self._learning.quiz_admission(user_id, max_active_hours=max_active_hours, max_sessions_per_hour=max_sessions_per_hour)

    async def quiz_create_session(self,
        user_id: int,
        item_id: int,
        questions: list[dict[str,
        Any]],
        *,
        status: str = 'active',
        free_claim_id: str | None = None,
        paid_charge_id: str | None = None,
        refund_seconds_value: int = 0) -> int:
        """Delegate to the learning slice."""
        return await self._learning.quiz_create_session(user_id, item_id, questions, status=status, free_claim_id=free_claim_id, paid_charge_id=paid_charge_id, refund_seconds_value=refund_seconds_value)

    async def quiz_current_question(self, session_id: int) -> dict[str, Any] | None:
        """Delegate to the learning slice."""
        return await self._learning.quiz_current_question(session_id)

    async def quiz_finish(self, session_id: int, status: str) -> None:
        """Delegate to the learning slice."""
        return await self._learning.quiz_finish(session_id, status)

    async def quiz_get_session(self, session_id: int, user_id: int) -> dict[str, Any] | None:
        """Delegate to the learning slice."""
        return await self._learning.quiz_get_session(session_id, user_id)

    async def quiz_record_answer(self,
        session_id: int,
        question_id: int,
        chosen_index: int) -> dict[str, Any]:
        """Delegate to the learning slice."""
        return await self._learning.quiz_record_answer(session_id, question_id, chosen_index)


    # ==================== payments slice ====================
    async def _expire_stale_gateway_orders_tx(self,
        now_dt: datetime,
        *,
        user_id: int | None = None) -> int:
        """Mark expired unpaid gateway orders as ``expired`` inside a write transaction."""
        return await self._payments._expire_stale_gateway_orders_tx(now_dt, user_id=user_id)

    async def all_payments(self,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None) -> list[dict[str, Any]]:
        """Delegate to the payments slice."""
        return await self._payments.all_payments(limit, offset, status)

    async def attach_gateway_session(self,
        payment_id: int,
        *,
        provider: str,
        authority: str,
        fee_rial: int | None = None) -> dict[str, Any]:
        """Persist the gateway's session authority and move ``pending`` -> ``processing``."""
        return await self._payments.attach_gateway_session(payment_id, provider=provider, authority=authority, fee_rial=fee_rial)

    async def awaiting_payments(self) -> list[dict[str, Any]]:
        """Delegate to the payments slice."""
        return await self._payments.awaiting_payments()

    async def cancel_gateway_payment(self, payment_id: int, user_id: int) -> bool:
        """Allow the owner to cancel an unverified ``pending`` or ``processing`` web order."""
        return await self._payments.cancel_gateway_payment(payment_id, user_id)

    async def cancel_payment(self, payment_id: int, user_id: int) -> bool:
        """Delegate to the payments slice."""
        return await self._payments.cancel_payment(payment_id, user_id)

    async def count_pending_review_payments(self) -> int:
        """Delegate to the payments slice."""
        return await self._payments.count_pending_review_payments()

    async def count_user_payments(self, user_id: int) -> int:
        """Delegate to the payments slice."""
        return await self._payments.count_user_payments(user_id)

    async def create_gateway_order(self,
        user_id: int,
        plan_code: str,
        *,
        provider: str,
        idempotency_key: str | None = None,
        ttl_minutes: int = 20) -> tuple[dict[str, Any], bool]:
        """Create or replay an authoritative ``gateway`` order before calling the provider."""
        return await self._payments.create_gateway_order(user_id, plan_code, provider=provider, idempotency_key=idempotency_key, ttl_minutes=ttl_minutes)

    async def create_card_order(self,
        user_id: int,
        plan_code: str,
        *,
        idempotency_key: str | None = None,
        resubmission_of: int | None = None) -> tuple[dict[str, Any], bool]:
        """Create or replay a web card-to-card order at the server's plan price."""
        return await self._payments.create_card_order(user_id, plan_code, idempotency_key=idempotency_key, resubmission_of=resubmission_of)

    async def create_payment(self, user_id: int, plan_code: str) -> int:
        """Delegate to the payments slice."""
        return await self._payments.create_payment(user_id, plan_code)

    async def current_plan(self, user_id: int) -> dict[str, Any] | None:
        """The user's current plan: the latest *approved* payment + its tariff."""
        return await self._payments.current_plan(user_id)

    async def expire_stale_gateway_payments(self, *, user_id: int | None = None) -> int:
        """Expire unpaid gateway sessions whose ``expires_at`` has passed."""
        return await self._payments.expire_stale_gateway_payments(user_id=user_id)

    async def fail_gateway_order_init(self,
        payment_id: int,
        *,
        reason: str,
        status_code: str | None = None) -> None:
        """Close a ``pending`` gateway order as ``failed`` when session request fails."""
        return await self._payments.fail_gateway_order_init(payment_id, reason=reason, status_code=status_code)

    async def forget_receipts(self, paths: tuple[str, ...] | list[str]) -> int:
        """Delegate to the payments slice."""
        return await self._payments.forget_receipts(paths)

    async def gateway_payment_by_authority(self,
        provider: str,
        authority: str) -> dict[str, Any] | None:
        """Delegate to the payments slice."""
        return await self._payments.gateway_payment_by_authority(provider, authority)

    async def gateway_payment_by_callback_token(self, callback_token: str) -> dict[str, Any] | None:
        """Delegate to the payments slice."""
        return await self._payments.gateway_payment_by_callback_token(callback_token)

    async def open_any_payment_for_user(self, user_id: int) -> dict[str, Any] | None:
        """Find any open manual or gateway order for ``user_id``."""
        return await self._payments.open_any_payment_for_user(user_id)

    async def open_awaiting_payment_for_user(self, user_id: int) -> dict[str, Any] | None:
        """Delegate to the payments slice."""
        return await self._payments.open_awaiting_payment_for_user(user_id)

    async def open_payment_for_user(self, user_id: int) -> dict[str, Any] | None:
        """Find an open manual order regardless of newer terminal history."""
        return await self._payments.open_payment_for_user(user_id)

    async def other_payment_with_receipt_hash(self,
        payment_id: int,
        receipt_hash: str) -> int | None:
        """Delegate to the payments slice."""
        return await self._payments.other_payment_with_receipt_hash(payment_id, receipt_hash)

    async def payment(self, payment_id: int) -> dict[str, Any] | None:
        """Delegate to the payments slice."""
        return await self._payments.payment(payment_id)

    async def payment_history(self, user_id: int, limit: int = 10) -> list[dict[str, Any]]:
        """Delegate to the payments slice."""
        return await self._payments.payment_history(user_id, limit)

    async def payment_history_paginated(self,
        user_id: int,
        limit: int = 10,
        offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the payments slice."""
        return await self._payments.payment_history_paginated(user_id, limit, offset)

    async def pending_payments(self) -> list[dict[str, Any]]:
        """Delegate to the payments slice."""
        return await self._payments.pending_payments()

    async def pending_review_payments(self,
        *,
        limit: int | None = None,
        offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the payments slice."""
        return await self._payments.pending_review_payments(limit=limit, offset=offset)

    async def plan(self, code: str) -> dict[str, Any] | None:
        """Delegate to the payments slice."""
        return await self._payments.plan(code)

    async def plans(self) -> list[dict[str, Any]]:
        """Delegate to the payments slice."""
        return await self._payments.plans()

    async def record_gateway_verification_outcome(self,
        payment_id: int,
        *,
        new_status: str,
        reason: str,
        status_code: str | None = None) -> dict[str, Any]:
        """Record a non-paid gateway verification result (``failed``, ``cancelled``, ``verification_failed``)."""
        return await self._payments.record_gateway_verification_outcome(payment_id, new_status=new_status, reason=reason, status_code=status_code)

    async def review_payment(self,
        payment_id: int,
        approved: bool,
        admin_id: int,
        *,
        reason: str = '') -> bool:
        """Delegate to the payments slice."""
        return await self._payments.review_payment(payment_id, approved, admin_id, reason=reason)

    async def submit_card_receipt(self,
        payment_id: int,
        user_id: int,
        *,
        receipt_path: str,
        receipt_hash: str,
        reference: str | None = None,
        card_last4: str | None = None,
        paid_at: str | None = None) -> dict[str, Any]:
        """Attach a stored receipt and move the owner's order into review."""
        return await self._payments.submit_card_receipt(payment_id, user_id, receipt_path=receipt_path, receipt_hash=receipt_hash, reference=reference, card_last4=card_last4, paid_at=paid_at)

    async def set_payment_receipt(self,
        payment_id: int,
        receipt_path: str,
        user_id: int | None = None,
        *,
        receipt_hash: str | None = None) -> bool:
        """Delegate to the payments slice."""
        return await self._payments.set_payment_receipt(payment_id, receipt_path, user_id, receipt_hash=receipt_hash)

    async def settle_gateway_payment_verified(self,
        payment_id: int,
        *,
        provider: str,
        authority: str,
        ref_id: str,
        expected_amount_rial: int,
        card_pan: str | None = None,
        card_hash: str | None = None,
        fee_rial: int | None = None,
        status_code: str = '100') -> tuple[dict[str, Any], bool]:
        """Atomically mark a verified gateway payment ``approved`` and issue ledger credits once."""
        return await self._payments.settle_gateway_payment_verified(payment_id, provider=provider, authority=authority, ref_id=ref_id, expected_amount_rial=expected_amount_rial, card_pan=card_pan, card_hash=card_hash, fee_rial=fee_rial, status_code=status_code)

    async def sync_plans(self, catalog: list[dict[str, Any]], *, full_sync: bool = False) -> None:
        """Upsert standard plans; only a full catalog sync retires omissions."""
        return await self._payments.sync_plans(catalog, full_sync=full_sync)

    async def user_payment(self, user_id: int, payment_id: int) -> dict[str, Any] | None:
        """Delegate to the payments slice."""
        return await self._payments.user_payment(user_id, payment_id)


    # ==================== support slice ====================
    @staticmethod
    def _ticket_public_id(seq_id: int) -> str:
        """Delegate to the support slice."""
        return SupportRepository._ticket_public_id(seq_id)

    @classmethod
    def _transition(cls, event: str, current: str | None) -> str:
        """Delegate to the support slice."""
        return SupportRepository._transition(event, current)

    async def add_ticket_message(self,
        ticket_id: int,
        sender_id: int,
        sender_role: str,
        message_text: str) -> dict[str, Any]:
        """Delegate to the support slice."""
        return await self._support.add_ticket_message(ticket_id, sender_id, sender_role, message_text)

    async def close_ticket(self, ticket_id: int, actor_id: int, *, admin: bool) -> bool:
        """Delegate to the support slice."""
        return await self._support.close_ticket(ticket_id, actor_id, admin=admin)

    async def count_ticket_messages(self, ticket_id: int) -> int:
        """Delegate to the support slice."""
        return await self._support.count_ticket_messages(ticket_id)

    async def count_tickets_by_status(self) -> dict[str, int]:
        """Delegate to the support slice."""
        return await self._support.count_tickets_by_status()

    async def create_ticket(self,
        user_id: int,
        category: str,
        subject: str,
        *,
        initial_message: str | None = None,
        max_open_tickets: int = 3,
        cooldown_seconds: int = 600) -> dict[str, Any]:
        """Delegate to the support slice."""
        return await self._support.create_ticket(user_id, category, subject, initial_message=initial_message, max_open_tickets=max_open_tickets, cooldown_seconds=cooldown_seconds)

    async def get_ticket(self, ticket_id: int) -> dict[str, Any] | None:
        """Delegate to the support slice."""
        return await self._support.get_ticket(ticket_id)

    async def list_tickets(self,
        *,
        view: str = 'active',
        category: str | None = None,
        limit: int = 10,
        offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the support slice."""
        return await self._support.list_tickets(view=view, category=category, limit=limit, offset=offset)

    async def list_user_tickets(self,
        user_id: int,
        limit: int = 10,
        offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the support slice."""
        return await self._support.list_user_tickets(user_id, limit, offset)

    async def reopen_ticket(self, ticket_id: int, actor_id: int, *, admin: bool) -> bool:
        """Delegate to the support slice."""
        return await self._support.reopen_ticket(ticket_id, actor_id, admin=admin)

    async def ticket_messages(self,
        ticket_id: int,
        *,
        limit: int = 6,
        offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the support slice."""
        return await self._support.ticket_messages(ticket_id, limit=limit, offset=offset)


    # ==================== reporting slice ====================
    @staticmethod
    def _period_clause(period_start: str | None,
        column: str = 'created_at') -> tuple[str, tuple[Any, ...]]:
        """Delegate to the reporting slice."""
        return ReportingRepository._period_clause(period_start, column)

    async def _period_duration(self,
        expression: str,
        where: str,
        params: tuple[Any,
        ...]) -> dict[str, float | int | None]:
        """Delegate to the reporting slice."""
        return await self._reporting._period_duration(expression, where, params)

    async def admin_health(self,
        *,
        with_probe: bool = False,
        with_schema: bool = False) -> dict[str, Any]:
        """Delegate to the reporting slice."""
        return await self._reporting.admin_health(with_probe=with_probe, with_schema=with_schema)

    async def admin_report(self,
        *,
        period_start: str | None,
        now: datetime | None = None,
        expiring_within_days: int = 7,
        with_timings: bool = True) -> dict[str, Any]:
        """Delegate to the reporting slice."""
        return await self._reporting.admin_report(period_start=period_start, now=now, expiring_within_days=expiring_within_days, with_timings=with_timings)

    async def admin_stt_engines(self, *, period_start: str | None) -> list[dict[str, Any]]:
        """Delegate to the reporting slice."""
        return await self._reporting.admin_stt_engines(period_start=period_start)

    async def assert_user_reference_integrity(self) -> None:
        """Delegate to the reporting slice."""
        return await self._reporting.assert_user_reference_integrity()

    async def audit(self,
        admin_id: int,
        action: str,
        detail: str,
        subject_user: int | None = None) -> None:
        """Delegate to the reporting slice."""
        return await self._reporting.audit(admin_id, action, detail, subject_user)

    async def expire_retained_data(self, kind: str, days: int, *, batch: int = 500) -> int:
        """Delete one bounded batch; active artifacts and live document mirrors survive."""
        return await self._reporting.expire_retained_data(kind, days, batch=batch)

    async def load_runtime_metrics(self) -> dict[str, int]:
        """Cumulative counters flushed by earlier runs (best-effort)."""
        return await self._reporting.load_runtime_metrics()

    async def maintenance(self, *, optimize: bool = False) -> None:
        """Checkpoint/optimize under the writer lock (SQLite forbids checkpoint in a transaction)."""
        return await self._reporting.maintenance(optimize=optimize)

    async def recent_audit(self, limit: int = 30, offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the reporting slice."""
        return await self._reporting.recent_audit(limit, offset)

    async def recover_interrupted(self) -> int:
        """Delegate to the reporting slice."""
        return await self._reporting.recover_interrupted()

    async def stats(self) -> dict[str, Any]:
        """Delegate to the reporting slice."""
        return await self._reporting.stats()

    async def store_runtime_metrics(self, totals: dict[str, int]) -> None:
        """Persist absolute cumulative counters; never increments in place."""
        return await self._reporting.store_runtime_metrics(totals)


    # ==================== users slice ====================
    async def _finalize_free_use_locked(self,
        user_id: int,
        kind: str,
        claim_id: str | None) -> None:
        """Delegate to the users slice."""
        return await self._users._finalize_free_use_locked(user_id, kind, claim_id)

    def _free_use_column(self, kind: str) -> str:
        """Delegate to the users slice."""
        return self._users._free_use_column(kind)

    async def activity_streak(self, user_id: int, *, days: int = 7) -> int:
        """How many of the last ``days`` days the user opened the bot."""
        return await self._users.activity_streak(user_id, days=days)

    async def blocked_users(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the users slice."""
        return await self._users.blocked_users(limit, offset)

    async def cleanup_expired_web_state(self, *, batch: int = 1000) -> int:
        """Delete expired/revoked web sessions and consumed/expired OTP records."""
        return await self._users.cleanup_expired_web_state(batch=batch)

    async def consume_free_use(self,
        user_id: int,
        kind: str,
        *,
        claim_id: str | None = None,
        require_limited: bool = False) -> bool:
        """Delegate to the users slice."""
        return await self._users.consume_free_use(user_id, kind, claim_id=claim_id, require_limited=require_limited)

    async def count_users(self) -> int:
        """Delegate to the users slice."""
        return await self._users.count_users()

    async def ensure_user(self,
        user_id: int,
        first_name: str | None = None,
        *,
        username: str | None = None,
        last_name: str | None = None) -> UserRow:
        """Upsert the user and refresh the identity fields we were given."""
        return await self._users.ensure_user(user_id, first_name, username=username, last_name=last_name)

    async def free_use_state(self, user_id: int) -> dict[str, bool]:
        """Delegate to the users slice."""
        return await self._users.free_use_state(user_id)

    async def identities_for(self, user_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
        """Delegate to the users slice."""
        return await self._users.identities_for(user_ids)

    async def is_banned(self, user_id: int) -> bool:
        """Delegate to the users slice."""
        return await self._users.is_banned(user_id)

    async def is_unlimited(self, user_id: int) -> bool:
        """Delegate to the users slice."""
        return await self._users.is_unlimited(user_id)

    async def list_users(self, limit: int = 200, offset: int = 0) -> list[dict[str, Any]]:
        """Delegate to the users slice."""
        return await self._users.list_users(limit, offset)

    async def recover_pending_free_uses(self) -> int:
        """Delegate to the users slice."""
        return await self._users.recover_pending_free_uses()

    async def refund_free_use(self,
        user_id: int,
        kind: str,
        *,
        claim_id: str | None = None) -> bool:
        """Delegate to the users slice."""
        return await self._users.refund_free_use(user_id, kind, claim_id=claim_id)

    async def reset_free_uses(self,
        user_id: int,
        *,
        admin_id: int,
        detail: str = 'free gift reset') -> None:
        """Delegate to the users slice."""
        return await self._users.reset_free_uses(user_id, admin_id=admin_id, detail=detail)

    async def search_users(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        """Delegate to the users slice."""
        return await self._users.search_users(query, limit)

    async def set_banned(self, user_id: int, banned: bool, *, admin_id: int | None = None) -> None:
        """Delegate to the users slice."""
        return await self._users.set_banned(user_id, banned, admin_id=admin_id)

    async def set_first_name(self, user_id: int, first_name: str) -> None:
        """Store the bounded display name for a user."""
        return await self._users.set_first_name(user_id, first_name)

    async def set_unlimited(self,
        user_id: int,
        enabled: bool,
        *,
        admin_id: int,
        reason: str = '') -> None:
        """Delegate to the users slice."""
        return await self._users.set_unlimited(user_id, enabled, admin_id=admin_id, reason=reason)

    async def unlimited_users(self) -> list[dict[str, Any]]:
        """Delegate to the users slice."""
        return await self._users.unlimited_users()

    async def update_identity(self,
        user_id: int,
        *,
        first_name: str | None = None,
        username: str | None = None,
        last_name: str | None = None) -> None:
        """Refresh the latest-known identity and stamp ``last_seen_at``."""
        return await self._users.update_identity(user_id, first_name=first_name, username=username, last_name=last_name)

    async def user_exists(self, user_id: int) -> bool:
        """Whether this application account has a persisted ownership row."""
        return await self._users.user_exists(user_id)

    async def user_identity(self, user_id: int) -> dict[str, Any] | None:
        """Delegate to the users slice."""
        return await self._users.user_identity(user_id)


    # ==================== billing slice ====================
    async def _add_credit_locked(self,
        user_id: int,
        seconds: int,
        *,
        note: str,
        validity_days: int | None = None) -> int:
        """Insert one credit lot inside the caller's transaction."""
        return await self._billing._add_credit_locked(user_id, seconds, note=note, validity_days=validity_days)

    async def _available_seconds_locked(self, user_id: int) -> int:
        """Delegate to the billing slice."""
        return await self._billing._available_seconds_locked(user_id)

    async def _credit_lots(self,
        user_id: int,
        at: str,
        before_id: int | None = None,
        *,
        conn: aiosqlite.Connection | None = None) -> list[sqlite3.Row]:
        """Delegate to the billing slice."""
        return await self._billing._credit_lots(user_id, at, before_id, conn=conn)

    async def _existing_refund_locked(self, user_id: int, debit_id: int) -> sqlite3.Row | None:
        """The already-committed refund of *debit_id*, if one exists."""
        return await self._billing._existing_refund_locked(user_id, debit_id)

    async def _finalize_learning_charge_locked(self,
        user_id: int,
        operation_id: str | None,
        refund_seconds_value: int = 0) -> None:
        """Delegate to the billing slice."""
        return await self._billing._finalize_learning_charge_locked(user_id, operation_id, refund_seconds_value)

    async def _link_job_billing_locked(self, submission_id: int, status: str, *, now: str) -> None:
        """Keep the owning durable job's billing state in step with the hold."""
        return await self._billing._link_job_billing_locked(submission_id, status, now=now)

    async def _refresh_balance_locked(self, user_id: int) -> int:
        """Recompute the cache from authoritative allocations inside the current write."""
        return await self._billing._refresh_balance_locked(user_id)

    async def _refund_debit_locked(self,
        user_id: int,
        debit_id: int,
        seconds: int,
        note: str,
        now: str) -> int:
        """Mint a refund backed by the original debit, inside a transaction."""
        return await self._billing._refund_debit_locked(user_id, debit_id, seconds, note, now)

    async def _reserve_locked(self, user_id: int, submission_id: int, seconds: int) -> str:
        """Reservation body shared by :meth:`reserve` and atomic admission."""
        return await self._billing._reserve_locked(user_id, submission_id, seconds)

    async def _settle_hold_locked(self, submission_id: int, measured_seconds: int, now: str) -> str:
        """Settlement body; returns ``settled``, ``unlimited`` or ``none``."""
        return await self._billing._settle_hold_locked(submission_id, measured_seconds, now)

    async def _write_job_reservation_locked(self, job_id: str, seconds: int, *, now: str) -> None:
        """Stamp the reservation on a job row inside the caller's transaction."""
        return await self._billing._write_job_reservation_locked(job_id, seconds, now=now)

    async def active_credit_expiry(self, user_id: int) -> str | None:
        """Earliest unpaid-out credit lot expiry for ``user_id`` (or None)."""
        return await self._billing.active_credit_expiry(user_id)

    async def add_credit(self,
        user_id: int,
        seconds: int,
        *,
        note: str,
        validity_days: int | None = None,
        admin_id: int | None = None) -> None:
        """Delegate to the billing slice."""
        return await self._billing.add_credit(user_id, seconds, note=note, validity_days=validity_days, admin_id=admin_id)

    async def admin_financial_events(self,
        *,
        where: str = '1 = 1',
        params: tuple[Any,
        ...] = (),
        limit: int = 50,
        offset: int = 0) -> list[dict[str, Any]]:
        """Administrative projection across users (authorization upstream)."""
        return await self._billing.admin_financial_events(where=where, params=params, limit=limit, offset=offset)

    async def available_seconds(self, user_id: int) -> int:
        """Delegate to the billing slice."""
        return await self._billing.available_seconds(user_id)

    async def ensure_reservation(self,
        user_id: int,
        submission_id: int,
        seconds: int,
        *,
        allow_failed: bool = False) -> str:
        """Reserve *seconds* for a submission, topping up an open hold if needed."""
        return await self._billing.ensure_reservation(user_id, submission_id, seconds, allow_failed=allow_failed)

    async def ensure_submission_hold(self, user_id: int, submission_id: int, seconds: int) -> str:
        """Idempotently ensure one active/settled hold exists for *submission_id*."""
        return await self._billing.ensure_submission_hold(user_id, submission_id, seconds)

    async def financial_events(self,
        user_id: int,
        *,
        limit: int = 100,
        offset: int = 0) -> list[dict[str, Any]]:
        """Owner-scoped audit projection of every credit movement."""
        return await self._billing.financial_events(user_id, limit=limit, offset=offset)

    async def grant_free_plan_once(self, user_id: int, seconds: int) -> bool:
        """Delegate to the billing slice."""
        return await self._billing.grant_free_plan_once(user_id, seconds)

    async def reconcile_orphaned_reservations(self, *, limit: int = 200) -> int:
        """Release reservations whose owning job can never settle them."""
        return await self._billing.reconcile_orphaned_reservations(limit=limit)

    async def recover_pending_learning_charges(self) -> int:
        """Delegate to the billing slice."""
        return await self._billing.recover_pending_learning_charges()

    async def refund_learning_charge(self, user_id: int, operation_id: str) -> bool:
        """Delegate to the billing slice."""
        return await self._billing.refund_learning_charge(user_id, operation_id)

    async def refund_seconds(self,
        user_id: int,
        seconds: int,
        note: str,
        *,
        debit_id: int | None = None) -> int | None:
        """Refund a previous debit, exactly once."""
        return await self._billing.refund_seconds(user_id, seconds, note, debit_id=debit_id)

    async def release_hold(self, submission_id: int, reason: str) -> bool:
        """Release an open reservation without charging it (exactly once)."""
        return await self._billing.release_hold(submission_id, reason)

    async def reserve(self, user_id: int, submission_id: int, seconds: int) -> None:
        """Reserve *seconds* for *submission_id*."""
        return await self._billing.reserve(user_id, submission_id, seconds)

    async def reserve_for_job(self,
        *,
        job_id: str,
        submission_id: int,
        user_id: int,
        seconds: int) -> str:
        """Reserve a job's price and stamp the reservation onto the job row."""
        return await self._billing.reserve_for_job(job_id=job_id, submission_id=submission_id, user_id=user_id, seconds=seconds)

    async def set_ledger_maintenance(self, allowed: bool, *, operator: str, reason: str) -> None:
        """Open/close the append-only guard around a deliberate maintenance task."""
        return await self._billing.set_ledger_maintenance(allowed, operator=operator, reason=reason)

    async def settle_hold(self, submission_id: int, measured_seconds: int) -> None:
        """Settle one open reservation into a measured debit, exactly once."""
        return await self._billing.settle_hold(submission_id, measured_seconds)

    async def settle_hold_for_job(self,
        submission_id: int,
        measured_seconds: int,
        *,
        job_id: str,
        worker_id: str,
        lease_token: str) -> str:
        """Atomically verify the worker's active lease and settle the job's hold."""
        return await self._billing.settle_hold_for_job(submission_id, measured_seconds, job_id=job_id, worker_id=worker_id, lease_token=lease_token)

    async def spend_seconds(self,
        user_id: int,
        seconds: int,
        note: str,
        *,
        operation_id: str | None = None) -> bool:
        """Delegate to the billing slice."""
        return await self._billing.spend_seconds(user_id, seconds, note, operation_id=operation_id)



    # ------------------------------------------------- domain class constants
    # These were class attributes of the mixins and are part of the published
    # surface (admin reporting columns, the payment SELECT list, support limits
    # and the free-try column maps). They stay reachable from the facade.
    DELIVERED_STATUSES = ReportingRepository.DELIVERED_STATUSES
    FREE_CLAIM_COLUMNS = UsersRepository.FREE_CLAIM_COLUMNS
    FREE_USE_COLUMNS = UsersRepository.FREE_USE_COLUMNS
    REFERENCE_LINKS = ReportingRepository.REFERENCE_LINKS
    REPORT_SERIES_MAX_DAYS = ReportingRepository.REPORT_SERIES_MAX_DAYS
    SUPPORT_CATEGORIES = SupportRepository.SUPPORT_CATEGORIES
    SUPPORT_FILTERS = SupportRepository.SUPPORT_FILTERS
    SUPPORT_MESSAGE_MAX = SupportRepository.SUPPORT_MESSAGE_MAX
    SUPPORT_SUBJECT_MAX = SupportRepository.SUPPORT_SUBJECT_MAX
    SUPPORT_TRANSITIONS = SupportRepository.SUPPORT_TRANSITIONS
    UNDELIVERED_STATUSES = ReportingRepository.UNDELIVERED_STATUSES
    USER_REFERENCE_COLUMNS = ReportingRepository.USER_REFERENCE_COLUMNS
    _PAYMENT_COLUMNS = PaymentsRepository._PAYMENT_COLUMNS

    # ------------------------------------------------------------ core seams
    def __init__(
        self,
        path: Path | str,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """Build the core connection state, then wire the domain slices.

        Siblings are constructed in dependency order and handed to each other
        explicitly, so every slice is bound to exactly this core. Nothing is
        built lazily: a repository constructed later could otherwise capture a
        different core than the one holding the transaction.
        """
        super().__init__(path, clock=clock)
        self._billing = BillingRepository(self)
        self._users = UsersRepository(self, self._billing)
        self._referrals = ReferralsRepository(self)
        self._library = LibraryRepository(self)
        self._documents = DocumentsRepository(self)
        self._learning = LearningRepository(self, self._users, self._billing)
        self._payments = PaymentsRepository(self, self._referrals)
        self._support = SupportRepository(self)
        self._reporting = ReportingRepository(
            self, self._users, self._billing, self._documents, self._library
        )

    async def user_reference_integrity(self) -> list[str]:
        """Route the integrity probe to the slice that implements it."""
        return await self._reporting.user_reference_integrity()

    async def _backfill_allocations(self) -> None:
        """Route legacy allocation backfill to the billing slice."""
        await self._billing._backfill_allocations()

    async def _backfill_failed_transcript_status_locked(self) -> None:
        """Route the transcript-status repair to the billing slice."""
        await self._billing._backfill_failed_transcript_status_locked()

    async def _backfill_user_balances(self) -> None:
        """Route the balance-cache backfill to the billing slice."""
        await self._billing._backfill_user_balances()

    async def _check_user_balances(self) -> None:
        """Route the balance-cache audit to the billing slice."""
        await self._billing._check_user_balances()

    async def _flush_balance_dirty_locked(self, limit: int | None = None) -> int:
        """Flush the dirty balance cache inside the core's transaction.

        ``DatabaseCore._transaction`` calls this on ``self`` before commit. The
        billing slice owns the body, so the facade forwards while the core is
        mid-transaction, preserving the pre-Phase-5 lookup and ordering (hooks
        scoped to a single billing write must still run mid-transaction).
        """
        return await self._billing._flush_balance_dirty_locked(limit)

    # ------------------------------------------------------------- ISP views
    @property
    def users(self) -> UserStoreProtocol:
        """Segregated user/moderation persistence view (ISP)."""
        return self

    @property
    def billing(self) -> BillingStoreProtocol:
        """Segregated ledger/hold persistence view (ISP)."""
        return self

    @property
    def payments(self) -> PaymentStoreProtocol:
        """Segregated plan/payment persistence view (ISP)."""
        return self

    @property
    def support(self) -> SupportStoreProtocol:
        """Segregated support-ticket persistence view (ISP)."""
        return self

    @property
    def library(self) -> LibraryStoreProtocol:
        """Segregated submission/library persistence view (ISP)."""
        return self

    @property
    def documents(self) -> DocumentStoreProtocol:
        """Segregated study-document persistence view (ISP)."""
        return self

    @property
    def learning(self) -> LearningStoreProtocol:
        """Segregated quiz persistence view (ISP)."""
        return self

    @property
    def reporting(self) -> ReportingStoreProtocol:
        """Segregated read-only admin reporting/audit view (ISP)."""
        return self

    # ------------------------------------------------- sub-repository views
    @property
    def study_packs(self) -> StudyPackRepository:
        """Study Packs, private Study Assets, and Reward Points persistence."""
        return StudyPackRepository(self)

    @property
    def editor(self) -> EditorRepository:
        """Editable booklet sections and generated/manual review questions."""
        return EditorRepository(self)

    @property
    def booklet_exports(self) -> ExportRepository:
        """Versioned editor exports of a booklet (newest N kept per pack)."""
        return ExportRepository(self)

    @property
    def review(self) -> ReviewRepository:
        """Study Pack-owned questions, answers, and publication state."""
        return ReviewRepository(self)

    @property
    def explore(self) -> ExploreRepository:
        """Explore-feed persistence slice (impressions and answer points)."""
        return ExploreRepository(self)

    @property
    def blog(self) -> BlogRepository:
        """Published blog content."""
        return BlogRepository(self)

    @property
    def rewards(self) -> RewardRepository:
        """Atomic reward-point redemption into real processing credits."""
        return RewardRepository(self)

    @property
    def jobs(self) -> JobRepository:
        """Transport-neutral durable job queue persistence (migration 048)."""
        return JobRepository(self)

__all__ = [
    "ADD_COLUMN_RE",
    "APPLICATION_TABLES",
    "Database",
    "DatabaseCore",
    "DuplicateJobError",
    "EnqueueResult",
    "InsufficientBalanceError",
    "InvalidJobPayloadError",
    "InvalidJobTransitionError",
    "JobNotFoundError",
    "JobQueueError",
    "JobRecord",
    "JobRepository",
    "LeaseLostError",
    "MIGRATIONS_DIR",
    "OpenPaymentError",
    "PaymentSnapshotError",
    "QueueCapacityError",
    "QueueFullError",
    "SubmissionRow",
    "TERMINAL_SUBMISSION_STATUSES",
    "TicketStateError",
    "TooManyActiveJobsError",
    "UserBannedError",
    "UserJobLimitError",
    "UserRow",
    "_rows",
    "iso",
    "utc_now",
]
