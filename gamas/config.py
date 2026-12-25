"""Configuration for the Gamas web application and booklet worker.

This module is the composition root of the configuration surface:

* :class:`Settings` is the canonical, frozen, flat configuration object — one
  field per setting, exactly the attributes it has always had.
* Each domain in :mod:`gamas.settings` owns its part of the parse
  (``gamas/settings/storage.py``, ``.../notes.py``, ...) and is available as a
  typed view (``settings.notes.note_concurrency``).
* ``from_env`` reads ``.env`` once and composes the domains into ``Settings``.
* ``check``/``from_web_env`` validate the composed object.

Every public name that used to be defined here is still importable from here.

Design rules:

* **One settings object.** Anything that existed only to support the deleted
  provider platforms (routes, registries, quotas, credentials) is gone.
* Provider order *is* failover policy: ``NOTE_PROVIDERS=gemini,avalai``
  means "try Gemini, then AvalAI".
* Relative paths are anchored to the project directory, so a cron job or a
  ``su -c`` start cannot accidentally create a second database or session.
* Accounting is always in integer seconds; hours exist only in the tariff
  knobs and the user-facing copy.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any
from dataclasses import dataclass, field, fields
from pathlib import Path

from dotenv import load_dotenv

# Domain-owned names, re-exported so the historic import path keeps working.
# Ruff cannot see a re-export used from another module, so the F401 findings for
# this block are expected and the module `__all__` below documents the surface.
from .settings.constants import (
    APPROVED_LLM_PROVIDERS,
    AUDIO_FORMAT_POLICIES,
    DEFAULT_AVALAI_BASE_URL,
    DEFAULT_AVALAI_MODEL,
    DEFAULT_DEDUP_WINDOW_SECONDS,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_GEMINI_THINKING_LEVEL,
    DEFAULT_LLM_FALLBACK_MAX_IN_FLIGHT,
    DEFAULT_LLM_PRIMARY_MAX_IN_FLIGHT,
    DEFAULT_LLM_SLOT_WAIT_TIMEOUT_SECONDS,
    DEFAULT_MAX_CONCURRENT_DOWNLOADS,
    DEFAULT_MAX_CONCURRENT_UPLOADS,
    DEFAULT_MAX_FILE_SIZE_BYTES,
    DEFAULT_MAX_MEDIA_DURATION_SECONDS,
    DEFAULT_NOTE_CHUNK_CHARS,
    DEFAULT_NOTE_CONCURRENCY,
    DEFAULT_NOTE_CONTEXT_TOKENS,
    DEFAULT_NOTE_MAX_OUTPUT_TOKENS,
    DEFAULT_NOTE_MODELS,
    DEFAULT_NOTE_PACK_TARGET_CHARS,
    DEFAULT_NOTE_PROVIDERS,
    DEFAULT_NOTE_REPAIR_BUDGET,
    DEFAULT_NOTE_REQUEST_TIMEOUT_SECONDS,
    DEFAULT_NOTE_TTFB_TIMEOUT_SECONDS,
    DEFAULT_OFFICE_JOB_CONCURRENCY,
    DEFAULT_OPENROUTER_BASE_URL,
    DEFAULT_OPENROUTER_MODEL,
    DEFAULT_PRESENTATION_MAX_CLIPS,
    DEFAULT_PRESENTATION_MAX_DURATION_SECONDS,
    DEFAULT_PRESENTATION_MAX_TEMP_BYTES,
    DEFAULT_PRESENTATION_MAX_UNPACKED_BYTES,
    DEFAULT_TEMP_MIN_FREE_BYTES,
    LEGACY_LLM_ENV_VARS,
    FREE_PLAN_CREDITS,
    GEMINI_THINKING_LEVELS,
    MAX_NOTE_REPAIR_BUDGET,
    MIN_NOTE_INPUT_TOKENS,
    MIN_NOTE_OUTPUT_TOKENS_PER_SECOND,
    MIN_NOTE_PROMPT_TOKENS,
    NOTE_BASE_URL_DEFAULTS,
    NOTE_JSON_OBJECT_PROVIDERS,
    NOTE_PDF_ENGINES,
    NOTE_PROVIDER_LABELS,
    NOTE_PROVIDER_SLUGS,
    NOTE_QUALITY_GATES,
    NOTE_REASONING_EFFORTS,
    NOTE_REQUEST_STYLE,
    PAID_PLAN_SPECS,
    PLAN_ENV_FIELDS,
    RAW_TEXT_PROFILES,
    RETIRED_PLAN_ENV,
    TRUTHY,
)
from .settings.domains import ALIASES, DomainViews
from .settings.views import DomainFieldsMixin as DomainFields
from .settings.primitives import PROJECT_DIR, WORKER_ENV, EnvMode, Primitives
from .settings.primitives import (
    _env,
    _env_bool,
    _env_float,
    _env_int,
    _plan_value,
    _project_path,
)
from .settings.providers import (
    NoteRoute,
    _normalize_api_key,
    _parse_note_providers,
    avalai_main_api_problem,
    explicit_llm_selection,
    normalize_note_base_url,
    note_route_order,
    note_route_problems,
    note_route_summary,
    note_routes,
    note_slot_credentials,
    openai_compat_url_problem,
)
from .settings.auth import AuthSettings, _parse_admin_ids
from .settings.asr import AsrSettings
from .settings.learning import LearningSettings
from .settings.limits import LimitSettings
from .settings.llm import LLMSettings
from .settings.notes import NoteSettings
from .settings.office import OfficeSettings
from .settings.payments import PaymentSettings
from .settings.presentation import PresentationSettings
from .settings.raw_text import RawTextSettings
from .settings.resolvers import (
    format_payment_card,
    normalize_note_compile_provider,
    resolve_audio_format_policy,
    resolve_gemini_thinking_level,
    resolve_note_mode,
    resolve_note_pdf_engine,
    resolve_note_quality_gate,
    resolve_note_reasoning_effort,
    resolve_raw_text_profile,
)
from .settings.retention import RetentionSettings
from .settings.storage import StorageSettings
from .settings.support import SupportSettings
from .settings.workers import WorkerSettings

# --------------------------------------------------------------------------
# Compatibility surface
# --------------------------------------------------------------------------
# Everything above the ``Settings`` class is re-exported, so this module still
# answers every ``from gamas.config import X`` that worked before the Phase 4
# split: constants, resolvers, provider policy and the parsing helpers.
#
# ``Settings`` stores the values and is the object every call site gets; the
# ``gamas.settings`` domains own the parsing and are available as typed views
# (``settings.notes``, ``settings.storage``, ...).
#
# The test suite pins this contract in
# ``tests/test_settings_characterization.py::test_public_name_is_still_importable_from_gamas_config``.
#: The complete public surface of this module. Every name below resolves from
#: ``gamas.config`` exactly as it did before the Phase 4 split; the ones owned by
#: ``gamas.settings`` are listed here so the re-export (and ruff's view of it) is
#: explicit rather than incidental. Kept as an assignment (not ``__all__``) so
#: ``import *`` behaviour — and the historical ``dir()`` output — is unchanged.
REEXPORTED_FROM_SETTINGS = (
    APPROVED_LLM_PROVIDERS,
    AUDIO_FORMAT_POLICIES,
    AuthSettings,
    DEFAULT_AVALAI_BASE_URL,
    DEFAULT_AVALAI_MODEL,
    DEFAULT_DEDUP_WINDOW_SECONDS,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_GEMINI_THINKING_LEVEL,
    DEFAULT_LLM_FALLBACK_MAX_IN_FLIGHT,
    DEFAULT_LLM_PRIMARY_MAX_IN_FLIGHT,
    DEFAULT_LLM_SLOT_WAIT_TIMEOUT_SECONDS,
    DEFAULT_MAX_CONCURRENT_DOWNLOADS,
    DEFAULT_MAX_CONCURRENT_UPLOADS,
    DEFAULT_MAX_FILE_SIZE_BYTES,
    DEFAULT_MAX_MEDIA_DURATION_SECONDS,
    DEFAULT_NOTE_CHUNK_CHARS,
    DEFAULT_NOTE_CONCURRENCY,
    DEFAULT_NOTE_CONTEXT_TOKENS,
    DEFAULT_NOTE_MAX_OUTPUT_TOKENS,
    DEFAULT_NOTE_MODELS,
    DEFAULT_NOTE_PACK_TARGET_CHARS,
    DEFAULT_NOTE_PROVIDERS,
    DEFAULT_NOTE_REPAIR_BUDGET,
    DEFAULT_NOTE_REQUEST_TIMEOUT_SECONDS,
    DEFAULT_NOTE_TTFB_TIMEOUT_SECONDS,
    DEFAULT_OFFICE_JOB_CONCURRENCY,
    DEFAULT_OPENROUTER_BASE_URL,
    DEFAULT_OPENROUTER_MODEL,
    DEFAULT_PRESENTATION_MAX_CLIPS,
    DEFAULT_PRESENTATION_MAX_DURATION_SECONDS,
    DEFAULT_PRESENTATION_MAX_TEMP_BYTES,
    DEFAULT_PRESENTATION_MAX_UNPACKED_BYTES,
    DEFAULT_TEMP_MIN_FREE_BYTES,
    DomainViews,
    EnvMode,
    FREE_PLAN_CREDITS,
    GEMINI_THINKING_LEVELS,
    LEGACY_LLM_ENV_VARS,
    LLMSettings,
    LearningSettings,
    LimitSettings,
    MAX_NOTE_REPAIR_BUDGET,
    MIN_NOTE_INPUT_TOKENS,
    MIN_NOTE_OUTPUT_TOKENS_PER_SECOND,
    MIN_NOTE_PROMPT_TOKENS,
    NOTE_BASE_URL_DEFAULTS,
    NOTE_JSON_OBJECT_PROVIDERS,
    NOTE_PDF_ENGINES,
    NOTE_PROVIDER_LABELS,
    NOTE_PROVIDER_SLUGS,
    NOTE_QUALITY_GATES,
    NOTE_REASONING_EFFORTS,
    NOTE_REQUEST_STYLE,
    NoteRoute,
    NoteSettings,
    OfficeSettings,
    PAID_PLAN_SPECS,
    PLAN_ENV_FIELDS,
    PROJECT_DIR,
    PaymentSettings,
    PresentationSettings,
    Primitives,
    RAW_TEXT_PROFILES,
    RawTextSettings,
    RetentionSettings,
    StorageSettings,
    SupportSettings,
    TRUTHY,
    WorkerSettings,
    _env,
    _env_bool,
    _env_float,
    _env_int,
    _normalize_api_key,
    _parse_admin_ids,
    _parse_note_providers,
    _plan_value,
    _project_path,
    avalai_main_api_problem,
    explicit_llm_selection,
    format_payment_card,
    normalize_note_base_url,
    normalize_note_compile_provider,
    note_route_order,
    note_route_problems,
    note_route_summary,
    openai_compat_url_problem,
    note_routes,
    note_slot_credentials,
    resolve_audio_format_policy,
    resolve_gemini_thinking_level,
    resolve_note_mode,
    resolve_note_pdf_engine,
    resolve_note_quality_gate,
    resolve_note_reasoning_effort,
    resolve_raw_text_profile,
)

logger = logging.getLogger(__name__)


def available_memory_mib() -> int | None:
    """Currently-available RAM in MiB from ``/proc/meminfo`` (None when unknown)."""
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def recommended_max_active_jobs(*, mem_available_mib: int | None = None) -> int:
    """Job concurrency that fits the host's spare RAM.

    The historical default (3) is right for shared hosting where the account
    may be capped at 1-2 GB even though ``/proc/meminfo`` shows the whole
    machine. Machines with >= 2 GiB *available* can carry 6 concurrent jobs
    (~2x file throughput at roughly 300 MiB of peak RSS per job). This is the
    value the preflight recommends; the ``MAX_ACTIVE_JOBS``
    environment variable always decides what the worker actually uses.
    """
    if mem_available_mib is None:
        mem_available_mib = available_memory_mib()
    if mem_available_mib is not None and mem_available_mib >= 2048:
        return 6
    return 3


#: The approved provider order as the rest of the process reads it.
NOTE_PROVIDER_ORDER = NOTE_PROVIDER_SLUGS


@dataclass(frozen=True)
class Settings(DomainViews, DomainFields):
    """The whole configuration surface of the process."""


    # Administrative allowlist keys are internal account IDs, never transport IDs.
    admin_ids: frozenset[int]

    # --- Storage / logging --------------------------------------------------
    db_path: Path
    temp_dir: Path
    log_file: Path | None
    log_level: str
    log_format: str
    log_max_bytes: int
    log_backup_count: int

    # --- Limits -------------------------------------------------------------
    max_file_size: int
    #: Hard ceiling for measured audio/video duration, in seconds. A supplied
    #: duration hint is checked at admission and PyAV's probe is checked again.
    max_media_duration_seconds: float
    max_active_jobs: int
    max_active_jobs_per_user: int
    max_queued_jobs: int
    media_worker_concurrency: int
    media_timeout: float
    convert_timeout: float
    #: Free space that must remain on ``temp_dir`` before a download starts.
    #: A long lecture plus its extracted audio is several gigabytes; a full
    #: disk mid-download used to fail the job with a provider-level error.
    temp_min_free_bytes: int
    #: A download that produces no bytes for this many seconds is aborted.
    #: Remote transfers can stall indefinitely; this deadline bounds that wait.
    download_stall_seconds: float

    # --- Presentations ------------------------------------------------------
    presentation_max_clips: int
    presentation_max_total_duration: float
    presentation_max_unpacked_bytes: int
    presentation_max_temp_bytes: int
    presentation_min_clip_seconds: float
    presentation_silence_seconds: float
    presentation_wav_limit_bytes: int
    presentation_include_slide_text: bool
    presentation_include_video_audio: bool
    presentation_include_unreferenced_media: bool

    # --- Media preparation ---------------------------------------------------
    #: Which container the prepared audio may use: ``auto`` lets the media layer
    #: pick the cheapest of PCM WAV and Opus from the measured transfer rate,
    #: ``wav``/``opus`` force one.
    audio_format_policy: str

    # --- Note generation ----------------------------------------------------
    note_providers: tuple[str, ...]
    openrouter_api_key: str
    openrouter_base_url: str
    openrouter_model: str
    gemini_api_key: str
    gemini_model: str
    avalai_api_key: str
    avalai_base_url: str
    avalai_model: str
    #: Gemini 3.5 Flash-Lite ``thinkingConfig.thinkingLevel`` enum
    #: (``minimal``, ``low``, ``medium``, ``high``).
    gemini_thinking_level: str
    note_context_tokens: int
    note_mode: str
    note_max_output_tokens: int
    note_request_timeout: float
    note_json_mode: bool
    note_chunk_chars: int
    note_concurrency: int
    note_compile: bool
    #: Build the pipeline's canonical plan from a provider-generated Global Outline.
    note_global_outline: bool
    note_compile_max_chars: int
    note_reasoning_effort: str
    #: Enables early chunk-level grounding cleanup and bounded LLM repair. The
    #: canonical final evidence/completeness acceptance gate remains mandatory.
    note_strict_grounding: bool
    #: ``repair`` performs bounded LLM repair; ``warn`` skips those provider
    #: edits but still cannot bypass deterministic final acceptance.
    note_quality_gate: str
    #: Ask OpenRouter to route to the fastest upstream of the model
    #: (``provider.sort=throughput``) instead of its price-weighted default.
    note_openrouter_throughput: bool
    #: Send a response schema alongside the JSON mime type so the provider
    #: cannot answer with prose (which costs a whole second request).
    note_structured_output: bool
    #: Deliver the deterministic merge as a booklet immediately and the
    #: editorial compile as a second, revised file.
    note_progressive_booklet: bool
    #: Slug of the note provider that should serve the editorial compile
    #: (``""`` keeps the configured route order).
    note_compile_provider: str

    # --- Raw text -----------------------------------------------------------
    raw_text_profile: str
    #: Character budget of one delivery part when the raw ``.txt`` upload fails.
    #: A multi-hour transcript is split into parts of this size, because one
    #: document can no longer be re-uploaded and the paginated text fallback
    #: only carries a bounded number of pages.
    raw_fallback_file_chars: int
    #: Hard ceiling on the number of parts the raw transcript may be split
    #: into. A transcript that needs more is refused instead of truncated.
    raw_fallback_max_files: int

    # --- Free Office ---------------------------------------------------------
    #: Enable the user-facing message/file and document-note/export workflows.
    office_enabled: bool
    office_max_input_bytes: int
    office_max_chars: int
    #: Slide cap for generated decks. ``0`` means **unlimited** (the default):
    #: the deck grows with the text and the renderer keeps slides readable by
    #: splitting over-full sections into continuation slides.
    office_max_slides: int
    office_min_interval_seconds: float

    # --- Billing / payments --------------------------------------------------
    payment_card_number: str
    payment_card_holder: str
    payment_bank_name: str
    receipt_dir: Path
    receipt_retention_days: int
    max_payment_receipt_bytes: int
    #: Days a finished transcription row is kept before the retention sweep
    #: deletes its text. 0 disables the sweep (rows are kept forever).
    transcript_retention_days: int

    #: Destination SHEBA shown with card-to-card details (``""`` hides it).
    payment_sheba: str = ""
    #: Checkout methods the deployment offers (``PAYMENT_METHODS``); each one
    #: still needs its own configuration (gateway credentials, card number).
    payment_methods: tuple[str, ...] = ("gateway", "card")

    # --- Stage concurrency, non-blocking provider capacity & deduplication ---
    max_concurrent_downloads: int = DEFAULT_MAX_CONCURRENT_DOWNLOADS
    max_concurrent_uploads: int = DEFAULT_MAX_CONCURRENT_UPLOADS
    download_timeout: float = 900.0
    upload_timeout: float = 600.0
    llm_primary_max_in_flight: int = DEFAULT_LLM_PRIMARY_MAX_IN_FLIGHT
    llm_fallback_max_in_flight: int = DEFAULT_LLM_FALLBACK_MAX_IN_FLIGHT
    llm_slot_wait_timeout: float = DEFAULT_LLM_SLOT_WAIT_TIMEOUT_SECONDS
    avalai_rpm_limit: int = 35
    avalai_tpm_limit: int = 750_000
    avalai_rpd_limit: int = 0
    avalai_max_in_flight: int = 3
    gemini_rpm_limit: int = 0
    gemini_tpm_limit: int = 0
    gemini_rpd_limit: int = 0
    gemini_max_in_flight: int = 1
    openrouter_rpm_limit: int = 10
    openrouter_tpm_limit: int = 0
    openrouter_rpd_limit: int = 15
    openrouter_max_in_flight: int = 1
    openai_compatible_rpm_limit: int = 0
    openai_compatible_tpm_limit: int = 0
    openai_compatible_rpd_limit: int = 0
    openai_compatible_max_in_flight: int = 2
    llm_token_estimation_chars_per_token: float = 1.5
    dedup_window_seconds: float = DEFAULT_DEDUP_WINDOW_SECONDS
    #: Maximum concurrently active free Office build/note/delivery operations.
    office_job_concurrency: int = DEFAULT_OFFICE_JOB_CONCURRENCY
    #: Maximum number of delivered transcript/booklet references retained per user.
    library_max_items: int = 50
    #: Ceiling for an ingested study document (PDF/DOCX/PPTX), in bytes. Kept
    #: separate from ``max_file_size`` because a document is parsed into memory
    #: instead of streamed through the media worker.
    doc_max_bytes: int = 1024**3
    doc_unpacked_max_bytes: int = 1024**3

    #: Per-user support ticket admission limits.
    support_max_open_tickets: int = 3
    support_ticket_cooldown_seconds: int = 600

    # --- Audio extraction -----------------------------------------------------
    #: Clean the extracted audio with the highpass/denoise/level/limit chain
    #: before it is merged or delivered.
    audio_preprocess: bool = True
    #: Keep stereo when the source has useful channel separation.
    #: Default ``False`` preserves the mono output.
    audio_stereo: bool = False

    # --- Learning loop (quiz) ----------------------------------------------
    #: Credit (seconds) charged per generated quiz question, before generation.
    quiz_cost_seconds_per_question: int = 60
    #: Credit (seconds) charged per estimated page in Office exports.
    office_cost_seconds_per_page: int = 900
    #: An active quiz untouched for longer is lazily expired on the next start.
    quiz_max_active_hours: int = 6
    #: Per-user cap on quiz sessions created in any rolling hour.
    quiz_max_sessions_per_hour: int = 3
    #: Parallel per-chunk model calls used by one generation (3–5 is the useful
    #: range; higher starts tripping provider per-minute limits).
    learning_chunk_concurrency: int = 1
    learning_global_concurrency: int = 2
    learning_max_output_tokens: int = 8192
    #: Review-question generator (``QUESTION_GENERATION`` task): output-token
    #: ceiling per round, request deadline (``0`` = NOTE_REQUEST_TIMEOUT_SECONDS)
    #: and the grounding shares (validated in ``(0, 1]`` by ``check``).
    question_max_output_tokens: int = 8192
    question_request_timeout: float = 0.0
    question_evidence_match: float = 0.85
    question_answer_overlap: float = 0.6
    #: Booklet editor: versioned exports kept per pack (1-50) and the per-user
    #: editor write budget per minute (1-1000; ``429`` with ``Retry-After``).
    booklet_export_keep: int = 5
    editor_writes_per_minute: int = 120
    document_retention_days: int = 0
    learning_retention_days: int = 0
    audit_retention_days: int = 0
    holds_retention_days: int = 0

    # --- Derived --------------------------------------------------------------
    plan_values: dict[str, int] = field(default_factory=dict, compare=False)

    # --- LLM transport / performance (see the DEFAULT_NOTE_* constants) ------
    llm_connector_limit: int = 32
    llm_connector_limit_per_host: int = 8
    llm_connector_ttl_dns_cache: int = 300
    llm_connector_keepalive: int = 300
    llm_prewarm: bool = True
    note_ttfb_timeout: float = DEFAULT_NOTE_TTFB_TIMEOUT_SECONDS
    note_pack_target_chars: int = DEFAULT_NOTE_PACK_TARGET_CHARS
    office_ai_concurrency: int = 3
    # Deployment ceilings, not claims about undocumented model capabilities.
    note_unknown_model_context_tokens: int = 32_768
    note_unknown_model_max_output_tokens: int = 4_096
    note_capacity_safety_tokens: int = 512
    note_compile_max_output_tokens: int = 0
    note_repair_max_output_tokens: int = 0
    #: Allow bounded, source-grounded repairs for coverage findings in direct mode.
    #: The quality gate and repair-attempt limit still control whether calls run.
    note_completeness_fill: bool = True
    #: Authoritative hard ceiling for all BOOKLET_REPAIR requests per booklet.
    #: Effective allowance is min(this value, ceil(max(sections, topics) / 2)).
    note_repair_budget: int = DEFAULT_NOTE_REPAIR_BUDGET
    #: Construct a local source-preserving StructuredNotes artifact when every
    #: eligible LLM route for a chunk (or the sole chunk) has failed.
    note_enable_deterministic_fallback: bool = True
    #: Primary booklet PDF rendering engine (``typst`` or ``reportlab``).
    note_pdf_engine: str = "typst"
    #: Durable SQLite job queue lease, heartbeat, retry, and payload ceilings.
    job_lease_seconds: float = 120.0
    job_heartbeat_interval_seconds: float = 30.0
    job_poll_interval_seconds: float = 2.0
    job_recovery_interval_seconds: float = 30.0
    job_default_max_attempts: int = 3
    job_retry_base_seconds: float = 10.0
    job_retry_max_seconds: float = 300.0
    job_max_pending_per_user: int = 3
    job_max_payload_bytes: int = 65_536
    job_shutdown_grace_seconds: float = 30.0

    # --- Server-side transcription (ASR) ----------------------------------
    #: Private root for retained audio, outside the web root. Owner-scoped.
    asr_media_dir: Path = field(default_factory=Path)
    #: Selectable providers after enable + eligibility filtering.
    asr_providers: tuple[str, ...] = ()
    asr_provider_weights: dict[str, float] = field(default_factory=dict, compare=False)
    tinyasr_enabled: bool = False
    tinyasr_model_dir: Path = field(default_factory=Path)
    tinyasr_threads: int = 2
    tinyasr_batch_size: int = 1
    tinyasr_max_duration_seconds: float = 1800.0
    deepgram_enabled: bool = False
    deepgram_api_key: str = ""
    deepgram_base_url: str = "https://api.deepgram.com"
    deepgram_model: str = "nova-3"
    speechmatics_enabled: bool = False
    speechmatics_api_key: str = ""
    speechmatics_base_url: str = "https://eu1.asr.api.speechmatics.com/v2"
    speechmatics_operating_point: str = "enhanced"
    #: Master switch: external providers receive audio only when True AND the
    #: per-request user consent record exists. TinyASR (local) never transfers.
    asr_allow_external_transfer: bool = False
    asr_consent_required: bool = True
    asr_external_request_timeout: float = 1800.0
    asr_ambiguous_outcome_timeout: float = 300.0
    asr_retry_base_seconds: float = 30.0
    asr_retry_max_seconds: float = 1800.0
    asr_retry_max_attempts: int = 3
    asr_chunk_size_bytes: int = 8 * 1024 * 1024
    asr_min_free_bytes: int = 256 * 1024 * 1024
    asr_max_concurrent_uploads: int = 2
    asr_max_file_size_bytes: int = 500 * 1024 * 1024
    asr_retained_audio_days: int = 0
    #: Explicit ASR selection: ``ASR_PROVIDER`` (``""`` keeps the historic
    #: local-first weighted policy) and its ordered ``ASR_FALLBACK``.
    asr_provider: str = ""
    asr_fallback: tuple[str, ...] = ()
    #: Per-provider request deadlines (``0`` uses ASR_EXTERNAL_REQUEST_TIMEOUT).
    deepgram_timeout: float = 0.0
    speechmatics_timeout: float = 0.0
    #: Any-input booklet uploads: document ceilings (refused above, never cut).
    document_max_file_size_bytes: int = 50 * 1024 * 1024
    document_max_pages: int = 500
    document_max_chars: int = 600_000
    document_extract_timeout: float = 300.0
    # --- Explicit LLM selection and the generic OpenAI-compatible gateway ---
    llm_provider: str = ""
    llm_fallback: tuple[str, ...] = ()
    openai_compat_api_key: str = ""
    openai_compat_base_url: str = ""
    openai_compat_model: str = ""
    openai_compat_headers: tuple[tuple[str, str], ...] = ()
    openai_compat_timeout: float = 0.0
    openai_compat_structured_output: str = "json_object"
    openai_compat_context_tokens: int = 0
    openai_compat_max_output_tokens: int = 0
    # ------------------------------------------------------------------ views
    @property
    def openrouter_configured(self) -> bool:
        return bool(self.openrouter_api_key)

    @property
    def avalai_configured(self) -> bool:
        return bool(self.avalai_api_key)

    @property
    def note_configured(self) -> bool:
        """Whether at least one provider in the active order is usable."""
        return bool(note_routes(self))

    @property
    def asr_configured(self) -> bool:
        """Whether at least one transcription provider is selected/enabled."""
        return bool(self.asr_providers)

    @property
    def asr_external_configured(self) -> bool:
        """Whether an external transfer is both enabled and consented to."""
        return (
            self.asr_allow_external_transfer
            and any(p in ("deepgram", "speechmatics") for p in self.asr_providers)
        )

    def tariff_values(self) -> dict[str, int]:
        """The resolved tariff mapping consumed by ``billing.plan_catalog``."""
        return dict(self.plan_values)


#: The composed domains, in the order ``from_env`` builds them. The order is
#: the parse order: every domain reads the environment exactly where it used to
#: be read by the single 366-line function, so a warning (an unsupported
#: ``NOTE_PROVIDERS`` slug, a legacy variable, a non-numeric ``ADMIN_IDS``
#: entry) is still emitted at the same point and in the same order.
DOMAIN_ORDER: tuple[str, ...] = (
    "auth",
    "asr",
    "storage",
    "limits",
    "presentation",
    "notes",
    "raw_text",
    "office",
    "payments",
    "learning",
    "retention",
    "support",
    "llm",
    "workers",
)

def settings_from_domains(**domains: Any) -> Settings:
    """Compose one :class:`Settings` from the per-domain dataclasses.

    Every flat field is filled from exactly one domain, so the split cannot
    leave a setting unparsed or silently fall back to a dataclass default. The
    domains are slotted frozen dataclasses, so their values are read through
    ``dataclasses.fields`` (``vars`` would raise on ``slots=True``).
    """
    values: dict[str, object] = {}
    for name in DOMAIN_ORDER:
        domain = domains[name]
        aliases = ALIASES.get(name, {})
        for item in fields(domain):
            values[aliases.get(item.name, item.name)] = getattr(domain, item.name)
    return Settings(**values)  # type: ignore[arg-type]


def from_env(env_file: str | None = None) -> Settings:
    """Read configuration; stale LLM settings never activate a removed route.

    Process variables override .env as usual. Removed-provider variables are
    ignored from either source, with names-only deprecation warnings so a
    preserved deployment environment cannot brick startup or expose secrets.
    """
    if env_file is not None:
        load_dotenv(env_file, override=False)
    else:
        for candidate in (PROJECT_DIR / ".env", Path.cwd() / ".env"):
            if candidate.is_file():
                load_dotenv(candidate, override=False)
                break
    ignored = [name for name in LEGACY_LLM_ENV_VARS if _env(name)]
    if ignored:
        logger.warning(
            "Removed LLM settings ignored: %s; configure only Gemini, AvalAI or OpenRouter",
            ", ".join(ignored),
        )
    retired_validity = [name for name in RETIRED_PLAN_ENV if _env(name)]
    if retired_validity:
        logger.warning(
            "Removed pack validity settings ignored: %s; purchased credit packs never expire",
            ", ".join(retired_validity),
        )

    primitives = Primitives(WORKER_ENV)
    return settings_from_domains(
        auth=AuthSettings.from_env(primitives, primitives.mode),
        asr=AsrSettings.from_env(primitives, primitives.mode),
        storage=StorageSettings.from_env(primitives, primitives.mode),
        limits=LimitSettings.from_env(primitives, primitives.mode),
        presentation=PresentationSettings.from_env(primitives, primitives.mode),
        notes=NoteSettings.from_env(primitives, primitives.mode),
        raw_text=RawTextSettings.from_env(primitives, primitives.mode),
        office=OfficeSettings.from_env(primitives, primitives.mode),
        payments=PaymentSettings.from_env(primitives, primitives.mode),
        learning=LearningSettings.from_env(primitives, primitives.mode),
        retention=RetentionSettings.from_env(primitives, primitives.mode),
        support=SupportSettings.from_env(primitives, primitives.mode),
        llm=LLMSettings.from_env(primitives, primitives.mode),
        workers=WorkerSettings.from_env(primitives, primitives.mode),
    )


#: Substrings that mark a problem as advisory: the application still runs correctly,
#: with reduced functionality. ``run()`` and the self-check only fail on the
#: rest.
ADVISORY_PROBLEMS = (
    "raw transcripts only",
    "does not support Persian",
    "no room for the transcript",
    "the note request will time out on a slow gateway",
    "will wait for a transcription slot",
    "will wait for a note-provider slot",
    "is short for a multi-hour lecture",
    "is not sold until the owner sets its Toman price",
    "the question request will time out on a slow gateway",
)


@dataclass(frozen=True, slots=True)
class ConfigDiagnostic:
    """Single configuration check outcome carrying its explicit severity."""

    message: str
    advisory: bool = False


ConfigCheckRule = Callable[[Settings], list[ConfigDiagnostic]]


def is_advisory(problem: str) -> bool:
    return any(marker in problem for marker in ADVISORY_PROBLEMS)


def _check_logging_settings(settings: Settings) -> list[ConfigDiagnostic]:
    from .logging_config import VALID_LOG_FORMATS, is_valid_log_level

    items: list[ConfigDiagnostic] = []
    if not is_valid_log_level(settings.log_level):
        items.append(
            ConfigDiagnostic(
                f"LOG_LEVEL={settings.log_level!r} is invalid; set it to one of "
                "DEBUG, INFO, WARNING, ERROR, or CRITICAL."
            )
        )
    if (settings.log_format or "").strip().lower() not in VALID_LOG_FORMATS:
        items.append(
            ConfigDiagnostic(
                f"LOG_FORMAT={settings.log_format!r} must be one of: "
                f"{', '.join(VALID_LOG_FORMATS)}."
            )
        )
    return items


def _check_note_settings(settings: Settings) -> list[ConfigDiagnostic]:
    items: list[ConfigDiagnostic] = []
    if not settings.note_configured:
        items.append(
            ConfigDiagnostic(
                "Note generation is not configured (NOTE_PROVIDERS / GEMINI_API_KEY / "
                "AVALAI_API_KEY / OPENROUTER_API_KEY); "
                "the application will deliver raw transcripts only.",
                advisory=True,
            )
        )
    configured_routes = note_routes(settings)
    for problem in note_route_problems(settings):
        items.append(ConfigDiagnostic(problem, advisory=True))
    for route in configured_routes:
        if route.slug == "openai_compatible":
            compat_problem = openai_compat_url_problem(route.base_url)
            if compat_problem:
                items.append(ConfigDiagnostic(compat_problem))
            continue
        if route.slug != "avalai":
            continue
        avalai_problem = avalai_main_api_problem(route.base_url)
        if avalai_problem:
            items.append(ConfigDiagnostic(avalai_problem))
    if configured_routes:
        llm_capacity = settings.llm_primary_max_in_flight + (
            settings.llm_fallback_max_in_flight * (len(configured_routes) - 1)
        )
        if llm_capacity < settings.note_concurrency:
            items.append(
                ConfigDiagnostic(
                    f"NOTE_CONCURRENCY={settings.note_concurrency} exceeds the configured "
                    f"note-provider capacity ({llm_capacity} in-flight slot(s) across "
                    f"{len(configured_routes)} route(s)); chunk requests from a single "
                    "job will wait for a note-provider slot and fail if none frees within "
                    f"LLM_SLOT_WAIT_TIMEOUT_SECONDS={settings.llm_slot_wait_timeout:.0f}. "
                    "Raise LLM_PRIMARY_MAX_IN_FLIGHT / LLM_FALLBACK_MAX_IN_FLIGHT, add a "
                    "fallback route to NOTE_PROVIDERS, or lower NOTE_CONCURRENCY.",
                    advisory=True,
                )
            )
    required_note_tokens = MIN_NOTE_INPUT_TOKENS + MIN_NOTE_PROMPT_TOKENS
    if settings.note_context_tokens - settings.note_max_output_tokens < required_note_tokens:
        items.append(
            ConfigDiagnostic(
                f"NOTE_CONTEXT_TOKENS={settings.note_context_tokens} leaves no room for the "
                f"transcript and system prompt in one note request (NOTE_MAX_OUTPUT_TOKENS="
                f"{settings.note_max_output_tokens}); lower NOTE_MAX_OUTPUT_TOKENS or raise "
                "NOTE_CONTEXT_TOKENS.",
                advisory=True,
            )
        )
    if settings.note_pack_target_chars > 0:
        chars_per_token = max(0.5, float(settings.llm_token_estimation_chars_per_token))
        expected_output_tokens = min(
            settings.note_max_output_tokens,
            max(1, int((settings.note_pack_target_chars / chars_per_token) * 1.6)),
        )
    else:
        expected_output_tokens = settings.note_max_output_tokens
    seconds_needed = (
        expected_output_tokens / MIN_NOTE_OUTPUT_TOKENS_PER_SECOND
    )
    if seconds_needed > settings.note_request_timeout:
        items.append(
            ConfigDiagnostic(
                f"NOTE_MAX_OUTPUT_TOKENS={settings.note_max_output_tokens} needs about "
                f"{seconds_needed:.0f}s of output at "
                f"{MIN_NOTE_OUTPUT_TOKENS_PER_SECOND:.0f} tokens/s, which is more than "
                f"NOTE_REQUEST_TIMEOUT_SECONDS={settings.note_request_timeout:.0f}; the note "
                "request will time out on a slow gateway. Lower NOTE_MAX_OUTPUT_TOKENS, raise "
                "NOTE_REQUEST_TIMEOUT_SECONDS, or lower NOTE_REASONING_EFFORT.",
                advisory=True,
            )
        )
    return items


def _check_media_deadlines(settings: Settings) -> list[ConfigDiagnostic]:
    media_floor = max(600.0, settings.presentation_max_total_duration / 12)
    if settings.media_timeout < media_floor:
        return [
            ConfigDiagnostic(
                f"MEDIA_TIMEOUT={settings.media_timeout:.0f}s is short for a multi-hour "
                f"lecture (PRESENTATION_MAX_TOTAL_DURATION="
                f"{settings.presentation_max_total_duration:.0f}s allows one); "
                f"media extraction would be killed at {settings.media_timeout:.0f}s. "
                "Raise MEDIA_TIMEOUT or lower PRESENTATION_MAX_TOTAL_DURATION.",
                advisory=True,
            )
        ]
    return []


def _check_tariff_overrides(settings: Settings) -> list[ConfigDiagnostic]:
    if not settings.plan_values:
        return []
    items: list[ConfigDiagnostic] = []
    optional_prices = {
        f"{spec.key}_{suffix}"
        for spec in PAID_PLAN_SPECS
        for suffix in ("price_toman", "original_price_toman")
    }
    for name, attribute, default in PLAN_ENV_FIELDS:
        value = settings.plan_values.get(attribute)
        if attribute in optional_prices and value is not None and value <= 0 and default <= 0:
            continue
        if value is None or value <= 0:
            items.append(
                ConfigDiagnostic(
                    f"{name}={value!r} is not a positive number; the built-in "
                    f"{attribute}={default} is used instead. Fix or remove {name}."
                )
            )
    for spec in PAID_PLAN_SPECS:
        original = settings.plan_values.get(f"{spec.key}_original_price_toman")
        sale = settings.plan_values.get(f"{spec.key}_price_toman")
        if sale is None or sale <= 0:
            items.append(
                ConfigDiagnostic(
                    f"{spec.env}_PRICE_TOMAN is not set; the {spec.credits}-credit pack "
                    f"({spec.code}) is not sold until the owner sets its Toman price.",
                    advisory=True,
                )
            )
        elif original is not None and original > 0 and original <= sale:
            items.append(
                ConfigDiagnostic(
                    f"{spec.env}_ORIGINAL_PRICE_TOMAN must exceed "
                    f"{spec.env}_PRICE_TOMAN; review the list and sale prices."
                )
            )
    return items


def _check_durable_job_settings(settings: Settings) -> list[ConfigDiagnostic]:
    items: list[ConfigDiagnostic] = []
    if settings.job_heartbeat_interval_seconds >= settings.job_lease_seconds:
        items.append(
            ConfigDiagnostic(
                "JOB_HEARTBEAT_INTERVAL_SECONDS "
                f"({settings.job_heartbeat_interval_seconds:g}) must be strictly less "
                f"than JOB_LEASE_SECONDS ({settings.job_lease_seconds:g}) so active "
                "durable workers can renew leases before expiration."
            )
        )
    elif settings.job_heartbeat_interval_seconds * 2.0 > settings.job_lease_seconds:
        items.append(
            ConfigDiagnostic(
                "JOB_HEARTBEAT_INTERVAL_SECONDS "
                f"({settings.job_heartbeat_interval_seconds:g}) exceeds half of "
                f"JOB_LEASE_SECONDS ({settings.job_lease_seconds:g}); a single slow "
                "heartbeat tick may cause premature lease recovery.",
                advisory=True,
            )
        )
    if settings.job_retry_max_seconds < settings.job_retry_base_seconds:
        items.append(
            ConfigDiagnostic(
                f"JOB_RETRY_MAX_SECONDS ({settings.job_retry_max_seconds:g}) must be "
                f">= JOB_RETRY_BASE_SECONDS ({settings.job_retry_base_seconds:g})."
            )
        )
    if settings.job_max_pending_per_user > settings.max_queued_jobs:
        items.append(
            ConfigDiagnostic(
                f"JOB_MAX_PENDING_PER_USER ({settings.job_max_pending_per_user}) "
                f"exceeds MAX_QUEUED_JOBS ({settings.max_queued_jobs}); a single user "
                "could saturate the entire global pending queue.",
                advisory=True,
            )
        )
    return items


def _check_asr_settings(settings: Settings) -> list[ConfigDiagnostic]:
    """ASR selections that would be skipped, and Deepgram set-ups without Persian."""
    from .asr.routing import asr_config_problems  # local: asr.routing imports config

    return [ConfigDiagnostic(problem, advisory=True) for problem in asr_config_problems(settings)]


def _check_question_settings(settings: Settings) -> list[ConfigDiagnostic]:
    """Question-generator grounding shares and its request budget."""
    from .question_grounding import threshold_problem

    items: list[ConfigDiagnostic] = []
    for env_name, attribute in (
        ("QUESTION_EVIDENCE_MATCH", "question_evidence_match"),
        ("QUESTION_ANSWER_OVERLAP", "question_answer_overlap"),
    ):
        problem = threshold_problem(env_name, getattr(settings, attribute))
        if problem:
            items.append(ConfigDiagnostic(problem + "; the question generator cannot start."))
    timeout = settings.question_request_timeout or settings.note_request_timeout
    seconds_needed = settings.question_max_output_tokens / MIN_NOTE_OUTPUT_TOKENS_PER_SECOND
    if timeout and seconds_needed > timeout:
        items.append(
            ConfigDiagnostic(
                f"QUESTION_MAX_OUTPUT_TOKENS={settings.question_max_output_tokens} needs about "
                f"{seconds_needed:.0f}s of output, more than the {timeout:.0f}s request deadline "
                "(QUESTION_REQUEST_TIMEOUT_SECONDS, else NOTE_REQUEST_TIMEOUT_SECONDS); "
                "the question request will time out on a slow gateway.",
                advisory=True,
            )
        )
    return items


#: Ordered validation pipeline (OCP: add a new rule without editing ``check``).
CONFIG_CHECK_RULES: tuple[ConfigCheckRule, ...] = (
    _check_logging_settings,
    _check_note_settings,
    _check_asr_settings,
    _check_media_deadlines,
    _check_tariff_overrides,
    _check_durable_job_settings,
    _check_question_settings,
)


def check_diagnostics(settings: Settings) -> list[ConfigDiagnostic]:
    """Structured configuration diagnostics preserving rule order and severity."""
    diagnostics: list[ConfigDiagnostic] = []
    for rule in CONFIG_CHECK_RULES:
        diagnostics.extend(rule(settings))
    return diagnostics


def check(settings: Settings) -> list[str]:
    """Human-readable application configuration problems; empty means ready."""
    return [item.message for item in check_diagnostics(settings)]


def check_web_diagnostics(settings: Settings) -> list[ConfigDiagnostic]:
    """Validate settings required by the web API and durable booklet workflow."""
    rules: tuple[ConfigCheckRule, ...] = (
        _check_logging_settings,
        _check_note_settings,
        _check_asr_settings,
        _check_tariff_overrides,
        _check_durable_job_settings,
        _check_question_settings,
    )
    return [diagnostic for rule in rules for diagnostic in rule(settings)]


def from_web_env(env_file: str | None = None) -> Settings:
    """Load standalone web and booklet-worker configuration."""
    settings = from_env(env_file)
    failures = [item.message for item in check_web_diagnostics(settings) if not item.advisory]
    if failures:
        raise ValueError("Invalid web configuration: " + " ".join(failures))
    return settings
