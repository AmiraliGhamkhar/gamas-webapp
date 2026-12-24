"""Credential-free provider overview for the admin status page.

One read-only view of which booklet-generation (LLM) and speech-to-text (ASR)
providers this process will actually attempt, in which order, and whether each
is configured. It carries slugs, labels, model ids, hostnames, booleans and
numeric limits only: never an API key, a header value, a full base URL (whose
query string could carry a credential), a prompt or any transcript/audio data.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from .asr.routing import provider_status as asr_provider_status
from .config import (
    NOTE_PROVIDER_LABELS,
    NOTE_PROVIDER_SLUGS,
    Settings,
    explicit_llm_selection,
    note_route_order,
    note_route_problems,
    note_routes,
)


def _host(url: str) -> str:
    """The hostname of a base URL (no scheme, port, path, query or userinfo)."""
    return (urlsplit(url).hostname or "").lower()


def llm_overview(settings: Settings) -> dict[str, Any]:
    """The effective booklet-generation provider order and per-provider state."""
    routes = {route.slug: route for route in note_routes(settings)}
    order = note_route_order(settings)
    explicit = explicit_llm_selection(settings)
    providers: list[dict[str, Any]] = []
    for slug in NOTE_PROVIDER_SLUGS:
        route = routes.get(slug)
        selected = slug in order
        providers.append({
            "slug": slug,
            "label": NOTE_PROVIDER_LABELS[slug],
            "selected": selected,
            "position": order.index(slug) + 1 if selected else None,
            "configured": route is not None,
            "model": route.model if route is not None else "",
            "host": _host(route.base_url) if route is not None else "",
            "credential_configured": bool(route.api_key) if route is not None else False,
        })
    return {
        "mode": "explicit" if explicit else "policy",
        "primary": getattr(settings, "llm_provider", "") or None,
        "fallback": list(getattr(settings, "llm_fallback", ()) or ()),
        "order": [slug for slug in order if slug in routes],
        "providers": providers,
        "problems": note_route_problems(settings),
    }


def asr_overview(
    settings: Settings, health: dict[str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    """The effective speech-to-text provider order, configuration and health."""
    health = health or {}
    rows = asr_provider_status(settings)
    for row in rows:
        record = health.get(str(row["name"]))
        row["health"] = (
            {
                "healthy": bool(record.get("healthy", True)),
                "consecutive_failures": int(record.get("consecutive_failures") or 0),
                "last_error_at": record.get("last_error_at"),
                "last_error_code": record.get("last_error_code"),
            }
            if record else None
        )
    return {
        "mode": "explicit" if getattr(settings, "asr_provider", "") else "policy",
        "primary": getattr(settings, "asr_provider", "") or None,
        "fallback": list(getattr(settings, "asr_fallback", ()) or ()),
        "order": list(settings.asr_providers),
        "external_transfer_allowed": bool(settings.asr_allow_external_transfer),
        "consent_required": bool(settings.asr_consent_required),
        "providers": rows,
    }


def provider_overview(
    settings: Settings, asr_health: dict[str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Both provider families, ready to serialize into an admin response."""
    return {"llm": llm_overview(settings), "asr": asr_overview(settings, asr_health)}
