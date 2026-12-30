"""Characterization tests for the configuration surface (Phase 4).

These tests pin the *behaviour* of ``gamas.config.from_env`` and
``gamas.config.from_web_env`` before ``Settings`` is split into per-domain
settings objects. They are deliberately implementation-blind: for each
environment they snapshot every ``Settings`` attribute (through the public
dataclass field list) into a comparable dictionary, and they pin the exact
exception type/message and warning log lines for invalid input.

If a Phase 4 change alters a parsed value, a default, a clamp, the validation
order or an error message, one of these tests fails.

Run with ``-k characterization`` (see the marker below) or as a whole file::

    python -m pytest -q tests/test_settings_characterization.py

Snapshot regeneration is intentional friction: a change to a pinned value has
to be a reviewed edit of this file, never a silent update.
"""

from __future__ import annotations

import dataclasses
import logging
import os
from pathlib import Path
from unittest import mock

import pytest

from gamas import config
from gamas.config import Settings, from_env, from_web_env

pytestmark = pytest.mark.characterization

#: Every environment the characterization matrix runs, in a fixed order.
#:
#: ``env`` is the *complete* environment (``mock.patch.dict(..., clear=True)``),
#: so a developer's shell cannot leak into a snapshot. The file is always
#: ``/nonexistent`` so no repository or working-directory ``.env`` is loaded.
ENVIRONMENT_MATRIX: dict[str, dict[str, str]] = {
    # 1. Nothing configured at all: every default in one snapshot.
    "empty": {},
    # 2. A production-like deployment: real paths, logging, limits, admin ids,
    #    a real card, retention, worker/job tuning and one credentialed route.
    "production_like": {
        "ADMIN_IDS": "111, 222 ,333",
        "DB_PATH": "/srv/gamas/var/gamas.db",
        "TEMP_DIR": "/srv/gamas/var/tmp",
        "LOG_FILE": "/srv/gamas/var/log/gamas.log",
        "LOG_LEVEL": "warning",
        "LOG_FORMAT": "JSON",
        "LOG_MAX_BYTES": "10485760",
        "LOG_BACKUP_COUNT": "7",
        "MAX_FILE_SIZE": "500000000",
        "MAX_MEDIA_DURATION_SECONDS": "5400",
        "MAX_ACTIVE_JOBS": "6",
        "MAX_ACTIVE_JOBS_PER_USER": "3",
        "MAX_QUEUED_JOBS": "20",
        "MEDIA_WORKER_CONCURRENCY": "2",
        "MEDIA_TIMEOUT": "7200",
        "CONVERT_TIMEOUT": "1200",
        "TEMP_MIN_FREE_BYTES": "0",
        "DOWNLOAD_STALL_SECONDS": "120",
        "AUDIO_FORMAT_POLICY": "opus",
        "AUDIO_PREPROCESS": "0",
        "AUDIO_STEREO": "on",
        "PRESENTATION_MAX_CLIPS": "10",
        "PRESENTATION_MAX_TOTAL_DURATION": "1800",
        "PRESENTATION_INCLUDE_SLIDE_TEXT": "false",
        "NOTE_PROVIDERS": "gemini,avalai",
        "GEMINI_API_KEY": "gemini-secret",
        "NOTE_CONTEXT_TOKENS": "131072",
        "NOTE_MAX_OUTPUT_TOKENS": "8192",
        "NOTE_REQUEST_TIMEOUT_SECONDS": "600",
        "NOTE_CHUNK_CHARS": "32000",
        "NOTE_CONCURRENCY": "2",
        "NOTE_PACK_TARGET_CHARS": "8000",
        "NOTE_QUALITY_GATE": "warn",
        "NOTE_PDF_ENGINE": "reportlab",
        "NOTE_REASONING_EFFORT": "high",
        "NOTE_REPAIR_BUDGET": "6",
        "RAW_TEXT_PROFILE": "timestamped",
        "OFFICE_ENABLED": "1",
        "OFFICE_MAX_CHARS": "50000",
        "PAYMENT_CARD_NUMBER": "5022-2913 3290 6625",
        "PAYMENT_CARD_HOLDER": "holder",
        "PAYMENT_BANK_NAME": "bank",
        "RECEIPT_DIR": "/srv/gamas/private/receipts",
        "RECEIPT_RETENTION_DAYS": "30",
        "MAX_PAYMENT_RECEIPT_BYTES": "2000000",
        "TRANSCRIPT_RETENTION_DAYS": "30",
        "DOCUMENT_RETENTION_DAYS": "10",
        "LEARNING_RETENTION_DAYS": "10",
        "AUDIT_RETENTION_DAYS": "10",
        "HOLDS_RETENTION_DAYS": "10",
        "LIBRARY_MAX_ITEMS": "20",
        "SUPPORT_MAX_OPEN_TICKETS": "5",
        "QUIZ_COST_SECONDS_PER_QUESTION": "90",
        "OFFICE_COST_SECONDS_PER_PAGE": "600",
        "LEARNING_GLOBAL_CONCURRENCY": "3",
        "LEARNING_MAX_OUTPUT_TOKENS": "4096",
        "QUESTION_MAX_OUTPUT_TOKENS": "4096",
        "QUESTION_REQUEST_TIMEOUT_SECONDS": "120",
        "QUESTION_EVIDENCE_MATCH": "0.9",
        "QUESTION_ANSWER_OVERLAP": "0.5",
        "JOB_LEASE_SECONDS": "240",
        "JOB_HEARTBEAT_INTERVAL_SECONDS": "60",
        "JOB_POLL_INTERVAL_SECONDS": "1",
        "JOB_RECOVERY_INTERVAL_SECONDS": "15",
        "JOB_DEFAULT_MAX_ATTEMPTS": "5",
        "JOB_RETRY_BASE_SECONDS": "5",
        "JOB_RETRY_MAX_SECONDS": "120",
        "JOB_MAX_PENDING_PER_USER": "2",
        "JOB_MAX_PAYLOAD_BYTES": "131072",
        "JOB_SHUTDOWN_GRACE_SECONDS": "10",
        "PLAN_1000_PRICE_TOMAN": "123000",
        "PLAN_1000_ORIGINAL_PRICE_TOMAN": "150000",
    },
    # 3. Payments: a full card + retention + receipts; no LLM credential.
    "payments_only": {
        "ADMIN_IDS": "1",
        "PAYMENT_CARD_NUMBER": "6037 9977 1234 5678",
        "PAYMENT_CARD_HOLDER": "Payments",
        "PAYMENT_BANK_NAME": "Melli",
        "RECEIPT_DIR": "priv/receipts",
        "RECEIPT_RETENTION_DAYS": "120",
        "MAX_PAYMENT_RECEIPT_BYTES": "1048576",
        "TRANSCRIPT_RETENTION_DAYS": "365",
    },
    # 4. Gateway families that are read *outside* Settings by gamas.otp_delivery
    #    and the payment adapters: they must not influence Settings at all.
    "payment_gateways": {
        "GAMAS_PAYMENT_PROVIDER": "zibal",
        "GAMAS_PAYMENT_TIMEOUT_SECONDS": "45",
        "GAMAS_PAYMENT_CALLBACK_BASE_URL": "https://example.test/pay/callback",
        "ZARINPAL_MERCHANT_ID": "merchant",
        "ZARINPAL_SANDBOX": "1",
        "ZIBAL_MERCHANT": "zibal-merchant",
        "GAMAS_OTP_PROVIDER": "smtp",
        "GAMAS_OTP_SMTP_HOST": "smtp.example.test",
        "GAMAS_OTP_SMTP_PORT": "587",
    },
    # 5. All three approved note providers credentialed, with quirks the parser
    #    must heal: a Bearer prefix, an endpoint URL pasted as a base URL and an
    #    unknown slug inside NOTE_PROVIDERS.
    "llm_all_providers": {
        "ADMIN_IDS": "7",
        "NOTE_PROVIDERS": " openrouter , AVALAI,bogus,gemini,avalai",
        "AVALAI_API_KEY": "Bearer av-secret",
        "AVALAI_BASE_URL": "https://api.avalai.ir/v1/chat/completions",
        "AVALAI_MODEL": "custom-avalai-model",
        "GEMINI_API_KEY": "gemini-secret",
        "GEMINI_MODEL": "custom-gemini-model",
        "NOTE_GEMINI_THINKING_LEVEL": "HIGH",
        "OPENROUTER_API_KEY": "bearer or-secret",
        "OPENROUTER_BASE_URL": "https://openrouter.ai",
        "OPENROUTER_MODEL": "vendor/model",
        "NOTE_JSON_MODE": "true",
        "NOTE_STRUCTURED_OUTPUT": "no",
        "NOTE_OPENROUTER_THROUGHPUT": "0",
        "NOTE_COMPILE": "yes",
        "NOTE_COMPILE_PROVIDER": "GEMINI",
        "NOTE_GLOBAL_OUTLINE": "false",
        "NOTE_PROGRESSIVE_BOOKLET": "1",
        "NOTE_STRICT_GROUNDING": "on",
        "NOTE_COMPLETENESS_FILL": "off",
        "NOTE_ENABLE_DETERMINISTIC_FALLBACK": "0",
        "LLM_PRIMARY_MAX_IN_FLIGHT": "8",
        "LLM_FALLBACK_MAX_IN_FLIGHT": "4",
        "LLM_SLOT_WAIT_TIMEOUT_SECONDS": "120",
        "LLM_CONNECTOR_LIMIT": "16",
        "LLM_PREWARM": "false",
        "AVALAI_RPM_LIMIT": "0",
        "AVALAI_TPM_LIMIT": "0",
        "AVALAI_RPD_LIMIT": "500",
        "AVALAI_MAX_IN_FLIGHT": "8",
        "GEMINI_RPM_LIMIT": "60",
        "GEMINI_TPM_LIMIT": "1000000",
        "GEMINI_RPD_LIMIT": "1500",
        "GEMINI_MAX_IN_FLIGHT": "2",
        "OPENROUTER_RPM_LIMIT": "20",
        "OPENROUTER_TPM_LIMIT": "500000",
        "OPENROUTER_RPD_LIMIT": "0",
        "OPENROUTER_MAX_IN_FLIGHT": "4",
        "LLM_TOKEN_ESTIMATION_CHARS_PER_TOKEN": "2.5",
        "NOTE_TTFB_TIMEOUT_SECONDS": "15",
        "NOTE_UNKNOWN_MODEL_CONTEXT_TOKENS": "65536",
        "NOTE_UNKNOWN_MODEL_MAX_OUTPUT_TOKENS": "8192",
        "NOTE_CAPACITY_SAFETY_TOKENS": "1024",
        "NOTE_COMPILE_MAX_OUTPUT_TOKENS": "4096",
        "NOTE_REPAIR_MAX_OUTPUT_TOKENS": "2048",
        "NOTE_COMPILE_MAX_CHARS": "500000",
    },
    # 6. Legacy/removed provider variables: ignored, warned about by *name* only
    #    and never allowed to configure a route.
    "legacy_llm": {
        "ADMIN_IDS": "1",
        "NOTE_PROVIDER": "nara",
        "NOTE_API_KEY": "legacy-secret",
        "NOTE_BASE_URL": "https://legacy.invalid/v1",
        "NOTE_MODEL": "legacy-model",
        "NARA_API_KEY": "nara-secret",
        "DEEPSEEK_API_KEY": "deepseek-secret",
        "GROQ_API_KEY": "groq-secret",
        "CEREBRAS_API_KEY": "cerebras-secret",
        "ANTHROPIC_API_KEY": "anthropic-secret",
        "OPENAI_API_KEY": "openai-secret",
        "NOTE_GEMINI_THINKING_BUDGET": "24576",
        "NOTE_HEDGE_AFTER_SECONDS": "30",
        "GEMINI_API_KEY": "dedicated-gemini-key",
    },
    # 7. Values that are invalid, negative, non-numeric, empty or out-of-range:
    #    every parser clamps or falls back instead of raising.
    "invalid_values": {
        "ADMIN_IDS": "-1,abc, 0, 5, 5",
        "DB_PATH": "   ",
        "TEMP_DIR": "",
        "LOG_FILE": "-",
        "LOG_LEVEL": "   ",
        "LOG_FORMAT": "  ",
        "LOG_MAX_BYTES": "not-an-int",
        "LOG_BACKUP_COUNT": "0",
        "MAX_FILE_SIZE": "10",
        "MAX_MEDIA_DURATION_SECONDS": "999999",
        "MAX_ACTIVE_JOBS": "1000",
        "MAX_ACTIVE_JOBS_PER_USER": "0",
        "MAX_QUEUED_JOBS": "0",
        "MEDIA_TIMEOUT": "nan",
        "CONVERT_TIMEOUT": "inf",
        "DOWNLOAD_STALL_SECONDS": "1",
        "AUDIO_FORMAT_POLICY": "flac",
        "AUDIO_PREPROCESS": "maybe",
        "PRESENTATION_MAX_CLIPS": "-4",
        "NOTE_PROVIDERS": " , ,",
        "NOTE_CONTEXT_TOKENS": "1",
        "NOTE_MODE": "compressed",
        "NOTE_MAX_OUTPUT_TOKENS": "0",
        "NOTE_REQUEST_TIMEOUT_SECONDS": "99999",
        "NOTE_CHUNK_CHARS": "999999999",
        "NOTE_PACK_TARGET_CHARS": "-7",
        "NOTE_CONCURRENCY": "99",
        "NOTE_REASONING_EFFORT": "turbo",
        "NOTE_QUALITY_GATE": "ignore",
        "NOTE_PDF_ENGINE": "latex",
        "NOTE_GEMINI_THINKING_LEVEL": "extreme",
        "NOTE_REPAIR_BUDGET": "99",
        "NOTE_COMPILE_PROVIDER": "bogus",
        "RAW_TEXT_PROFILE": "weird",
        "RAW_FALLBACK_FILE_CHARS": "5",
        "OFFICE_MAX_SLIDES": "-1",
        "OFFICE_MIN_INTERVAL_SECONDS": "-30",
        "PAYMENT_CARD_NUMBER": "aaaa-1234",
        "RECEIPT_RETENTION_DAYS": "0",
        "MAX_PAYMENT_RECEIPT_BYTES": "1",
        "TRANSCRIPT_RETENTION_DAYS": "99999",
        "LIBRARY_MAX_ITEMS": "0",
        "LLM_PRIMARY_MAX_IN_FLIGHT": "0",
        "LLM_TOKEN_ESTIMATION_CHARS_PER_TOKEN": "0.1",
        "AVALAI_RPM_LIMIT": "-5",
        "AVALAI_TPM_LIMIT": "999999999999",
        "GEMINI_MAX_IN_FLIGHT": "1000",
        "OPENROUTER_RPD_LIMIT": "99999999",
        "JOB_LEASE_SECONDS": "1",
        "JOB_HEARTBEAT_INTERVAL_SECONDS": "99999",
        "JOB_POLL_INTERVAL_SECONDS": "0.0001",
        "JOB_RETRY_BASE_SECONDS": "-1",
        "QUIZ_COST_SECONDS_PER_QUESTION": "0",
        "SUPPORT_TICKET_COOLDOWN_SECONDS": "99999999",
        "DEDUP_WINDOW_SECONDS": "-4",
        "PLAN_1000_PRICE_TOMAN": "not-a-number",
        "PLAN_1000_ORIGINAL_PRICE_TOMAN": "0",
    },
    # 8. Free/local providers only (a private OpenAI-compatible proxy on
    #    localhost) with every worker/queue knob set to its floor.
    "local_workers": {
        "ADMIN_IDS": "42",
        "MAX_ACTIVE_JOBS": "1",
        "MAX_QUEUED_JOBS": "1",
        "MEDIA_WORKER_CONCURRENCY": "1",
        "OFFICE_JOB_CONCURRENCY": "1",
        "LEARNING_CHUNK_CONCURRENCY": "1",
        "LEARNING_GLOBAL_CONCURRENCY": "1",
        "DEDUP_WINDOW_SECONDS": "0",
        "TEMP_MIN_FREE_BYTES": "0",
        "LLM_SLOT_WAIT_TIMEOUT_SECONDS": "0",
        "MAX_CONCURRENT_DOWNLOADS": "1",
        "MAX_CONCURRENT_UPLOADS": "1",
        "AVALAI_API_KEY": "local-key",
        "AVALAI_BASE_URL": "http://127.0.0.1:8080",
        "AVALAI_MODEL": "local-model",
        "AUDIO_PREPROCESS": "false",
        "OFFICE_ENABLED": "false",
    },
    # 9. Blank environment *values* (present but empty) versus the variable
    #    being absent: both must fall back to the defaults.
    "blank_values": {
        "ADMIN_IDS": "",
        "DB_PATH": "",
        "TEMP_DIR": "",
        "LOG_FILE": "",
        "LOG_LEVEL": "",
        "LOG_FORMAT": "",
        "NOTE_PROVIDERS": "",
        "GEMINI_API_KEY": "gemini-secret",
        "GEMINI_API_KEY_ALIAS": "",
        "PAYMENT_CARD_NUMBER": "",
        "AUDIO_FORMAT_POLICY": "",
        "NOTE_QUALITY_GATE": "",
        "NOTE_PDF_ENGINE": "",
    },
    # 10. Whitespace padding and mixed case around every string-typed value.
    "padded_strings": {
        "ADMIN_IDS": "  5,6  ",
        "LOG_LEVEL": "  dEbUg  ",
        "LOG_FORMAT": "  Pretty  ",
        "AUDIO_FORMAT_POLICY": "  OPUS  ",
        "NOTE_QUALITY_GATE": "  WARN  ",
        "NOTE_PDF_ENGINE": "  REPORTLAB  ",
        "RAW_TEXT_PROFILE": "  Timestamped ",
        "NOTE_REASONING_EFFORT": "  ULTRA  ",
        "NOTE_GEMINI_THINKING_LEVEL": "  Medium  ",
        "NOTE_COMPILE_PROVIDER": " AvalAI ",
        "GEMINI_MODEL": "  padded-model  ",
        "AVALAI_MODEL": "  padded-avalai  ",
        "OPENROUTER_MODEL": "  padded-or  ",
        "PAYMENT_CARD_HOLDER": "  holder  ",
        "PAYMENT_BANK_NAME": "  bank  ",
        "GEMINI_API_KEY": "  padded-gemini-key  ",
    },
}


