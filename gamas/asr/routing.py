"""Whole-job provider selection: eligibility + configurable weighted choice.

Selection distributes *entire* recordings (never a single recording split), by
configurable weights subject to eligibility:

* language/model support (we only assert Persian today, plus English for the
  cloud providers),
* health (a provider in local cooldown or flagged unhealthy is skipped),
* capacity/file/duration limits,
* explicit external-transfer authorization for cloud providers.

The browser may *suggest* a provider but never *decide* one: the server is
authoritative (consistent with "provider decisions are not trusted from the
browser").
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Sequence

from ..config import Settings
from .errors import ProviderIneligibleError

#: Languages we have verified a provider supports. Persian (``fa``) is the
#: product's primary market and has been confirmed for every provider; English
#: is widely supported by the cloud providers. We deliberately do NOT claim
#: support for languages we have not verified.
SUPPORTED_LANGUAGES: dict[str, set[str]] = {
    "tinyasr": {"fa", "en"},
    "deepgram": {"fa", "en"},
    "speechmatics": {"fa", "en"},
}

EXTERNAL_PROVIDERS = frozenset({"deepgram", "speechmatics"})
LOCAL_PROVIDERS = frozenset({"tinyasr"})


@dataclass(frozen=True, slots=True)
class ProviderCandidate:
    name: str
    is_external: bool
    weight: float


def _provider_languages(provider: str) -> set[str]:
    return SUPPORTED_LANGUAGES.get(provider, set())


def check_provider_eligibility(
    settings: Settings,
    provider: str,
    *,
    language: str,
    media_type: str,
    file_size: int,
    duration_seconds: float | None,
    external_transfer_authorized: bool,
) -> None:
    """Raise :class:`ProviderIneligibleError` if *provider* cannot take the job.

    Does not mutate state; pure eligibility check used by selection and tests.
    """
    if provider not in settings.asr_providers:
        raise ProviderIneligibleError(provider, "not enabled/configured")
    if language not in _provider_languages(provider):
        raise ProviderIneligibleError(provider, f"language {language} unsupported")
    is_external = provider in EXTERNAL_PROVIDERS
    if is_external:
        if not settings.asr_allow_external_transfer:
            raise ProviderIneligibleError(provider, "external transfer disabled")
        if not external_transfer_authorized:
            raise ProviderIneligibleError(provider, "no external-transfer consent")
        # Credentials are server-only; absence means the provider is unusable.
        key = settings.deepgram_api_key if provider == "deepgram" else settings.speechmatics_api_key
        if not key:
            raise ProviderIneligibleError(provider, "missing credentials")
    if file_size > settings.asr_max_file_size_bytes:
        raise ProviderIneligibleError(provider, "file too large")
    if duration_seconds is not None:
        if duration_seconds > settings.max_media_duration_seconds:
            raise ProviderIneligibleError(provider, "duration too long")
        if provider == "tinyasr" and duration_seconds > settings.tinyasr_max_duration_seconds:
            raise ProviderIneligibleError(provider, "exceeds local TinyASR duration cap")


def eligible_providers(
    settings: Settings,
    *,
    language: str,
    media_type: str,
    file_size: int,
    duration_seconds: float | None = None,
    external_transfer_authorized: bool = False,
    unavailable: Sequence[str] = (),
) -> list[ProviderCandidate]:
    """Return the weighted candidates that can take this job, in any order."""
    unavailable_set = set(unavailable)
    candidates: list[ProviderCandidate] = []
    for provider in settings.asr_providers:
        if provider in unavailable_set:
            continue
        try:
            check_provider_eligibility(
                settings,
                provider,
                language=language,
                media_type=media_type,
                file_size=file_size,
                duration_seconds=duration_seconds,
                external_transfer_authorized=external_transfer_authorized,
            )
        except ProviderIneligibleError:
            continue
        weight = float(settings.asr_provider_weights.get(provider, 1.0))
        if weight <= 0:
            weight = 1.0
        candidates.append(
            ProviderCandidate(
                name=provider,
                is_external=provider in EXTERNAL_PROVIDERS,
                weight=weight,
            )
        )
    return candidates


def choose_provider(
    candidates: list[ProviderCandidate],
    *,
    rng: random.Random | None = None,
) -> str:
    """Pick one provider by weight. Deterministic given ``rng`` for testing."""
    if not candidates:
        raise ProviderIneligibleError("none", "no eligible provider")
    rng = rng or random.Random()
    total = sum(c.weight for c in candidates)
    if total <= 0:
        total = len(candidates)
        weights = [1.0 for _ in candidates]
    else:
        weights = [c.weight for c in candidates]
    names = [c.name for c in candidates]
    return rng.choices(names, weights=weights, k=1)[0]


def is_external(provider: str) -> bool:
    return provider in EXTERNAL_PROVIDERS
