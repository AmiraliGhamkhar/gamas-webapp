"""Phase 7 characterization: exception hierarchy and job retry classification.

Written before any Phase 7 production change. Pins the *current* behaviour so
the GamasError unification (Phase 7 Part B) cannot silently change it:

* every domain exception's defining module and stdlib base (RuntimeError /
  ValueError / Exception / LookupError) — the refactor must preserve all of
  these while adding the shared base;
* LLM errors keep ``__module__ == "gamas.llm"`` and pickle as
  ``gamas.llm.<Name>`` — ``job_worker.classify_job_exception`` keys on that
  string, not on ``isinstance``;
* the classifier's full decision table (retryable / error_code / safe_message
  / retry_after) for every domain error it special-cases;
* the classifier's ``__module__``-string mechanism itself: a foreign type
  whose ``__module__`` is ``"gamas.llm"`` classifies as an LLM error even
  though it is not an ``LLMError`` subclass.
"""

from __future__ import annotations

import pickle
import sqlite3

import pytest

from gamas.booklet.coverage import SourceCoverageError
from gamas.booklet.models import NoteQualityError, StructuringError
from gamas.capacity import CapacityOverloadError
from gamas.db_blog import BlogError
from gamas.db_core import (
    InsufficientBalanceError,
    OpenPaymentError,
    PaymentSnapshotError,
    TicketStateError,
    TooManyActiveJobsError,
    UserBannedError,
)
from gamas.db_jobs import (
    DuplicateJobError,
    InvalidJobPayloadError,
    InvalidJobTransitionError,
    JobNotFoundError,
    JobQueueError,
    LeaseLostError,
    QueueCapacityError,
    QueueFullError,
    UserJobLimitError,
)
from gamas.db_support import TicketLimitError
from gamas.doc_extract import (
    DocExtractError,
    EmptyPresentationTextError,
    ScannedPdfError,
)
from gamas.document.assets import MissingAsset
from gamas.errors import GamasError
from gamas.explore_seed import _DryRunRollback
from gamas.instance_lock import AlreadyRunningError
from gamas.job_worker import (
    JobExecutionError,
    PermanentJobError,
    TransientJobError,
    classify_job_exception,
)
from gamas.learning import GenerationShortfallError
from gamas.learning_html import LearningHtmlRenderError
from gamas.llm import (
    LLMAuthError,
    LLMContextOverflowError,
    LLMError,
    LLMOutputBudgetError,
    LLMRequestError,
    LLMResponseError,
    LLMTransientError,
)
from gamas.llm.errors import _TTFBTimeoutError
from gamas.llm_quota import QuotaUnavailable
from gamas.media import MediaToolError
from gamas.media_worker import WorkerError
from gamas.notes import SectionGenerationError
from gamas.office import OfficeError
from gamas.otp_delivery import OtpConfigError, OtpDeliveryError
from gamas.payment_gateway import PaymentGatewayConfigError, PaymentGatewayError
from gamas.presentations import PresentationError
from gamas.review_sheet import ReviewPlanError, ReviewSheetError
from gamas.review_sheet_html import ReviewSheetRenderError
from gamas.web_admin import _RouteError
from gamas.web_auth import AuthError
from gamas.web_rbac import RbacError