def _snapshot_value(value: object) -> object:
    """A comparable, printable snapshot of one attribute value."""
    if isinstance(value, frozenset):
        return ("frozenset", tuple(sorted(value)))
    if isinstance(value, tuple):
        return ("tuple", tuple(value))
    if isinstance(value, Path):
        return ("path", str(value))
    if isinstance(value, dict):
        return ("dict", tuple(sorted(value.items())))
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise AssertionError(f"unhandled Settings attribute type: {type(value)!r}")


def settings_snapshot(settings: Settings) -> dict[str, object]:
    """Every dataclass attribute of ``settings`` as a comparable dict."""
    return {
        item.name: _snapshot_value(getattr(settings, item.name))
        for item in dataclasses.fields(settings)
    }


def load(environment: dict[str, str]) -> Settings:
    with mock.patch.dict(os.environ, environment, clear=True):
        return from_env(env_file="/nonexistent")


def load_with_warnings(environment: dict[str, str]) -> tuple[Settings, list[str]]:
    """``from_env`` plus the rendered ``gamas.config`` WARNING+ lines."""
    records: list[str] = []

    class _Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    handler = _Collect(level=logging.WARNING)
    target = logging.getLogger("gamas.config")
    target.addHandler(handler)
    previous_level = target.level
    target.setLevel(logging.DEBUG)
    try:
        settings = load(environment)
    finally:
        target.removeHandler(handler)
        target.setLevel(previous_level)
    return settings, records


