"""Note-provider policy: the allowlist, routing and URL healing.

``NOTE_PROVIDERS`` *is* the failover policy. This module turns settings into the
ordered tuple of eligible :class:`NoteRoute` objects, and nothing else in the
process may decide which provider a request may reach.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlsplit, urlunsplit

from .constants import (
    APPROVED_LLM_PROVIDERS,
    DEFAULT_NOTE_MODELS,
    MAX_OPENAI_COMPAT_HEADER_VALUE_CHARS,
    MAX_OPENAI_COMPAT_HEADERS,
    MAX_OPENAI_COMPAT_HEADERS_RAW_CHARS,
    NOTE_BASE_URL_DEFAULTS,
    NOTE_JSON_OBJECT_PROVIDERS,
    NOTE_PROVIDER_LABELS,
    NOTE_PROVIDER_SLUGS,
    NOTE_REQUEST_STYLE,
    RESERVED_OPENAI_COMPAT_HEADERS,
)

#: The generic OpenAI-compatible provider slug.
OPENAI_COMPATIBLE = "openai_compatible"

logger = logging.getLogger("gamas.config")


class NoteSettings(Protocol):
    """The note-related attributes provider policy reads.

    Declared as read-only properties so both a frozen dataclass
    (:class:`gamas.settings.notes.NoteSettings`) and the flat
    :class:`gamas.config.Settings` satisfy it: :func:`note_routes` accepts
    either.
    """

    @property
    def note_providers(self) -> tuple[str, ...]: ...
    @property
    def openrouter_api_key(self) -> str: ...
    @property
    def openrouter_base_url(self) -> str: ...
    @property
    def openrouter_model(self) -> str: ...
    @property
    def gemini_api_key(self) -> str: ...
    @property
    def gemini_model(self) -> str: ...
    @property
    def avalai_api_key(self) -> str: ...
    @property
    def avalai_base_url(self) -> str: ...
    @property
    def avalai_model(self) -> str: ...
    @property
    def note_json_mode(self) -> bool: ...
    @property
    def note_structured_output(self) -> bool: ...
    @property
    def note_reasoning_effort(self) -> str: ...
    @property
    def note_max_output_tokens(self) -> int: ...
    @property
    def gemini_thinking_level(self) -> str: ...


@dataclass(frozen=True, slots=True)
class NoteRoute:
    """One eligible note provider: everything one request needs, and nothing else.

    ``__module__`` is pinned to ``gamas.config`` because the type is part of that
    module's public surface (reprs, pickles and doc links predate the split).
    """

    slug: str
    label: str
    style: str
    base_url: str
    model: str
    api_key: str = field(repr=False)
    json_object_mode: bool = False
    #: Operator-configured extra request headers (generic gateway only). They
    #: may carry credentials, so they are never part of ``repr``/logs.
    extra_headers: tuple[tuple[str, str], ...] = field(default=(), repr=False)
    #: Per-route request deadline in seconds; ``0`` uses
    #: ``NOTE_REQUEST_TIMEOUT_SECONDS``.
    timeout_seconds: float = 0.0


# Keep the historic qualified name: ``gamas.config.NoteRoute``.
NoteRoute.__module__ = "gamas.config"


def _normalize_api_key(value: str | None) -> str:
    """Strip surrounding whitespace and any accidental ``Bearer `` prefix.

    Operators sometimes copy ``Bearer sk-...`` directly from curl snippets into
    ``.env``; stripping the scheme prevents ``Authorization: Bearer Bearer ...``
    on AvalAI/OpenRouter and ``x-goog-api-key: Bearer ...`` on Gemini.
    """
    raw = (value or "").strip()
    if not raw:
        return ""
    return re.sub(r"^bearer\s+", "", raw, flags=re.IGNORECASE).strip()


def _strip_endpoint_suffixes(path: str) -> str:
    """Reduce a pasted full endpoint path (``/v1/chat/completions``) to its base.

    Gemini's ``:generateContent``/``:streamGenerateContent`` actions may follow
    ``/models`` (drop from ``/models``) or sit on a bare path (drop the action);
    OpenAI-compatible gateways end in ``/chat/completions``.
    """
    for action in (":generateContent", ":streamGenerateContent"):
        if action in path:
            models_idx = path.rfind("/models/")
            if models_idx >= 0:
                return path[:models_idx]
            return path[: path.find(action)]
    suffix = "/chat/completions"
    if path.endswith(suffix):
        return path[: -len(suffix)].rstrip("/")
    return path


def _host_family(host: str) -> str:
    """``openrouter``/``gemini``/``avalai`` for a known host, else ``""``."""
    if host == "openrouter.ai" or host.endswith(".openrouter.ai"):
        return "openrouter"
    if host == "generativelanguage.googleapis.com":
        return "gemini"
    if host == "avalai.ir" or host.endswith(".avalai.ir"):
        return "avalai"
    return ""


#: The documented API version prefix per provider family.
_VERSION_PREFIXES = {
    "openrouter": "/api/v1",
    "gemini": "/v1beta",
    "avalai": "/v1",
}


def _canonical_path(path: str, family: str) -> str:
    """Apply the bare-origin and ``/api`` rules for one provider family."""
    if path == "":
        return _VERSION_PREFIXES.get(family, "")
    if path == "/api" and family == "openrouter":
        return _VERSION_PREFIXES["openrouter"]
    return path


def _provider_family(slug: str, host: str) -> str:
    """The family a URL belongs to: an explicit approved slug wins over the host."""
    if slug in _VERSION_PREFIXES:
        return slug
    return _host_family(host)


def normalize_note_base_url(base_url: str | None, slug: str = "") -> str:
    """Normalize a note provider base URL without losing explicit paths/queries.

    Heals common operator copy-paste mistakes:
    * Pasting a full endpoint URL (``.../chat/completions``,
      ``.../models/<id>:generateContent``, or ``.../v1beta/models``).
    * Pasting a bare origin without the documented API version prefix
      (``https://api.avalai.ir`` -> ``/v1``, ``https://openrouter.ai`` -> ``/api/v1``,
      ``https://generativelanguage.googleapis.com`` -> ``/v1beta``).
    """
    raw = (base_url or "").strip().rstrip("/")
    if not raw:
        return ""
    parsed = urlsplit(raw)
    if not parsed.scheme or not parsed.netloc:
        return raw
    host = (parsed.hostname or "").lower()
    family = _provider_family(slug, host)
    path = _strip_endpoint_suffixes(parsed.path.rstrip("/"))
    if family == "gemini" and path.endswith("/models"):
        path = path[: -len("/models")].rstrip("/")
    path = _canonical_path(path, family)
    return urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, parsed.fragment))


def _parse_note_providers(raw: str) -> tuple[str, ...]:
    """Parse the note failover order: approved slugs, de-duplicated, order kept.

    A legacy or unknown slug is dropped (degradation), never admitted: routing
    never attempts it, and startup must not crash on a stale ``NOTE_PROVIDERS``
    value. A warning names the setting, never its untrusted value.
    """
    order: list[str] = []
    for part in re.split(r"[,\s]+", raw):
        slug = part.strip().lower()
        if not slug:
            continue
        if slug not in APPROVED_LLM_PROVIDERS:
            logger.warning(
                "Unsupported LLM provider in NOTE_PROVIDERS ignored; approved providers: %s",
                ",".join(NOTE_PROVIDER_SLUGS),
            )
            continue
        if slug not in order:
            order.append(slug)
    return tuple(order)


_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,128}$")


def parse_openai_compat_headers(raw: str | None) -> tuple[tuple[str, str], ...]:
    """Parse ``OPENAI_COMPAT_HEADERS`` (a JSON object of string header values).

    The value is bounded: too many headers, an over-long value, a reserved
    header name (``Authorization`` and friends belong to the application), a
    non-token name or a CR/LF in a value makes the *whole* setting ignored with
    a warning that names only the variable, never a header value. Overflow is
    refused, never truncated.
    """
    text = (raw or "").strip()
    if not text:
        return ()

    def reject(reason: str) -> tuple[tuple[str, str], ...]:
        logger.warning("OPENAI_COMPAT_HEADERS ignored: %s", reason)
        return ()

    if len(text) > MAX_OPENAI_COMPAT_HEADERS_RAW_CHARS:
        return reject("value too long")
    try:
        parsed = json.loads(text)
    except ValueError:
        return reject("not a JSON object")
    if not isinstance(parsed, dict):
        return reject("not a JSON object")
    if len(parsed) > MAX_OPENAI_COMPAT_HEADERS:
        return reject(f"more than {MAX_OPENAI_COMPAT_HEADERS} headers")
    headers: list[tuple[str, str]] = []
    seen: set[str] = set()
    for name, value in parsed.items():
        if not isinstance(name, str) or not _HEADER_NAME_RE.fullmatch(name):
            return reject("invalid header name")
        lowered = name.lower()
        if lowered in RESERVED_OPENAI_COMPAT_HEADERS:
            return reject("reserved header name")
        if lowered in seen:
            return reject("duplicate header name")
        if not isinstance(value, str):
            return reject("header values must be strings")
        if any(ch in value for ch in "\r\n\x00"):
            return reject("header value contains a control character")
        if len(value) > MAX_OPENAI_COMPAT_HEADER_VALUE_CHARS:
            return reject("header value too long")
        seen.add(lowered)
        headers.append((name, value.strip()))
    return tuple(headers)


def parse_llm_provider(raw: str | None) -> str:
    """Resolve ``LLM_PROVIDER`` to one approved slug, or ``""`` (policy order).

    An unknown value is ignored with a warning naming the setting only, so a
    typo degrades to the historic ``NOTE_PROVIDERS`` policy instead of bricking
    startup.
    """
    slug = (raw or "").strip().lower().replace("-", "_")
    if not slug:
        return ""
    if slug not in APPROVED_LLM_PROVIDERS:
        logger.warning(
            "Unsupported LLM_PROVIDER ignored; approved providers: %s",
            ",".join(NOTE_PROVIDER_SLUGS),
        )
        return ""
    return slug


def parse_llm_fallback(raw: str | None, primary: str) -> tuple[str, ...]:
    """Parse ``LLM_FALLBACK``: approved slugs after ``primary``, order kept.

    ``none`` (or an empty value) means no fallback. The primary itself and
    duplicates are dropped; unknown slugs are ignored with a names-only warning.
    """
    text = (raw or "").strip().lower()
    if not text or text == "none":
        return ()
    order: list[str] = []
    for part in re.split(r"[,\s]+", text):
        slug = part.strip().replace("-", "_")
        if not slug:
            continue
        if slug not in APPROVED_LLM_PROVIDERS:
            logger.warning(
                "Unsupported LLM provider in LLM_FALLBACK ignored; approved providers: %s",
                ",".join(NOTE_PROVIDER_SLUGS),
            )
            continue
        if slug != primary and slug not in order:
            order.append(slug)
    return tuple(order)


def note_slot_credentials(settings: NoteSettings, slug: str) -> tuple[str, str, str]:
    """``(api_key, base_url, model)`` configured for one approved provider slot.

    Each provider uses only its dedicated credential and model/base settings.
    Missing credentials make a route ineligible; keys are never shared between
    providers.
    """
    if slug == "openrouter":
        key = settings.openrouter_api_key
        base, model = settings.openrouter_base_url, settings.openrouter_model
    elif slug == "gemini":
        key = settings.gemini_api_key
        base, model = "", settings.gemini_model
    elif slug == "avalai":
        key = settings.avalai_api_key
        base, model = settings.avalai_base_url, settings.avalai_model
    elif slug == OPENAI_COMPATIBLE:
        key = getattr(settings, "openai_compat_api_key", "")
        base = getattr(settings, "openai_compat_base_url", "")
        model = getattr(settings, "openai_compat_model", "")
    else:  # not an approved provider: no credential can ever be resolved
        return "", "", ""
    return _normalize_api_key(key), normalize_note_base_url(base, slug), model.strip()


def explicit_llm_selection(settings: object) -> bool:
    """Whether ``LLM_PROVIDER`` pinned an explicit primary (and fallback order).

    In explicit mode the configured order is authoritative for every task:
    task priorities, caller preferences and the OpenRouter-last rule do not
    reorder it.
    """
    return bool(getattr(settings, "llm_provider", ""))


def note_route_order(settings: NoteSettings) -> tuple[str, ...]:
    """The configured eligible order.

    ``LLM_PROVIDER`` + ``LLM_FALLBACK`` give the exact order. Otherwise the
    historic ``NOTE_PROVIDERS`` policy applies, with OpenRouter always last.
    """
    primary = getattr(settings, "llm_provider", "")
    if primary in APPROVED_LLM_PROVIDERS:
        fallback = getattr(settings, "llm_fallback", ())
        return tuple(dict.fromkeys(
            slug for slug in (primary, *fallback) if slug in APPROVED_LLM_PROVIDERS
        ))
    order = list(dict.fromkeys(
        slug for slug in settings.note_providers if slug in APPROVED_LLM_PROVIDERS
    ))
    return tuple(slug for slug in order if slug != "openrouter") + (
        ("openrouter",) if "openrouter" in order else ()
    )


def _note_route(settings: NoteSettings, slug: str) -> NoteRoute | None:
    """Build one provider's route, or ``None`` when its slot is not configured.

    Eligibility is configuration, never assumption: only an approved provider
    slug can produce a route, a hosted provider needs its own credential (a
    missing key is not a configured provider), and a provider without a model
    can never build a request.
    """
    style = NOTE_REQUEST_STYLE.get(slug)
    if slug not in APPROVED_LLM_PROVIDERS or style is None:
        return None
    key, base, model = note_slot_credentials(settings, slug)
    # Every hosted provider has a documented default model used when the
    # operator does not name one; the generic gateway has none.
    model = model or DEFAULT_NOTE_MODELS.get(slug, "")
    base = base or NOTE_BASE_URL_DEFAULTS.get(slug, "")
    if slug == OPENAI_COMPATIBLE:
        # A local vLLM/Ollama server may need no key, but the base URL is
        # always explicit: a generic route never defaults to a third party.
        if not base:
            return None
    elif not key:
        return None
    if not model:
        return None
    return NoteRoute(
        slug=slug,
        label=NOTE_PROVIDER_LABELS[slug],
        style=style,
        base_url=normalize_note_base_url(base, slug),
        model=model,
        api_key=_normalize_api_key(key),
        json_object_mode=settings.note_json_mode and slug in NOTE_JSON_OBJECT_PROVIDERS,
        extra_headers=(
            tuple(getattr(settings, "openai_compat_headers", ()) or ())
            if slug == OPENAI_COMPATIBLE else ()
        ),
        timeout_seconds=(
            float(getattr(settings, "openai_compat_timeout", 0.0) or 0.0)
            if slug == OPENAI_COMPATIBLE else 0.0
        ),
    )


def note_route_problems(settings: NoteSettings) -> list[str]:
    """Credential-free reasons an explicitly selected provider cannot route.

    Only providers the operator selected (``LLM_PROVIDER``/``LLM_FALLBACK``, or
    ``openai_compatible`` named in ``NOTE_PROVIDERS``) are reported; an unused
    hosted provider without a key is the normal case, not a problem. Messages
    name variables only, never their values.
    """
    problems: list[str] = []
    selected = note_route_order(settings)
    explicit = explicit_llm_selection(settings)
    for slug in selected:
        if not explicit and slug != OPENAI_COMPATIBLE:
            continue
        if _note_route(settings, slug) is not None:
            continue
        missing = _missing_route_settings(settings, slug)
        problems.append(
            f"LLM provider {slug} is selected but not configured; set "
            f"{' and '.join(missing) or 'its credentials'}."
        )
    return problems


def _missing_route_settings(settings: NoteSettings, slug: str) -> list[str]:
    key, base, model = note_slot_credentials(settings, slug)
    if slug == OPENAI_COMPATIBLE:
        missing = []
        if not base:
            missing.append("OPENAI_COMPAT_BASE_URL")
        if not model:
            missing.append("OPENAI_COMPAT_MODEL")
        return missing
    if not key:
        return [f"{slug.upper()}_API_KEY"]
    return []


def openai_compat_url_problem(base_url: str) -> str | None:
    """A safe diagnostic for a generic gateway URL that would leak its key.

    Credentials belong in ``OPENAI_COMPAT_API_KEY``; a userinfo part would be
    logged by proxies. Plain HTTP is only accepted for a loopback/private host
    (a local vLLM/Ollama) because the bearer key would otherwise cross the
    network unencrypted.
    """
    parsed = urlsplit(base_url)
    if not parsed.scheme or not parsed.netloc:
        return "OPENAI_COMPAT_BASE_URL must be an absolute http(s) URL ending in the API version (e.g. /v1)."
    if parsed.scheme.lower() not in ("http", "https"):
        return "OPENAI_COMPAT_BASE_URL must use http or https."
    if parsed.username or parsed.password:
        return (
            "OPENAI_COMPAT_BASE_URL must not contain credentials; put the key only in "
            "OPENAI_COMPAT_API_KEY."
        )
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() == "http" and not _is_local_host(host):
        return (
            "OPENAI_COMPAT_BASE_URL uses plain HTTP for a non-local host; use HTTPS so the "
            "API key and lecture text are not sent unencrypted."
        )
    return None


def _is_local_host(host: str) -> bool:
    import ipaddress

    if host in ("localhost", "") or host.endswith(".localhost") or host.endswith(".internal"):
        return True
    if "." not in host and ":" not in host:
        # A single-label name (a Docker/Compose service such as ``ollama``)
        # only resolves on a private network.
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address.is_link_local


def note_routes(settings: NoteSettings) -> tuple[NoteRoute, ...]:
    """The ordered, eligible note providers — the note pipeline's whole policy."""
    routes: list[NoteRoute] = []
    for slug in note_route_order(settings):
        route = _note_route(settings, slug)
        if route is not None:
            routes.append(route)
    return tuple(routes)


def avalai_main_api_problem(base_url: str) -> str | None:
    """Return a safe diagnostic for an AvalAI URL unsuitable for this route.

    The ``avalai`` note provider deliberately speaks only AvalAI's documented
    OpenAI-compatible main API (``https://api.avalai.ir/v1``). The User API
    (``/user/v1``) and Google-native ``/v1beta`` use different endpoint
    families and must never receive a chat-completions payload or this route's
    bearer credential by mistake.
    """
    parsed = urlsplit(base_url)
    host = (parsed.hostname or "").lower()
    if host != "api.avalai.ir":
        # A deliberate private proxy remains supported; only validate the
        # official host whose documented endpoint families are unambiguous.
        return None
    if parsed.scheme.lower() != "https":
        return (
            "AVALAI_BASE_URL must use HTTPS for api.avalai.ir; use "
            "https://api.avalai.ir/v1."
        )
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return (
            "AVALAI_BASE_URL must not contain credentials, a query string, or a fragment; "
            "put the key only in AVALAI_API_KEY."
        )
    path = parsed.path.rstrip("/") or "/"
    if path == "/user/v1" or path.startswith("/user/v1/"):
        return (
            "AVALAI_BASE_URL points at AvalAI's User API (/user/v1), not its "
            "OpenAI-compatible Chat Completions API; use https://api.avalai.ir/v1."
        )
    if path == "/v1beta" or path.startswith("/v1beta/"):
        return (
            "AVALAI_BASE_URL points at AvalAI's Google-native /v1beta API, which is not "
            "compatible with this chat-completions route; use https://api.avalai.ir/v1."
        )
    return None


def note_route_summary(settings: NoteSettings) -> list[str]:
    """Credential-free lines describing the *effective* note configuration.

    ``Settings`` is built once at process start, so this is what the running
    application will actually attempt. Only slugs, labels, model ids and non-secret
    numeric/boolean settings are included: no API keys, base URLs (which can
    carry a key in their query string), prompts or transcript content. Safe to
    print from ``--check`` or an operator probe.
    """
    routes = note_routes(settings)
    primary = getattr(settings, "llm_provider", "")
    lines = [
        f"Provider order: {', '.join(route.slug for route in routes) or '(none)'}",
        (
            f"Selection: explicit LLM_PROVIDER={primary} "
            f"LLM_FALLBACK={','.join(getattr(settings, 'llm_fallback', ())) or '(none)'}"
            if primary else "Selection: NOTE_PROVIDERS policy (task priorities apply)"
        ),
        f"Declared NOTE_PROVIDERS: {', '.join(settings.note_providers) or '(none)'}",
        f"Structured output: {'enabled' if settings.note_structured_output else 'disabled'}",
        f"Reasoning effort: {settings.note_reasoning_effort or '(provider default)'}",
        f"Maximum output tokens: {settings.note_max_output_tokens}",
        f"Gemini 3.x thinking level: {settings.gemini_thinking_level}",
        "Active providers:",
    ]
    if not routes:
        lines.append("  (none; raw transcript only)")
    for route in routes:
        lines.append(f"  - {route.slug}: {route.label} model={route.model}")
    return lines
