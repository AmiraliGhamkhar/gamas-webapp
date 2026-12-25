"""Server-side transcription provider configuration.

Parsed once from the environment by :meth:`AsrSettings.from_env` and composed
into :class:`gamas.config.Settings`.

Provider secrets are read here but never logged, serialized, or sent to the
browser. The default policy keeps every external provider *disabled*; an
operator must explicitly enable TinyASR (local), Deepgram and/or Speechmatics,
and external transfer additionally requires per-user, per-request consent.

Configuration only — eligibility, capacity, health and selection logic live in
:mod:`gamas.asr.routing`.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin

DEFAULT_ASR_PROVIDERS: tuple[str, ...] = ("tinyasr", "deepgram", "speechmatics")
VALID_ASR_PROVIDERS: frozenset[str] = frozenset(DEFAULT_ASR_PROVIDERS)
# Default distribution weights for whole-job selection (not per-chunk).
DEFAULT_ASR_WEIGHTS: dict[str, float] = {
    "tinyasr": 3.0,
    "deepgram": 5.0,
    "speechmatics": 2.0,
}
# Conservative, tested boundaries. The host here is shared cPanel with ~2 GB RAM;
# these caps are defaults and must be verified by `python -m scripts.cpanel_preflight`.
DEFAULT_TINYASR_MAX_DURATION_SECONDS = 1800.0
DEFAULT_ASR_CHUNK_SIZE_BYTES = 8 * 1024 * 1024
DEFAULT_ASR_MIN_FREE_BYTES = 256 * 1024 * 1024
DEFAULT_ASR_EXTERNAL_REQUEST_TIMEOUT = 1800.0
DEFAULT_ASR_AMBIGUOUS_OUTCOME_TIMEOUT = 300.0
DEFAULT_ASR_RETRY_BASE_SECONDS = 30.0
DEFAULT_ASR_RETRY_MAX_SECONDS = 1800.0
DEFAULT_ASR_RETRY_MAX_ATTEMPTS = 3
DEFAULT_ASR_MAX_CONCURRENT_UPLOADS = 2
DEFAULT_ASR_RETAINED_AUDIO_DAYS = 0  # 0 = keep indefinitely (the product default)
#: Document uploads (PDF/DOCX/TXT/MD/ODT/RTF/HTML/EPUB) for the any-input
#: booklet flow. Text-layer extraction only; overflow is refused, never cut.
DEFAULT_DOCUMENT_MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024
DEFAULT_DOCUMENT_MAX_PAGES = 500
DEFAULT_DOCUMENT_MAX_CHARS = 600_000
DEFAULT_DOCUMENT_EXTRACT_TIMEOUT_SECONDS = 300.0
DEFAULT_SPEECHMATICS_OPERATING_POINT = "enhanced"
#: ``enhanced`` takes an explicit ``language`` code (``fa`` for Persian); the
#: multilingual Melia/Oak models do not, so they are not used.
#: Deepgram's pre-recorded Persian (``fa``) support is Nova-3 (and Whisper);
#: Nova-2 has no Persian. https://developers.deepgram.com/docs/models-languages-overview
DEFAULT_DEEPGRAM_MODEL = "nova-3"
DEFAULT_DEEPGRAM_BASE_URL = "https://api.deepgram.com"
#: Speechmatics Batch SaaS regional endpoint for all customers (EU1).
#: https://docs.speechmatics.com/get-started/authentication#supported-endpoints
DEFAULT_SPEECHMATICS_BASE_URL = "https://eu1.asr.api.speechmatics.com/v2"

logger = logging.getLogger("gamas.config")


def _clean_secret(value: str) -> str:
    """Strip whitespace and an accidentally pasted ``Bearer``/``Token`` scheme."""
    return re.sub(r"^(?:bearer|token)\s+", "", (value or "").strip(), flags=re.IGNORECASE).strip()


def parse_asr_provider(raw: str) -> str:
    """Resolve ``ASR_PROVIDER`` to a known provider or ``""`` (historic policy)."""
    name = (raw or "").strip().lower()
    if not name:
        return ""
    if name not in VALID_ASR_PROVIDERS:
        logger.warning(
            "Unsupported ASR_PROVIDER ignored; supported providers: %s",
            ",".join(DEFAULT_ASR_PROVIDERS),
        )
        return ""
    return name


def parse_asr_fallback(raw: str, primary: str) -> tuple[str, ...]:
    """``ASR_FALLBACK``: ordered known providers after ``primary`` (``none`` = no fallback)."""
    text = (raw or "").strip().lower()
    if not text or text == "none":
        return ()
    out: list[str] = []
    for part in re.split(r"[,\s]+", text):
        name = part.strip()
        if not name:
            continue
        if name not in VALID_ASR_PROVIDERS:
            logger.warning(
                "Unsupported provider in ASR_FALLBACK ignored; supported providers: %s",
                ",".join(DEFAULT_ASR_PROVIDERS),
            )
            continue
        if name != primary and name not in out:
            out.append(name)
    return tuple(out)


def _parse_provider_list(raw: str) -> tuple[str, ...]:
    out: list[str] = []
    for part in raw.split(","):
        name = part.strip().lower()
        if name in VALID_ASR_PROVIDERS and name not in out:
            out.append(name)
    return tuple(out)


def _parse_provider_weights(raw: str) -> dict[str, float]:
    weights = dict(DEFAULT_ASR_WEIGHTS)
    if not raw:
        return weights
    for part in raw.split(","):
        piece = part.strip()
        if not piece or ":" not in piece:
            continue
        name, _, value = piece.partition(":")
        name = name.strip().lower()
        if name not in VALID_ASR_PROVIDERS:
            continue
        try:
            w = float(value)
        except ValueError:
            continue
        if w < 0.0 or not __import__("math").isfinite(w):
            continue
        weights[name] = w
    return weights


@dataclass(frozen=True, slots=True)
class AsrSettings(DomainFieldsMixin):
    """Transcription provider policy, credentials and bounded resource ceilings."""

    asr_media_dir: Path
    asr_providers: tuple[str, ...]
    asr_provider_weights: dict[str, float]
    tinyasr_enabled: bool
    tinyasr_model_dir: Path
    tinyasr_threads: int
    tinyasr_batch_size: int
    tinyasr_max_duration_seconds: float
    deepgram_enabled: bool
    deepgram_api_key: str
    deepgram_base_url: str
    deepgram_model: str
    speechmatics_enabled: bool
    speechmatics_api_key: str
    speechmatics_base_url: str
    speechmatics_operating_point: str
    asr_allow_external_transfer: bool
    asr_consent_required: bool
    asr_external_request_timeout: float
    asr_ambiguous_outcome_timeout: float
    asr_retry_base_seconds: float
    asr_retry_max_seconds: float
    asr_retry_max_attempts: int
    asr_chunk_size_bytes: int
    asr_min_free_bytes: int
    asr_max_concurrent_uploads: int
    asr_max_file_size_bytes: int
    asr_retained_audio_days: int
    #: Explicit selection (``ASR_PROVIDER`` + ``ASR_FALLBACK``); ``""`` keeps
    #: the historic local-first, weighted ``ASR_PROVIDERS`` policy.
    asr_provider: str = ""
    asr_fallback: tuple[str, ...] = ()
    #: Per-provider request deadlines; ``0`` uses ASR_EXTERNAL_REQUEST_TIMEOUT.
    deepgram_timeout: float = 0.0
    speechmatics_timeout: float = 0.0
    #: Any-input booklet uploads: per-kind document ceilings.
    document_max_file_size_bytes: int = DEFAULT_DOCUMENT_MAX_FILE_SIZE_BYTES
    document_max_pages: int = DEFAULT_DOCUMENT_MAX_PAGES
    document_max_chars: int = DEFAULT_DOCUMENT_MAX_CHARS
    document_extract_timeout: float = DEFAULT_DOCUMENT_EXTRACT_TIMEOUT_SECONDS

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> AsrSettings:
        """Parse the ASR settings from the environment."""
        providers = _parse_provider_list(
            primitives.env("ASR_PROVIDERS", ",".join(DEFAULT_ASR_PROVIDERS))
        )
        if not providers:
            providers = DEFAULT_ASR_PROVIDERS
        weights = _parse_provider_weights(
            primitives.env("ASR_PROVIDER_WEIGHTS", "")
        )

        tinyasr_enabled = primitives.env_bool("TINYASR_ENABLED", False)
        deepgram_enabled = primitives.env_bool("DEEPGRAM_ENABLED", False)
        speechmatics_enabled = primitives.env_bool("SPEECHMATICS_ENABLED", False)

        # ASR_PROVIDER is an explicit opt-in: the named primary and fallbacks
        # are the exact order and count as enabled. External providers still
        # need their key, ASR_ALLOW_EXTERNAL_TRANSFER and per-request consent.
        asr_provider = parse_asr_provider(primitives.env("ASR_PROVIDER"))
        asr_fallback = (
            parse_asr_fallback(primitives.env("ASR_FALLBACK"), asr_provider)
            if asr_provider else ()
        )
        if asr_provider:
            providers = (asr_provider, *asr_fallback)
            tinyasr_enabled = "tinyasr" in providers
            deepgram_enabled = "deepgram" in providers
            speechmatics_enabled = "speechmatics" in providers

        # Even if a provider is in the list, it cannot be selected unless enabled.
        providers = tuple(
            p
            for p in providers
            if (
                p == "tinyasr"
                and tinyasr_enabled
                or p == "deepgram"
                and deepgram_enabled
                or p == "speechmatics"
                and speechmatics_enabled
            )
        )

        media_dir = primitives.project_path(
            primitives.env("ASR_MEDIA_DIR"), "data/media_audio"
        )
        tinyasr_model_dir = primitives.project_path(
            primitives.env("TINYASR_MODEL_DIR"), "data/tinyasr_models"
        )
        return cls(
            asr_media_dir=media_dir,
            asr_providers=providers,
            asr_provider_weights=weights,
            tinyasr_enabled=tinyasr_enabled,
            tinyasr_model_dir=tinyasr_model_dir,
            tinyasr_threads=primitives.env_int("TINYASR_THREADS", 2, minimum=1, maximum=32),
            tinyasr_batch_size=primitives.env_int("TINYASR_BATCH_SIZE", 1, minimum=1, maximum=64),
            tinyasr_max_duration_seconds=primitives.env_float(
                "TINYASR_MAX_DURATION_SECONDS",
                DEFAULT_TINYASR_MAX_DURATION_SECONDS,
                minimum=10.0,
                maximum=12 * 60 * 60,
            ),
            deepgram_enabled=deepgram_enabled,
            deepgram_api_key=_clean_secret(primitives.env("DEEPGRAM_API_KEY", "")),
            deepgram_base_url=primitives.env(
                "DEEPGRAM_BASE_URL", DEFAULT_DEEPGRAM_BASE_URL
            ).rstrip("/"),
            deepgram_model=primitives.env("DEEPGRAM_MODEL", DEFAULT_DEEPGRAM_MODEL).strip()
            or DEFAULT_DEEPGRAM_MODEL,
            speechmatics_enabled=speechmatics_enabled,
            speechmatics_api_key=_clean_secret(primitives.env("SPEECHMATICS_API_KEY", "")),
            speechmatics_base_url=primitives.env(
                "SPEECHMATICS_BASE_URL", DEFAULT_SPEECHMATICS_BASE_URL
            ).rstrip("/"),
            # Pinned: the operating point is not an operator setting (a removed
            # legacy variable); ``enhanced`` takes the explicit ``fa`` code.
            speechmatics_operating_point=DEFAULT_SPEECHMATICS_OPERATING_POINT,
            asr_allow_external_transfer=primitives.env_bool(
                "ASR_ALLOW_EXTERNAL_TRANSFER", False
            ),
            asr_consent_required=primitives.env_bool("ASR_CONSENT_REQUIRED", True),
            asr_external_request_timeout=primitives.env_float(
                "ASR_EXTERNAL_REQUEST_TIMEOUT",
                DEFAULT_ASR_EXTERNAL_REQUEST_TIMEOUT,
                minimum=10.0,
                maximum=14400.0,
            ),
            asr_ambiguous_outcome_timeout=primitives.env_float(
                "ASR_AMBIGUOUS_OUTCOME_TIMEOUT",
                DEFAULT_ASR_AMBIGUOUS_OUTCOME_TIMEOUT,
                minimum=10.0,
                maximum=7200.0,
            ),
            asr_retry_base_seconds=primitives.env_float(
                "ASR_RETRY_BASE_SECONDS",
                DEFAULT_ASR_RETRY_BASE_SECONDS,
                minimum=0.0,
                maximum=600.0,
            ),
            asr_retry_max_seconds=primitives.env_float(
                "ASR_RETRY_MAX_SECONDS",
                DEFAULT_ASR_RETRY_MAX_SECONDS,
                minimum=1.0,
                maximum=86400.0,
            ),
            asr_retry_max_attempts=primitives.env_int(
                "ASR_RETRY_MAX_ATTEMPTS", DEFAULT_ASR_RETRY_MAX_ATTEMPTS, minimum=1, maximum=10
            ),
            asr_chunk_size_bytes=primitives.env_int(
                "ASR_CHUNK_SIZE_BYTES",
                DEFAULT_ASR_CHUNK_SIZE_BYTES,
                minimum=1024 * 1024,
                maximum=64 * 1024 * 1024,
            ),
            asr_min_free_bytes=primitives.env_int(
                "ASR_MIN_FREE_BYTES",
                DEFAULT_ASR_MIN_FREE_BYTES,
                minimum=0,
            ),
            asr_max_concurrent_uploads=primitives.env_int(
                "ASR_MAX_CONCURRENT_UPLOADS",
                DEFAULT_ASR_MAX_CONCURRENT_UPLOADS,
                minimum=1,
                maximum=8,
            ),
            asr_max_file_size_bytes=primitives.env_int(
                "ASR_MAX_FILE_SIZE_BYTES",
                500 * 1024 * 1024,
                minimum=1024 * 1024,
                maximum=1024 * 1024 * 1024,
            ),
            asr_retained_audio_days=primitives.env_int(
                "ASR_RETAINED_AUDIO_DAYS",
                DEFAULT_ASR_RETAINED_AUDIO_DAYS,
                minimum=0,
            ),
            asr_provider=asr_provider,
            asr_fallback=asr_fallback,
            deepgram_timeout=primitives.env_float(
                "DEEPGRAM_TIMEOUT_SECONDS", 0.0, minimum=0.0, maximum=14400.0
            ),
            speechmatics_timeout=primitives.env_float(
                "SPEECHMATICS_TIMEOUT_SECONDS", 0.0, minimum=0.0, maximum=14400.0
            ),
            document_max_file_size_bytes=primitives.env_int(
                "DOCUMENT_MAX_FILE_SIZE_BYTES",
                DEFAULT_DOCUMENT_MAX_FILE_SIZE_BYTES,
                minimum=1024 * 1024,
                maximum=512 * 1024 * 1024,
            ),
            document_max_pages=primitives.env_int(
                "DOCUMENT_MAX_PAGES", DEFAULT_DOCUMENT_MAX_PAGES, minimum=1, maximum=5000
            ),
            document_max_chars=primitives.env_int(
                "DOCUMENT_MAX_CHARS", DEFAULT_DOCUMENT_MAX_CHARS, minimum=1000, maximum=1_000_000
            ),
            document_extract_timeout=primitives.env_float(
                "DOCUMENT_EXTRACT_TIMEOUT_SECONDS",
                DEFAULT_DOCUMENT_EXTRACT_TIMEOUT_SECONDS,
                minimum=10.0,
                maximum=3600.0,
            ),
        )