# --------------------------------------------------------------------------
# 1. The default (empty) environment, attribute by attribute.
# --------------------------------------------------------------------------
#: The full default snapshot. Every attribute is pinned explicitly so a
#: changed default, type or path anchor fails loudly.
EXPECTED_DEFAULT_SNAPSHOT: dict[str, object] = {
    "admin_ids": ("frozenset", ()),
    "db_path": ("path", str(config.PROJECT_DIR / "data/gamas_v3.db")),
    "temp_dir": ("path", str(config.PROJECT_DIR / "data/tmp")),
    "log_file": None,
    "log_level": "INFO",
    "log_format": "plain",
    "log_max_bytes": 5 * 1024 * 1024,
    "log_backup_count": 5,
    "max_file_size": 1024**3,
    "max_media_duration_seconds": 7200.0,
    "max_active_jobs": 3,
    "max_active_jobs_per_user": 2,
    "max_queued_jobs": 8,
    "media_worker_concurrency": 1,
    "media_timeout": 3600.0,
    "convert_timeout": 600.0,
    "temp_min_free_bytes": 64 * 1024**2,
    "download_stall_seconds": 300.0,
    "presentation_max_clips": 50,
    "presentation_max_total_duration": 7200.0,
    "presentation_max_unpacked_bytes": 1024**3,
    "presentation_max_temp_bytes": 2 * 1024**3,
    "presentation_min_clip_seconds": 0.5,
    "presentation_silence_seconds": 0.25,
    "presentation_wav_limit_bytes": 1024**3,
    "presentation_include_slide_text": True,
    "presentation_include_video_audio": True,
    "presentation_include_unreferenced_media": False,
    "audio_format_policy": "auto",
    "note_providers": ("tuple", ("avalai", "gemini", "openrouter")),
    "openrouter_api_key": "",
    "openrouter_base_url": "https://openrouter.ai/api/v1",
    "openrouter_model": "nvidia/nemotron-3.5-super-vl:free",
    "gemini_api_key": "",
    "gemini_model": "gemini-3.5-flash-lite",
    "avalai_api_key": "",
    "avalai_base_url": "https://api.avalai.ir/v1",
    "avalai_model": "deepseek-v4.1-flash",
    "gemini_thinking_level": "minimal",
    "note_context_tokens": 262144,
    "note_mode": "full",
    "note_max_output_tokens": 65536,
    "note_request_timeout": 1200.0,
    "note_json_mode": False,
    "note_chunk_chars": 64000,
    "note_concurrency": 3,
    "note_compile": False,
    "note_global_outline": True,
    "note_compile_max_chars": 0,
    "note_reasoning_effort": "",
    "note_strict_grounding": False,
    "note_quality_gate": "repair",
    "note_openrouter_throughput": True,
    "note_structured_output": True,
    "note_progressive_booklet": False,
    "note_compile_provider": "",
    "raw_text_profile": "plain",
    "raw_fallback_file_chars": 100_000,
    "raw_fallback_max_files": 8,
    "office_enabled": True,
    "office_max_input_bytes": 1_000_000,
    "office_max_chars": 100_000,
    "office_max_slides": 0,
    "office_min_interval_seconds": 10.0,
    "payment_card_number": "",
    "payment_card_holder": "",
    "payment_bank_name": "",
    "receipt_dir": ("path", str(config.PROJECT_DIR / "data/receipts")),
    "receipt_retention_days": 90,
    "max_payment_receipt_bytes": 5 * 1024 * 1024,
    "transcript_retention_days": 0,
    "payment_sheba": "",
    "payment_methods": ("tuple", ("gateway", "card")),
    "max_concurrent_downloads": 2,
    "max_concurrent_uploads": 2,
    "download_timeout": 900.0,
    "upload_timeout": 600.0,
    "llm_primary_max_in_flight": 3,
    "llm_fallback_max_in_flight": 1,
    "llm_slot_wait_timeout": 300.0,
    "avalai_rpm_limit": 35,
    "avalai_tpm_limit": 750000,
    "avalai_rpd_limit": 0,
    "avalai_max_in_flight": 3,
    "gemini_rpm_limit": 0,
    "gemini_tpm_limit": 0,
    "gemini_rpd_limit": 0,
    "gemini_max_in_flight": 1,
    "openrouter_rpm_limit": 10,
    "openrouter_tpm_limit": 0,
    "openrouter_rpd_limit": 15,
    "openrouter_max_in_flight": 1,
    "openai_compatible_rpm_limit": 0,
    "openai_compatible_tpm_limit": 0,
    "openai_compatible_rpd_limit": 0,
    "openai_compatible_max_in_flight": 2,
    "llm_token_estimation_chars_per_token": 2.4,
    "dedup_window_seconds": 120.0,
    "office_job_concurrency": 2,
    "library_max_items": 50,
    "doc_max_bytes": 1024**3,
    "doc_unpacked_max_bytes": 1024**3,
    "support_max_open_tickets": 3,
    "support_ticket_cooldown_seconds": 600,
    "audio_preprocess": True,
    "audio_stereo": False,
    "asr_media_dir": ("path", str(config.PROJECT_DIR / "data/media_audio")),
    "asr_providers": ("tuple", ()),
    "asr_provider_weights": (
        "dict",
        (("deepgram", 5.0), ("speechmatics", 2.0), ("tinyasr", 3.0)),
    ),
    "tinyasr_enabled": False,
    "tinyasr_model_dir": ("path", str(config.PROJECT_DIR / "data/tinyasr_models")),
    "tinyasr_threads": 2,
    "tinyasr_batch_size": 1,
    "tinyasr_max_duration_seconds": 1800.0,
    "deepgram_enabled": False,
    "deepgram_api_key": "",
    "deepgram_base_url": "https://api.deepgram.com",
    # nova-3: Deepgram's Nova-2 has no Persian (fa) support.
    "deepgram_model": "nova-3",
    "speechmatics_enabled": False,
    "speechmatics_api_key": "",
    "speechmatics_base_url": "https://eu1.asr.api.speechmatics.com/v2",
    "speechmatics_operating_point": "enhanced",
    "asr_allow_external_transfer": False,
    "asr_consent_required": True,
    "asr_external_request_timeout": 1800.0,
    "asr_ambiguous_outcome_timeout": 300.0,
    "asr_retry_base_seconds": 30.0,
    "asr_retry_max_seconds": 1800.0,
    "asr_retry_max_attempts": 3,
    "asr_chunk_size_bytes": 8388608,
    "asr_min_free_bytes": 268435456,
    "asr_max_concurrent_uploads": 2,
    "asr_max_file_size_bytes": 524288000,
    "asr_retained_audio_days": 0,
    "asr_provider": "",
    "asr_fallback": ("tuple", ()),
    "deepgram_timeout": 0.0,
    "speechmatics_timeout": 0.0,
    "document_max_file_size_bytes": 52428800,
    "document_max_pages": 500,
    "document_max_chars": 600000,
    "document_extract_timeout": 300.0,
    "llm_provider": "",
    "llm_fallback": ("tuple", ()),
    "openai_compat_api_key": "",
    "openai_compat_base_url": "",
    "openai_compat_model": "",
    "openai_compat_headers": ("tuple", ()),
    "openai_compat_timeout": 0.0,
    "openai_compat_structured_output": "json_object",
    "openai_compat_context_tokens": 0,
    "openai_compat_max_output_tokens": 0,
    "quiz_cost_seconds_per_question": 60,
    "office_cost_seconds_per_page": 900,
    "quiz_max_active_hours": 6,
    "quiz_max_sessions_per_hour": 3,
    "learning_chunk_concurrency": 1,
    "learning_global_concurrency": 2,
    "learning_max_output_tokens": 8192,
    "question_max_output_tokens": 8192,
    "question_request_timeout": 0.0,
    "question_evidence_match": 0.85,
    "question_answer_overlap": 0.6,
    "booklet_export_keep": 5,
    "editor_writes_per_minute": 120,
    "document_retention_days": 0,
    "learning_retention_days": 0,
    "audit_retention_days": 0,
    "holds_retention_days": 0,
    "plan_values": (
        "dict",
        (
            ("free_plan_credits", 600),
            ("plan_10000_credits", 10000),
            ("plan_10000_original_price_toman", 0),
            ("plan_10000_price_toman", 0),
            ("plan_1000_credits", 1000),
            ("plan_1000_original_price_toman", 0),
            ("plan_1000_price_toman", 0),
        ),
    ),
    "llm_connector_limit": 32,
    "llm_connector_limit_per_host": 8,
    "llm_connector_ttl_dns_cache": 300,
    "llm_connector_keepalive": 300,
    "llm_prewarm": True,
    "note_ttfb_timeout": 60.0,
    "note_pack_target_chars": 12000,
    "office_ai_concurrency": 3,
    "note_unknown_model_context_tokens": 32768,
    "note_unknown_model_max_output_tokens": 4096,
    "note_capacity_safety_tokens": 512,
    "note_compile_max_output_tokens": 4096,
    "note_repair_max_output_tokens": 4096,
    "note_completeness_fill": True,
    "note_repair_budget": 4,
    "note_enable_deterministic_fallback": True,
    "note_pdf_engine": "typst",
    "job_lease_seconds": 120.0,
    "job_heartbeat_interval_seconds": 30.0,
    "job_poll_interval_seconds": 2.0,
    "job_recovery_interval_seconds": 30.0,
    "job_default_max_attempts": 3,
    "job_retry_base_seconds": 10.0,
    "job_retry_max_seconds": 300.0,
    "job_max_pending_per_user": 3,
    "job_max_payload_bytes": 65536,
    "job_shutdown_grace_seconds": 30.0,
}

