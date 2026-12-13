"""Note-provider policy: the allowlist, routing and URL healing.

``NOTE_PROVIDERS`` *is* the failover policy. This module turns settings into the
ordered tuple of eligible :class:`NoteRoute` objects, and nothing else in the
process may decide which provider a request may reach.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit, urlunsplit

from .constants import (
    APPROVED_LLM_PROVIDERS,
    DEFAULT_NOTE_MODELS,
    NOTE_BASE_URL_DEFAULTS,
    NOTE_JSON_OBJECT_PROVIDERS,
    NOTE_PROVIDER_LABELS,
    NOTE_PROVIDER_SLUGS,
    NOTE_REQUEST_STYLE,
)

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
    api_key: str
    json_object_mode: bool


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
    else:  # not an approved provider: no credential can ever be resolved
        return "", "", ""
    return _normalize_api_key(key), normalize_note_base_url(base, slug), model.strip()


def note_route_order(settings: NoteSettings) -> tuple[str, ...]:
    """The configured eligible order, with OpenRouter always last."""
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
    # Every approved provider has a documented default model used when the
    # operator does not name one.
    model = model or DEFAULT_NOTE_MODELS.get(slug, "")
    if not key:
        return None
    if not model:
        return None
    return NoteRoute(
        slug=slug,
        label=NOTE_PROVIDER_LABELS[slug],
        style=style,
        base_url=normalize_note_base_url(base or NOTE_BASE_URL_DEFAULTS[slug], slug),
        model=model,
        api_key=_normalize_api_key(key),
        json_object_mode=settings.note_json_mode and slug in NOTE_JSON_OBJECT_PROVIDERS,
    )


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
    lines = [
        f"Provider order: {', '.join(route.slug for route in routes) or '(none)'}",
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
