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

#: Documented request-body ceilings. Deepgram pre-recorded: 2 GB
#: (https://developers.deepgram.com/docs/pre-recorded-audio#limits).
#: Speechmatics Batch SaaS: the file in the POST body must be *less than* 1 GB
#: (https://docs.speechmatics.com/speech-to-text/batch/limits).
PROVIDER_MAX_UPLOAD_BYTES: dict[str, int] = {
    "deepgram": 2 * 1024**3,
    "speechmatics": 1024**3 - 1,
}


def deepgram_model_supports(model: str, language: str) -> bool:
    """Whether a Deepgram pre-recorded model accepts ``language``.

    Persian (``fa``) is served by Nova-3 (``nova-3``/``nova-3-general``) and
    Whisper; Nova-2 and the domain variants (``nova-3-medical`` …) have no
    Persian. https://developers.deepgram.com/docs/models-languages-overview
    """
    name = (model or "").strip().lower()
    if language == "en":
        return True
    if language == "fa":
        return name in ("nova-3", "nova-3-general") or name.startswith("whisper")
    return False


def model_language_problem(settings: Settings, provider: str, language: str) -> str | None:
    """A safe reason the configured model cannot take ``language``, else ``None``."""
    if provider == "deepgram" and not deepgram_model_supports(settings.deepgram_model, language):
        return f"model {settings.deepgram_model} does not support {language}"
    return None


def provider_key(settings: Settings, provider: str) -> str:
    """The server-side credential of an external provider (``""`` when absent)."""
    if provider == "deepgram":
        return settings.deepgram_api_key
    if provider == "speechmatics":
        return settings.speechmatics_api_key
    return ""


def provider_timeout(settings: Settings, provider: str) -> float:
    """The request deadline for one provider (per-provider override or the shared one)."""
    override = 0.0
    if provider == "deepgram":
        override = float(getattr(settings, "deepgram_timeout", 0.0) or 0.0)
    elif provider == "speechmatics":
        override = float(getattr(settings, "speechmatics_timeout", 0.0) or 0.0)
    return override or float(settings.asr_external_request_timeout)


def explicit_asr_selection(settings: Settings) -> bool:
    """Whether ``ASR_PROVIDER`` pinned an exact provider order."""
    return bool(getattr(settings, "asr_provider", ""))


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
    model_problem = model_language_problem(settings, provider, language)
    if model_problem:
        raise ProviderIneligibleError(provider, model_problem)
    is_external = provider in EXTERNAL_PROVIDERS
    if is_external:
        if not settings.asr_allow_external_transfer:
            raise ProviderIneligibleError(provider, "external transfer disabled")
        if not external_transfer_authorized:
            raise ProviderIneligibleError(provider, "no external-transfer consent")
        # Credentials are server-only; absence means the provider is unusable.
        if not provider_key(settings, provider):
            raise ProviderIneligibleError(provider, "missing credentials")
    if file_size > settings.asr_max_file_size_bytes:
        raise ProviderIneligibleError(provider, "file too large")
    if file_size > PROVIDER_MAX_UPLOAD_BYTES.get(provider, file_size):
        raise ProviderIneligibleError(provider, "file exceeds provider upload limit")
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


def provider_status(settings: Settings) -> list[dict[str, object]]:
    """Credential-free configuration view of every ASR provider (admin/health).

    Booleans and public identifiers only: never a key, a base URL query or any
    audio/transcript data.
    """
    order = list(settings.asr_providers)
    rows: list[dict[str, object]] = []
    for name in DEFAULT_PROVIDER_ORDER:
        external = name in EXTERNAL_PROVIDERS
        selected = name in order
        problems: list[str] = []
        if external and selected and not provider_key(settings, name):
            problems.append("missing_credentials")
        if external and selected and not settings.asr_allow_external_transfer:
            problems.append("external_transfer_disabled")
        if selected and model_language_problem(settings, name, "fa"):
            problems.append("model_does_not_support_fa")
        model = {
            "tinyasr": "tinyasr",
            "deepgram": settings.deepgram_model,
            "speechmatics": settings.speechmatics_operating_point,
        }[name]
        rows.append({
            "name": name,
            "external": external,
            "selected": selected,
            "position": order.index(name) + 1 if selected else None,
            "credentials_configured": (not external) or bool(provider_key(settings, name)),
            "model": model,
            "languages": sorted(SUPPORTED_LANGUAGES.get(name, set())),
            "timeout_seconds": provider_timeout(settings, name) if external else float(
                settings.tinyasr_max_duration_seconds
            ),
            "max_upload_bytes": min(
                settings.asr_max_file_size_bytes,
                PROVIDER_MAX_UPLOAD_BYTES.get(name, settings.asr_max_file_size_bytes),
            ),
            "problems": problems,
        })
    return rows


DEFAULT_PROVIDER_ORDER: tuple[str, ...] = ("tinyasr", "deepgram", "speechmatics")


#: Query keys the adapter sets itself; one baked into DEEPGRAM_BASE_URL would
#: compete with (and could override) the per-request Persian parameters.
_DEEPGRAM_REQUEST_KEYS = frozenset({"model", "language", "detect_language"})


def deepgram_config_problems(settings: Settings) -> list[str]:
    """Advisory diagnostics for a Deepgram set-up that cannot serve Persian.

    Runs whenever Deepgram is one of the configured providers (policy or
    explicit mode): its model must serve ``fa`` (Nova-3 / ``nova-3-general`` or
    a ``whisper*`` model; Nova-2 and domain variants such as ``nova-3-medical``
    have none), and a Persian request must reach Deepgram as ``language=fa``.
    Names and public identifiers only; never the key.
    """
    if "deepgram" not in settings.asr_providers:
        return []
    from urllib.parse import parse_qsl, urlsplit

    from .models import provider_language_code

    messages: list[str] = []
    model = settings.deepgram_model
    if not deepgram_model_supports(model, "fa"):
        messages.append(
            f"DEEPGRAM_MODEL={model} has no Persian (fa) support (Nova-2 and domain "
            "models such as nova-3-medical serve no fa); Persian recordings will skip "
            "Deepgram. Use DEEPGRAM_MODEL=nova-3 or a whisper-* model."
        )
    code = provider_language_code("fa", "deepgram")
    if code != "fa":
        messages.append(
            f"Persian requests reach Deepgram as language={code}, not language=fa; "
            "Deepgram would transcribe them in the wrong language."
        )
    baked = sorted(
        {key for key, _ in parse_qsl(urlsplit(settings.deepgram_base_url).query)}
        & _DEEPGRAM_REQUEST_KEYS
    )
    if baked:
        messages.append(
            "DEEPGRAM_BASE_URL carries " + ", ".join(baked) + " in its query string; "
            "remove it so each request's model and language=fa apply."
        )
    return messages


def asr_config_problems(settings: Settings) -> list[str]:
    """Names-only diagnostics for an ASR set-up that cannot work as configured."""
    messages = deepgram_config_problems(settings)
    if not explicit_asr_selection(settings):
        return messages
    for row in provider_status(settings):
        if not row["selected"]:
            continue
        name = str(row["name"])
        problems = row["problems"]
        assert isinstance(problems, list)
        if "missing_credentials" in problems:
            messages.append(
                f"ASR provider {name} is selected but {name.upper()}_API_KEY is empty; "
                "it will be skipped."
            )
        if "external_transfer_disabled" in problems:
            messages.append(
                f"ASR provider {name} is selected but ASR_ALLOW_EXTERNAL_TRANSFER is off; "
                "it will be skipped."
            )
        # A model without Persian is reported by deepgram_config_problems.
    return messages