#: Tariff overrides each environment must produce, merged over the defaults
#: (``plan_values`` is one mapping, so it is pinned key by key).
EXPECTED_PLAN_OVERRIDES: dict[str, dict[str, int]] = {
    "production_like": {
        "plan_1000_original_price_toman": 150000,
        "plan_1000_price_toman": 123000,
    },
    # An unparsable tariff string falls back to the default (0 = not sold) and
    # an explicit zero survives into the snapshot; ``check()`` reports both.
    "invalid_values": {
        "plan_1000_original_price_toman": 0,
    },
}


def expected_snapshot(name: str) -> dict[str, object]:
    """The pinned snapshot for one environment: defaults + documented overrides."""
    expected = dict(EXPECTED_DEFAULT_SNAPSHOT)
    expected.update(EXPECTED_OVERRIDES[name])
    if name in EXPECTED_PLAN_OVERRIDES:
        plans = dict(expected["plan_values"][1])
        plans.update(EXPECTED_PLAN_OVERRIDES[name])
        expected["plan_values"] = ("dict", tuple(sorted(plans.items())))
    return expected


#: The minimum number of environments the characterization matrix must cover.
MINIMUM_ENVIRONMENTS = 8


def test_matrix_covers_at_least_eight_environments() -> None:
    assert len(ENVIRONMENT_MATRIX) >= MINIMUM_ENVIRONMENTS