# (exception class, defining module, stdlib roots it must keep).
# Roots are the intersection of the class MRO with {ValueError, RuntimeError,
# LookupError}: a ValueError-rooted error must NOT become a RuntimeError (or
# vice versa) when the shared Phase 7 base is added, because route and worker
# code dispatches on ``except ValueError`` / ``except RuntimeError``.
_STDLIB_ROOTS = (ValueError, RuntimeError, LookupError)
HIERARCHY_ROWS: tuple[tuple[type[BaseException], str, frozenset[type[BaseException]]], ...] = (
    (SourceCoverageError, "gamas.booklet.coverage", frozenset({RuntimeError})),
    (StructuringError, "gamas.booklet.models", frozenset({RuntimeError})),
    (NoteQualityError, "gamas.booklet.models", frozenset({RuntimeError})),
    (CapacityOverloadError, "gamas.capacity", frozenset({RuntimeError})),
    (BlogError, "gamas.db_blog", frozenset()),
    (InsufficientBalanceError, "gamas.db_core", frozenset({RuntimeError})),
    (UserBannedError, "gamas.db_core", frozenset({ValueError})),
    (PaymentSnapshotError, "gamas.db_core", frozenset({RuntimeError})),
    (OpenPaymentError, "gamas.db_core", frozenset({RuntimeError})),
    (TooManyActiveJobsError, "gamas.db_core", frozenset({RuntimeError})),
    (TicketStateError, "gamas.db_core", frozenset({RuntimeError})),
    (QueueFullError, "gamas.db_jobs", frozenset({RuntimeError})),
    (JobQueueError, "gamas.db_jobs", frozenset({RuntimeError})),
    (QueueCapacityError, "gamas.db_jobs", frozenset({RuntimeError})),
    (UserJobLimitError, "gamas.db_jobs", frozenset({RuntimeError})),
    (InvalidJobTransitionError, "gamas.db_jobs", frozenset({RuntimeError})),
    # Deliberately dual-rooted today: (JobQueueError, ValueError).
    (InvalidJobPayloadError, "gamas.db_jobs", frozenset({ValueError, RuntimeError})),
    (JobNotFoundError, "gamas.db_jobs", frozenset({RuntimeError})),
    (LeaseLostError, "gamas.db_jobs", frozenset({RuntimeError})),
    (DuplicateJobError, "gamas.db_jobs", frozenset({RuntimeError})),
    (TicketLimitError, "gamas.db_support", frozenset({RuntimeError})),
    (DocExtractError, "gamas.doc_extract", frozenset({RuntimeError})),
    (ScannedPdfError, "gamas.doc_extract", frozenset({RuntimeError})),
    (EmptyPresentationTextError, "gamas.doc_extract", frozenset({RuntimeError})),
    (MissingAsset, "gamas.document.assets", frozenset({LookupError})),
    (_DryRunRollback, "gamas.explore_seed", frozenset()),
    (AlreadyRunningError, "gamas.instance_lock", frozenset({RuntimeError})),
    (JobExecutionError, "gamas.job_worker", frozenset({RuntimeError})),
    (TransientJobError, "gamas.job_worker", frozenset({RuntimeError})),
    (PermanentJobError, "gamas.job_worker", frozenset({RuntimeError})),
    (GenerationShortfallError, "gamas.learning", frozenset({RuntimeError})),
    (LearningHtmlRenderError, "gamas.learning_html", frozenset({RuntimeError})),
    (QuotaUnavailable, "gamas.llm_quota", frozenset({RuntimeError})),
    (MediaToolError, "gamas.media", frozenset({RuntimeError})),
    (WorkerError, "gamas.media_worker", frozenset({RuntimeError})),
    (SectionGenerationError, "gamas.notes", frozenset({RuntimeError})),
    (OfficeError, "gamas.office", frozenset({RuntimeError})),
    (OtpConfigError, "gamas.otp_delivery", frozenset({ValueError})),
    (OtpDeliveryError, "gamas.otp_delivery", frozenset({RuntimeError})),
    (PaymentGatewayConfigError, "gamas.payment_gateway", frozenset({ValueError})),
    (PaymentGatewayError, "gamas.payment_gateway", frozenset({RuntimeError})),
    (PresentationError, "gamas.presentations", frozenset({RuntimeError})),
    (ReviewPlanError, "gamas.review_sheet", frozenset({ValueError})),
    (ReviewSheetError, "gamas.review_sheet", frozenset({RuntimeError})),
    (ReviewSheetRenderError, "gamas.review_sheet_html", frozenset({RuntimeError})),
    (_RouteError, "gamas.web_admin", frozenset()),
    (AuthError, "gamas.web_auth", frozenset({ValueError})),
    (RbacError, "gamas.web_rbac", frozenset()),
)


@pytest.mark.parametrize(("exc_class", "module", "stdlib_roots"), HIERARCHY_ROWS)
def test_domain_exception_module_and_stdlib_roots(
    exc_class: type[BaseException],
    module: str,
    stdlib_roots: frozenset[type[BaseException]],
) -> None:
    assert exc_class.__module__ == module
    actual = frozenset(b for b in _STDLIB_ROOTS if issubclass(exc_class, b))
    assert actual == stdlib_roots
    assert issubclass(exc_class, Exception)


def test_domain_exceptions_derive_from_gamas_error() -> None:
    """Phase 7 Part B1: every inventory class inherits the unified base.

    ``GamasError`` itself must not add any stdlib root: a class that was a
    ``ValueError`` before Part B has to stay catchable as ``ValueError`` and
    also be catchable as ``GamasError`` — nothing else may change.
    """
    assert issubclass(GamasError, Exception)
    assert not issubclass(GamasError, _STDLIB_ROOTS)
    assert GamasError.__mro__ == (GamasError, Exception, BaseException, object)
    for exc_class, _module, _roots in HIERARCHY_ROWS:
        assert issubclass(exc_class, GamasError), exc_class.__name__


@pytest.mark.parametrize(
    "exc_class",
    [
        LLMError,
        LLMTransientError,
        LLMAuthError,
        LLMResponseError,
        LLMRequestError,
        LLMContextOverflowError,
        LLMOutputBudgetError,
        _TTFBTimeoutError,
    ],
)
def test_llm_errors_keep_gamas_llm_module(exc_class: type[BaseException]) -> None:
    assert exc_class.__module__ == "gamas.llm"
    assert issubclass(exc_class, RuntimeError)