def test_default_snapshot_covers_every_settings_attribute() -> None:
    """The pinned snapshot and the dataclass field list cannot drift apart."""
    field_names = {item.name for item in dataclasses.fields(Settings)}
    assert set(EXPECTED_DEFAULT_SNAPSHOT) == field_names


# --------------------------------------------------------------------------
# 2. The empty environment matches the pinned default snapshot exactly.
# --------------------------------------------------------------------------
def test_empty_environment_matches_the_pinned_default_snapshot() -> None:
    settings = load({})
    assert settings_snapshot(settings) == EXPECTED_DEFAULT_SNAPSHOT


@pytest.mark.parametrize("name", sorted(ENVIRONMENT_MATRIX))
def test_environment_parses_without_raising(name: str) -> None:
    """Every characterized environment is accepted (invalid values clamp)."""
    settings = load(ENVIRONMENT_MATRIX[name])
    snapshot = settings_snapshot(settings)
    assert set(snapshot) == set(EXPECTED_DEFAULT_SNAPSHOT)


# --------------------------------------------------------------------------
# 3. Frozen per-environment snapshots for the non-trivial environments.
# --------------------------------------------------------------------------
#: Values each environment must produce; listed per attribute so a diff names
#: the exact setting that changed. Unlisted attributes keep their defaults.
EXPECTED_OVERRIDES: dict[str, dict[str, object]] = {
    "production_like": {
        "admin_ids": ("frozenset", (111, 222, 333)),
        "db_path": ("path", "/srv/gamas/var/gamas.db"),
        "temp_dir": ("path", "/srv/gamas/var/tmp"),
        "log_file": ("path", "/srv/gamas/var/log/gamas.log"),
        "log_level": "WARNING",
        "log_format": "json",
        "log_max_bytes": 10485760,
        "log_backup_count": 7,
        "max_file_size": 500000000,
        "max_media_duration_seconds": 5400.0,
        "max_active_jobs": 6,
        "max_active_jobs_per_user": 3,
        "max_queued_jobs": 20,
        "media_worker_concurrency": 2,
        "media_timeout": 7200.0,
        "convert_timeout": 1200.0,
        "temp_min_free_bytes": 0,
        "download_stall_seconds": 120.0,
        "audio_format_policy": "opus",
        "audio_preprocess": False,
        "audio_stereo": True,
        "presentation_max_clips": 10,
        "presentation_max_total_duration": 1800.0,
        "presentation_include_slide_text": False,
        "note_providers": ("tuple", ("gemini", "avalai")),
        "gemini_api_key": "gemini-secret",
        "note_context_tokens": 131072,
        "note_max_output_tokens": 8192,
        "note_request_timeout": 600.0,
        "note_chunk_chars": 32000,
        "note_concurrency": 2,
        "note_pack_target_chars": 8000,
        "note_quality_gate": "warn",
        "note_pdf_engine": "reportlab",
        "note_reasoning_effort": "high",
        "note_repair_budget": 6,
        "raw_text_profile": "timestamped",
        "office_enabled": True,
        "office_max_chars": 50000,
        "payment_card_number": "5022291332906625",
        "payment_card_holder": "holder",
        "payment_bank_name": "bank",
        "receipt_dir": ("path", "/srv/gamas/private/receipts"),
        "receipt_retention_days": 30,
        "max_payment_receipt_bytes": 2000000,
        "transcript_retention_days": 30,
        "document_retention_days": 10,
        "learning_retention_days": 10,
        "audit_retention_days": 10,
        "holds_retention_days": 10,
        "library_max_items": 20,
        "support_max_open_tickets": 5,
        "quiz_cost_seconds_per_question": 90,
        "office_cost_seconds_per_page": 600,
        "learning_global_concurrency": 3,
        "learning_max_output_tokens": 4096,
        "question_max_output_tokens": 4096,
        "question_request_timeout": 120.0,
        "question_evidence_match": 0.9,
        "question_answer_overlap": 0.5,
        "job_lease_seconds": 240.0,
        "job_heartbeat_interval_seconds": 60.0,
        "job_poll_interval_seconds": 1.0,
        "job_recovery_interval_seconds": 15.0,
        "job_default_max_attempts": 5,
        "job_retry_base_seconds": 5.0,
        "job_retry_max_seconds": 120.0,
        "job_max_pending_per_user": 2,
        "job_max_payload_bytes": 131072,
        "job_shutdown_grace_seconds": 10.0,
    },
    "legacy_llm": {
        "admin_ids": ("frozenset", (1,)),
        "gemini_api_key": "dedicated-gemini-key",
        "note_providers": ("tuple", ("avalai", "gemini", "openrouter")),
        "note_reasoning_effort": "",
        "gemini_thinking_level": "minimal",
    },
    "padded_strings": {
        "admin_ids": ("frozenset", (5, 6)),
        "log_level": "DEBUG",
        "log_format": "pretty",
        "audio_format_policy": "opus",
        "note_quality_gate": "warn",
        "note_pdf_engine": "reportlab",
        "raw_text_profile": "timestamped",
        # ``ultra`` is the documented alias of ``max``.
        "note_reasoning_effort": "max",
        "gemini_thinking_level": "medium",
        "note_compile_provider": "avalai",
        "gemini_model": "padded-model",
        "avalai_model": "padded-avalai",
        "openrouter_model": "padded-or",
        "payment_card_holder": "holder",
        "payment_bank_name": "bank",
        "gemini_api_key": "padded-gemini-key",
    },
    "invalid_values": {
        # ``abc`` and a negative id are dropped; duplicates collapse.
        "admin_ids": ("frozenset", (5,)),
        "db_path": ("path", str(config.PROJECT_DIR / "data/gamas_v3.db")),
        "temp_dir": ("path", str(config.PROJECT_DIR / "data/tmp")),
        "log_file": None,
        "log_level": "INFO",
        "log_format": "plain",
        "log_max_bytes": 5 * 1024 * 1024,
        "log_backup_count": 1,
        "max_file_size": 1024,
        "max_media_duration_seconds": 12 * 60 * 60.0,
        "max_active_jobs": 32,
        "max_active_jobs_per_user": 1,
        "max_queued_jobs": 1,
        "media_timeout": 3600.0,
        "convert_timeout": 600.0,
        "download_stall_seconds": 30.0,
        "audio_format_policy": "auto",
        "audio_preprocess": False,
        "presentation_max_clips": 1,
        "note_providers": ("tuple", ()),
        "note_context_tokens": 2048,
        "note_mode": "full",
        "note_max_output_tokens": 256,
        "note_request_timeout": 3600.0,
        "note_chunk_chars": 200_000,
        "note_pack_target_chars": 0,
        "note_concurrency": 8,
        "note_reasoning_effort": "",
        "note_quality_gate": "repair",
        "note_pdf_engine": "typst",
        "gemini_thinking_level": "minimal",
        "note_repair_budget": 8,
        "note_compile_provider": "",
        "raw_text_profile": "plain",
        "raw_fallback_file_chars": 1000,
        "office_max_slides": 0,
        "office_min_interval_seconds": 0.0,
        "payment_card_number": "1234",
        "receipt_retention_days": 1,
        "max_payment_receipt_bytes": 1024,
        "transcript_retention_days": 3650,
        "library_max_items": 1,
        "llm_primary_max_in_flight": 1,
        "llm_token_estimation_chars_per_token": 0.5,
        "avalai_rpm_limit": 0,
        "avalai_tpm_limit": 100000000,
        "gemini_max_in_flight": 64,
        "openrouter_rpd_limit": 1000000,
        "job_lease_seconds": 10.0,
        "job_heartbeat_interval_seconds": 1800.0,
        "job_poll_interval_seconds": 0.1,
        "job_retry_base_seconds": 0.0,
        "quiz_cost_seconds_per_question": 1,
        "support_ticket_cooldown_seconds": 86400,
        "dedup_window_seconds": 0.0,
    },
    "llm_all_providers": {
        "admin_ids": ("frozenset", (7,)),
        # Order kept, duplicates dropped, unknown slug refused; OpenRouter last.
        "note_providers": ("tuple", ("openrouter", "avalai", "gemini")),
        "avalai_api_key": "av-secret",
        "avalai_base_url": "https://api.avalai.ir/v1",
        "avalai_model": "custom-avalai-model",
        "gemini_api_key": "gemini-secret",
        "gemini_model": "custom-gemini-model",
        "gemini_thinking_level": "high",
        "openrouter_api_key": "or-secret",
        "openrouter_base_url": "https://openrouter.ai/api/v1",
        "openrouter_model": "vendor/model",
        "note_json_mode": True,
        "note_structured_output": False,
        "note_openrouter_throughput": False,
        "note_compile": True,
        "note_compile_provider": "gemini",
        "note_global_outline": False,
        "note_progressive_booklet": True,
        "note_strict_grounding": True,
        "note_completeness_fill": False,
        "note_enable_deterministic_fallback": False,
        "llm_primary_max_in_flight": 8,
        "llm_fallback_max_in_flight": 4,
        "llm_slot_wait_timeout": 120.0,
        "llm_connector_limit": 16,
        "llm_prewarm": False,
        "avalai_rpm_limit": 0,
        "avalai_tpm_limit": 0,
        "avalai_rpd_limit": 500,
        "avalai_max_in_flight": 8,
        "gemini_rpm_limit": 60,
        "gemini_tpm_limit": 1000000,
        "gemini_rpd_limit": 1500,
        "gemini_max_in_flight": 2,
        "openrouter_rpm_limit": 20,
        "openrouter_tpm_limit": 500000,
        "openrouter_rpd_limit": 0,
        "openrouter_max_in_flight": 4,
        "llm_token_estimation_chars_per_token": 2.5,
        "note_ttfb_timeout": 15.0,
        "note_unknown_model_context_tokens": 65536,
        "note_unknown_model_max_output_tokens": 8192,
        "note_capacity_safety_tokens": 1024,
        "note_compile_max_output_tokens": 4096,
        "note_repair_max_output_tokens": 2048,
        "note_compile_max_chars": 500000,
    },
    "blank_values": {
        "admin_ids": ("frozenset", ()),
        "db_path": ("path", str(config.PROJECT_DIR / "data/gamas_v3.db")),
        "temp_dir": ("path", str(config.PROJECT_DIR / "data/tmp")),
        "log_file": None,
        "log_level": "INFO",
        "log_format": "plain",
        "note_providers": ("tuple", ("avalai", "gemini", "openrouter")),
        "gemini_api_key": "gemini-secret",
        "payment_card_number": "",
        "audio_format_policy": "auto",
        "note_quality_gate": "repair",
        "note_pdf_engine": "typst",
    },
    "local_workers": {
        "admin_ids": ("frozenset", (42,)),
        "max_active_jobs": 1,
        "max_queued_jobs": 1,
        "office_job_concurrency": 1,
        "learning_chunk_concurrency": 1,
        "learning_global_concurrency": 1,
        "dedup_window_seconds": 0.0,
        "temp_min_free_bytes": 0,
        "llm_slot_wait_timeout": 0.0,
        "max_concurrent_downloads": 1,
        "max_concurrent_uploads": 1,
        "avalai_api_key": "local-key",
        # A bare origin gains the documented ``/v1`` prefix.
        "avalai_base_url": "http://127.0.0.1:8080/v1",
        "avalai_model": "local-model",
        "audio_preprocess": False,
        "office_enabled": False,
    },
    "payments_only": {
        "admin_ids": ("frozenset", (1,)),
        "payment_card_number": "6037997712345678",
        "payment_card_holder": "Payments",
        "payment_bank_name": "Melli",
        "receipt_dir": ("path", str(config.PROJECT_DIR / "priv/receipts")),
        "receipt_retention_days": 120,
        "max_payment_receipt_bytes": 1048576,
        "transcript_retention_days": 365,
    },
    "payment_gateways": {
        # Gateway families are read *outside* Settings: nothing may leak in.
        "admin_ids": ("frozenset", ()),
    },
}


@pytest.mark.parametrize("name", sorted(EXPECTED_OVERRIDES))
def test_environment_produces_the_pinned_overrides(name: str) -> None:
    """Snapshots every attribute; any unintended change is reported by name."""
    settings = load(ENVIRONMENT_MATRIX[name])
    actual = settings_snapshot(settings)
    expected = expected_snapshot(name)
    differences = {
        attribute: (expected[attribute], actual[attribute])
        for attribute in expected
        if expected[attribute] != actual[attribute]
    }
    assert differences == {}, differences


@pytest.mark.parametrize("name", sorted(EXPECTED_OVERRIDES))
def test_every_environment_snapshot_is_stable_across_calls(name: str) -> None:
    """Parsing twice yields equal settings (no hidden global state)."""
    environment = ENVIRONMENT_MATRIX[name]
    assert settings_snapshot(load(environment)) == settings_snapshot(load(environment))


# --------------------------------------------------------------------------
# 4. Invalid input: exception types and messages, pinned exactly.
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("environment", "message"),
    [
        (
            {"JOB_LEASE_SECONDS": "20", "JOB_HEARTBEAT_INTERVAL_SECONDS": "30"},
            "Invalid web configuration: JOB_HEARTBEAT_INTERVAL_SECONDS (30) must be "
            "strictly less than JOB_LEASE_SECONDS (20) so active durable workers can "
            "renew leases before expiration.",
        ),
        (
            {"JOB_RETRY_BASE_SECONDS": "100", "JOB_RETRY_MAX_SECONDS": "50"},
            "Invalid web configuration: JOB_RETRY_MAX_SECONDS (50) must be >= "
            "JOB_RETRY_BASE_SECONDS (100).",
        ),
    ],
)
def test_from_web_env_rejects_invalid_durable_job_configuration(
    environment: dict[str, str], message: str
) -> None:
    with mock.patch.dict(os.environ, environment, clear=True):
        with pytest.raises(ValueError) as caught:
            from_web_env(env_file="/nonexistent")
    assert type(caught.value) is ValueError
    assert str(caught.value) == message