def test_llm_errors_pickle_as_gamas_llm() -> None:
    for exc in (
        LLMTransientError("boom"),
        LLMAuthError("bad key"),
        LLMResponseError("empty"),
    ):
        restored = pickle.loads(pickle.dumps(exc))
        assert type(restored) is type(exc)
        assert type(restored).__module__ == "gamas.llm"


def test_classifier_llm_transient_is_retryable() -> None:
    exc = LLMTransientError("rate limit", retry_after_seconds=7.0)
    # ``classify_job_exception`` reads ``exc.retry_after`` (the transport's
    # Retry-After header), not the constructor's estimate.
    exc.retry_after = 7.0  # type: ignore[attr-defined]
    retryable, code, _safe, retry_after = classify_job_exception(exc)
    assert retryable is True
    assert code == "llm_transient"
    assert retry_after == 7.0
    # Without a Retry-After header the retry_after slot stays None even when
    # the constructor was given an estimate.
    retryable, code, _safe, retry_after = classify_job_exception(
        LLMTransientError("rate limit", retry_after_seconds=7.0)
    )
    assert (retryable, code, retry_after) == (True, "llm_transient", None)


def test_classifier_ttfb_timeout_is_retryable() -> None:
    retryable, code, _safe, _after = classify_job_exception(_TTFBTimeoutError("slow"))
    assert retryable is True
    assert code == "llm_transient"


def test_classifier_llm_permanent_is_not_retryable() -> None:
    for exc in (
        LLMAuthError("bad key"),
        LLMResponseError("empty"),
        LLMRequestError("rejected"),
        LLMContextOverflowError("too big"),
        LLMOutputBudgetError("truncated"),
        LLMError("base"),
    ):
        retryable, code, _safe, _after = classify_job_exception(exc)
        assert retryable is False, exc
        assert code == "llm_permanent", exc


def test_classifier_uses_module_string_not_isinstance() -> None:
    """A foreign type claiming ``gamas.llm`` classifies as an LLM error.

    This pins the mechanism ``job_worker`` documents: it never imports the
    LLM package, it reads ``type(exc).__module__``. The Phase 7 base-class
    unification must keep this working (no rename, no module move).
    """

    class FakeTransient(Exception):
        pass

    FakeTransient.__module__ = "gamas.llm"
    FakeTransient.__name__ = "LLMTransientError"
    retryable, code, _safe, _after = classify_job_exception(FakeTransient("x"))
    assert retryable is True
    assert code == "llm_transient"

    class FakePermanent(Exception):
        pass

    FakePermanent.__module__ = "gamas.llm"
    FakePermanent.__name__ = "LLMAuthError"
    retryable, code, _safe, _after = classify_job_exception(FakePermanent("x"))
    assert retryable is False
    assert code == "llm_permanent"


def test_classifier_domain_decisions() -> None:
    # ``NoteQualityError``/``SectionGenerationError`` need non-trivial ctor
    # args; the classifier only reads the type name, so build bare instances.
    def _bare(cls: type[BaseException]) -> BaseException:
        inst = cls.__new__(cls)
        BaseException.__init__(inst, "x")
        return inst

    cases: list[tuple[BaseException, bool, str]] = [
        (InsufficientBalanceError(0, 600), False, "insufficient_balance"),
        (UserBannedError("banned"), False, "user_banned"),
        (InvalidJobPayloadError("bad"), False, "invalid_payload"),
        (TimeoutError("t"), True, "timeout"),
        (ConnectionError("c"), True, "connection_error"),
        (sqlite3.Error("db"), False, "database_error"),
        (ValueError("v"), False, "invalid_input"),
        (TypeError("t"), False, "invalid_input"),
        (KeyError("k"), False, "invalid_input"),
        (StructuringError("s"), False, "note_quality"),
        (_bare(NoteQualityError), False, "note_quality"),
        (_bare(SectionGenerationError), False, "note_quality"),
        (PresentationError("p"), False, "media_input"),
        (MediaToolError("m"), False, "media_input"),
        (OfficeError("o"), False, "media_input"),
    ]
    for exc, retryable, code in cases:
        got_retryable, got_code, _safe, _after = classify_job_exception(exc)
        assert (got_retryable, got_code) == (retryable, code), exc


def test_classifier_job_execution_errors_pass_through() -> None:
    retryable, code, _safe, _after = classify_job_exception(
        TransientJobError("retry", error_code="custom_transient")
    )
    assert retryable is True
    assert code == "custom_transient"
    retryable, code, _safe, _after = classify_job_exception(
        PermanentJobError("stop", error_code="custom_permanent")
    )
    assert retryable is False
    assert code == "custom_permanent"


def test_classifier_unknown_errors() -> None:
    assert classify_job_exception(RuntimeError("bug"), retry_unknown=False)[:2] == (
        False,
        "internal_error",
    )
    assert classify_job_exception(RuntimeError("bug"), retry_unknown=True)[:2] == (
        True,
        "internal_error",
    )