def test_from_web_env_accepts_an_advisory_only_configuration() -> None:
    """Advisories (no note provider, tight context window) never raise."""
    with mock.patch.dict(
        os.environ,
        {"NOTE_CONTEXT_TOKENS": "8192", "NOTE_MAX_OUTPUT_TOKENS": "4096"},
        clear=True,
    ):
        settings = from_web_env(env_file="/nonexistent")
    assert settings.note_context_tokens == 8192


def test_from_web_env_reports_every_failure_in_rule_order() -> None:
    """Two fatal problems are joined in configuration-check order."""
    environment = {
        "JOB_LEASE_SECONDS": "20",
        "JOB_HEARTBEAT_INTERVAL_SECONDS": "30",
        "JOB_RETRY_BASE_SECONDS": "100",
        "JOB_RETRY_MAX_SECONDS": "50",
    }
    with mock.patch.dict(os.environ, environment, clear=True):
        with pytest.raises(ValueError) as caught:
            from_web_env(env_file="/nonexistent")
    assert str(caught.value) == (
        "Invalid web configuration: JOB_HEARTBEAT_INTERVAL_SECONDS (30) must be "
        "strictly less than JOB_LEASE_SECONDS (20) so active durable workers can "
        "renew leases before expiration. JOB_RETRY_MAX_SECONDS (50) must be >= "
        "JOB_RETRY_BASE_SECONDS (100)."
    )


# --------------------------------------------------------------------------
# 5. Warnings: the exact log records, in order, with no secret values.
# --------------------------------------------------------------------------
def test_legacy_provider_variables_are_warned_about_by_name_only() -> None:
    _settings, warnings = load_with_warnings(ENVIRONMENT_MATRIX["legacy_llm"])
    legacy = [line for line in warnings if line.startswith("Removed LLM settings ignored")]
    assert legacy == [
        "Removed LLM settings ignored: NARA_API_KEY, DEEPSEEK_API_KEY, "
        "GROQ_API_KEY, CEREBRAS_API_KEY, ANTHROPIC_API_KEY, OPENAI_API_KEY, "
        "NOTE_PROVIDER, NOTE_API_KEY, NOTE_BASE_URL, NOTE_MODEL, "
        "NOTE_GEMINI_THINKING_BUDGET, NOTE_HEDGE_AFTER_SECONDS; configure only "
        "Gemini, AvalAI or OpenRouter"
    ]
    for secret in ("legacy-secret", "nara-secret", "openai-secret", "dedicated-gemini-key"):
        assert all(secret not in line for line in warnings)


def test_retired_pack_validity_variables_are_ignored_with_a_warning() -> None:
    """Purchased packs never expire: a leftover validity override has no effect."""
    environment = dict(ENVIRONMENT_MATRIX["production_like"])
    environment["PLAN_1000_VALIDITY_DAYS"] = "45"
    environment["PLAN_10000_VALIDITY_DAYS"] = "30"
    settings, warnings = load_with_warnings(environment)
    assert warnings == [
        "Removed pack validity settings ignored: PLAN_1000_VALIDITY_DAYS, "
        "PLAN_10000_VALIDITY_DAYS; purchased credit packs never expire"
    ]
    assert settings_snapshot(settings) == expected_snapshot("production_like")
    assert not any("validity" in key for key in settings.plan_values)


def test_warning_order_follows_the_documented_domain_order() -> None:
    """Parsing order is part of the observable behaviour, not an accident.

    The historical ``from_env`` evaluated ``admin_ids`` first and the note
    provider list second. Composing the domains must reproduce that order:
    ``ADMIN_IDS`` is parsed by the ``auth`` domain and ``NOTE_PROVIDERS`` by the
    ``notes`` domain, so ``auth`` must stay ahead of ``notes`` in
    ``DOMAIN_ORDER``.
    """
    order = list(config.DOMAIN_ORDER)
    assert order.index("auth") < order.index("notes")
    environment = {"ADMIN_IDS": "nope", "NOTE_PROVIDERS": "bogus"}
    _settings, warnings = load_with_warnings(environment)
    assert warnings == [
        "Ignoring non-numeric ADMIN_IDS entry: 'nope'",
        "Unsupported LLM provider in NOTE_PROVIDERS ignored; approved providers: "
        "gemini,avalai,openrouter,openai_compatible",
    ]


def test_domain_order_covers_every_domain_exactly_once() -> None:
    """A domain missing from ``DOMAIN_ORDER`` would never be parsed."""
    from gamas.settings.domains import DOMAINS

    assert sorted(config.DOMAIN_ORDER) == sorted(DOMAINS)
    values: dict[str, object] = {}
    for name in config.DOMAIN_ORDER:
        assert name not in values
        values[name] = None


def test_unknown_note_provider_slugs_are_warned_about_once_per_slug() -> None:
    _settings, warnings = load_with_warnings(ENVIRONMENT_MATRIX["llm_all_providers"])
    assert warnings == [
        "Unsupported LLM provider in NOTE_PROVIDERS ignored; approved providers: "
        "gemini,avalai,openrouter,openai_compatible"
    ]


def test_non_numeric_admin_ids_are_warned_about_without_the_other_values() -> None:
    _settings, warnings = load_with_warnings(ENVIRONMENT_MATRIX["invalid_values"])
    assert warnings == ["Ignoring non-numeric ADMIN_IDS entry: 'abc'"]


def test_a_clean_environment_logs_no_warnings() -> None:
    _settings, warnings = load_with_warnings(ENVIRONMENT_MATRIX["production_like"])
    assert warnings == []


# --------------------------------------------------------------------------
# 6. The flat attribute surface and the derived views stay compatible.
# --------------------------------------------------------------------------
DERIVED_VIEW_ATTRIBUTES = (
    "note_configured",
    "openrouter_configured",
    "avalai_configured",
)


def test_derived_views_follow_the_credentials() -> None:
    empty = load({})
    assert empty.note_configured is False
    assert empty.openrouter_configured is False
    assert empty.avalai_configured is False
    configured = load(ENVIRONMENT_MATRIX["llm_all_providers"])
    assert configured.note_configured is True
    assert configured.openrouter_configured is True
    assert configured.avalai_configured is True


def test_tariff_values_is_a_copy_of_plan_values() -> None:
    settings = load({})
    tariffs = settings.tariff_values()
    assert tariffs == dict(settings.plan_values)
    tariffs["plan_1000_credits"] = 999
    assert settings.plan_values["plan_1000_credits"] == 1000


def test_every_derived_view_is_a_read_only_property() -> None:
    settings = load({})
    for attribute in DERIVED_VIEW_ATTRIBUTES:
        with pytest.raises(AttributeError):
            setattr(settings, attribute, True)


def test_settings_remains_frozen() -> None:
    settings = load({})
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.log_level = "DEBUG"


def test_settings_remains_hashable_and_replaceable() -> None:
    settings = load({})
    assert hash(settings) == hash(load({}))
    replaced = dataclasses.replace(settings, note_concurrency=1)
    assert replaced.note_concurrency == 1
    assert replaced.note_max_output_tokens == settings.note_max_output_tokens


def test_settings_equality_ignores_nothing_it_used_to_ignore() -> None:
    """``plan_values`` keeps ``compare=False``: it never affects equality."""
    base = load({})
    other = dataclasses.replace(
        base, plan_values={**base.plan_values, "plan_1000_credits": 999}
    )
    assert other == base


# --------------------------------------------------------------------------
# 7. The module-level surface stays importable from ``gamas.config``.
# --------------------------------------------------------------------------
#: Every public name the rest of the code base (and the operator scripts)
#: imports from ``gamas.config``. Phase 4 moved the parsing helpers into a
#: package; these names must keep resolving from the old path.
IMPORTABLE_FROM_CONFIG = (
    "APPROVED_LLM_PROVIDERS",
    "AUDIO_FORMAT_POLICIES",
    "ADVISORY_PROBLEMS",
    "CONFIG_CHECK_RULES",
    "ConfigCheckRule",
    "ConfigDiagnostic",
    "DEFAULT_AVALAI_BASE_URL",
    "DEFAULT_AVALAI_MODEL",
    "DEFAULT_DEDUP_WINDOW_SECONDS",
    "DEFAULT_GEMINI_MODEL",
    "DEFAULT_GEMINI_THINKING_LEVEL",
    "DEFAULT_LLM_FALLBACK_MAX_IN_FLIGHT",
    "DEFAULT_LLM_PRIMARY_MAX_IN_FLIGHT",
    "DEFAULT_LLM_SLOT_WAIT_TIMEOUT_SECONDS",
    "DEFAULT_MAX_CONCURRENT_DOWNLOADS",
    "DEFAULT_MAX_CONCURRENT_UPLOADS",
    "DEFAULT_MAX_FILE_SIZE_BYTES",
    "DEFAULT_MAX_MEDIA_DURATION_SECONDS",
    "DEFAULT_NOTE_CHUNK_CHARS",
    "DEFAULT_NOTE_CONCURRENCY",
    "DEFAULT_NOTE_CONTEXT_TOKENS",
    "DEFAULT_NOTE_MAX_OUTPUT_TOKENS",
    "DEFAULT_NOTE_MODELS",
    "DEFAULT_NOTE_PACK_TARGET_CHARS",
    "DEFAULT_NOTE_PROVIDERS",
    "DEFAULT_NOTE_REPAIR_BUDGET",
    "DEFAULT_NOTE_REQUEST_TIMEOUT_SECONDS",
    "DEFAULT_NOTE_TTFB_TIMEOUT_SECONDS",
    "DEFAULT_OFFICE_JOB_CONCURRENCY",
    "DEFAULT_OPENROUTER_BASE_URL",
    "DEFAULT_OPENROUTER_MODEL",
    "DEFAULT_PRESENTATION_MAX_CLIPS",
    "DEFAULT_PRESENTATION_MAX_DURATION_SECONDS",
    "DEFAULT_PRESENTATION_MAX_TEMP_BYTES",
    "DEFAULT_PRESENTATION_MAX_UNPACKED_BYTES",
    "DEFAULT_TEMP_MIN_FREE_BYTES",
    "FREE_PLAN_CREDITS",
    "GEMINI_THINKING_LEVELS",
    "MAX_NOTE_REPAIR_BUDGET",
    "MIN_NOTE_INPUT_TOKENS",
    "MIN_NOTE_OUTPUT_TOKENS_PER_SECOND",
    "MIN_NOTE_PROMPT_TOKENS",
    "NOTE_BASE_URL_DEFAULTS",
    "NOTE_JSON_OBJECT_PROVIDERS",
    "NOTE_PDF_ENGINES",
    "NOTE_PROVIDER_LABELS",
    "NOTE_PROVIDER_SLUGS",
    "NOTE_QUALITY_GATES",
    "NOTE_REASONING_EFFORTS",
    "NOTE_REQUEST_STYLE",
    "NoteRoute",
    "PLAN_ENV_FIELDS",
    "PROJECT_DIR",
    "RAW_TEXT_PROFILES",
    "Settings",
    "TRUTHY",
    "available_memory_mib",
    "avalai_main_api_problem",
    "check",
    "check_diagnostics",
    "check_web_diagnostics",
    "format_payment_card",
    "from_env",
    "from_web_env",
    "is_advisory",
    "normalize_note_base_url",
    "normalize_note_compile_provider",
    "note_route_order",
    "note_route_summary",
    "note_routes",
    "note_slot_credentials",
    "recommended_max_active_jobs",
    "resolve_audio_format_policy",
    "resolve_gemini_thinking_level",
    "resolve_note_mode",
    "resolve_note_pdf_engine",
    "resolve_note_quality_gate",
    "resolve_note_reasoning_effort",
    "resolve_raw_text_profile",
)


@pytest.mark.parametrize("name", IMPORTABLE_FROM_CONFIG)
def test_public_name_is_still_importable_from_gamas_config(name: str) -> None:
    assert hasattr(config, name), f"gamas.config no longer exposes {name}"


def test_settings_class_keeps_its_module_and_qualified_name() -> None:
    assert Settings.__name__ == "Settings"
    assert Settings.__module__ == "gamas.config"


def test_project_dir_anchors_to_the_repository_root() -> None:
    """``PROJECT_DIR`` must stay the folder that contains the ``gamas`` package.

    Relative defaults (``data/gamas_v3.db``, the font and booklet asset roots,
    the ``.env`` lookup) are anchored to it, so an off-by-one would silently
    relocate the database, the log and every rendered asset.
    """
    assert config.PROJECT_DIR == Path(config.__file__).resolve().parent.parent
    assert (config.PROJECT_DIR / "gamas" / "config.py").is_file()
    assert (config.PROJECT_DIR / "assets" / "fonts").is_dir()


def test_note_route_and_diagnostic_keep_their_module() -> None:
    """These types are compared/serialized; their repr is part of the surface."""
    assert config.NoteRoute.__module__ == "gamas.config"
    assert config.ConfigDiagnostic.__module__ == "gamas.config"


def test_settings_can_still_be_built_by_keyword_from_its_fields() -> None:
    """``tests/support.make_settings`` constructs a Settings field by field."""
    settings = load({})
    clone = dataclasses.replace(settings, note_concurrency=1)
    assert clone.note_concurrency == 1
    assert dataclasses.asdict(clone)["note_concurrency"] == 1


def test_a_hand_built_settings_matches_the_parsed_defaults() -> None:
    """A Settings built from the pinned snapshot equals one parsed from env."""
    built = dataclasses.replace(load({}))
    parsed = load({})
    assert settings_snapshot(built) == settings_snapshot(parsed)
