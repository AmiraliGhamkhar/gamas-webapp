"""Baseline security headers applied to every response of the web surface.

One WSGI middleware (:func:`with_security_headers`) wraps the composed app so
API JSON, the admin dispatcher, the SPA shell, static assets, ranges,
redirects and errors all carry the same baseline. A header a handler already
set (for example the ``nosniff``/``Referrer-Policy`` pair that
:data:`gamas.http.wsgi.SECURITY_HEADERS` adds to most responses) is never
duplicated or overridden.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

from .context import session_cookie_flags

#: SHA-256 of the one inline <style> in web/public/offline.html (tests keep the
#: two in step). It must stay self-contained because it is shown offline.
OFFLINE_PAGE_STYLE_HASH = "'sha256-KyikcDn56a2UVLOG5P3GwFbJbjrj3zuFqEZ+pT1CKAc='"

#: Operator opt-ins for deployments that load from another HTTPS origin.
CSP_CONNECT_SRC_ENV = "GAMAS_CSP_CONNECT_SRC"
CSP_IMG_SRC_ENV = "GAMAS_CSP_IMG_SRC"

# One exact origin: no wildcard, path, userinfo, quote or directive separator.
_HTTPS_ORIGIN = re.compile(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?")

logger = logging.getLogger(__name__)


def _extra_sources(name: str, raw: str) -> tuple[str, ...]:
    """Valid origins from a comma/space separated setting; others are dropped."""
    accepted: list[str] = []
    for token in raw.replace(",", " ").split():
        origin = token.rstrip("/")
        if _HTTPS_ORIGIN.fullmatch(origin):
            accepted.append(origin)
        else:
            logger.warning("Ignoring invalid origin in %s: %r", name, token)
    return tuple(dict.fromkeys(accepted))


def spa_content_security_policy(*, connect_src: str = "", img_src: str = "") -> str:
    """The enforced policy. Arguments are the raw operator settings.

    ``'wasm-unsafe-eval'`` lets TinyASR compile WebAssembly (not JS ``eval``);
    ``worker-src blob:`` is its multithread helper; ``media-src blob:`` reads a
    chosen recording's duration; ``img-src data:`` is an inline SVG texture.
    React sets styles through the CSSOM, so no ``'unsafe-inline'`` is needed.
    """
    images = ("'self'", "data:", *_extra_sources(CSP_IMG_SRC_ENV, img_src))
    connections = ("'self'", *_extra_sources(CSP_CONNECT_SRC_ENV, connect_src))
    return "; ".join(
        (
            "default-src 'self'",
            "script-src 'self' 'wasm-unsafe-eval'",
            f"style-src 'self' {OFFLINE_PAGE_STYLE_HASH}",
            f"img-src {' '.join(images)}",
            "font-src 'self'",
            f"connect-src {' '.join(connections)}",
            "media-src 'self' blob:",
            "worker-src 'self' blob:",
            "manifest-src 'self'",
            "frame-src 'none'",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        )
    )


#: The policy with no operator additions.
SPA_CONTENT_SECURITY_POLICY = spa_content_security_policy()
HSTS_VALUE = "max-age=31536000; includeSubDomains"

_BASELINE_RESPONSE_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("X-Frame-Options", "DENY"),
)


def _header_value(headers: list[tuple[str, str]], wanted: str) -> str:
    return next((value for name, value in headers if name.lower() == wanted), "")


#: Documents, and scripts too: a dedicated or service worker is governed by the
#: policy on its own script response, not by the page that started it.
_CSP_CONTENT_TYPES = frozenset({"text/html", "text/javascript", "application/javascript"})


def _wants_spa_csp(headers: list[tuple[str, str]], present: set[str]) -> bool:
    content_type = _header_value(headers, "content-type")
    disposition = _header_value(headers, "content-disposition")
    return (
        content_type.split(";", 1)[0].strip().lower() in _CSP_CONTENT_TYPES
        and not disposition.strip().lower().startswith("attachment")
        and "content-security-policy" not in present
        and "content-security-policy-report-only" not in present
    )


def apply_security_headers(
    environ: dict[str, Any],
    headers: list[tuple[str, str]],
    policy: str = SPA_CONTENT_SECURITY_POLICY,
) -> list[tuple[str, str]]:
    """Return ``headers`` plus the security headers every response carries.

    A header the handler already set is never duplicated or overridden. HSTS
    is only sent on HTTPS requests (same scheme detection as session cookies),
    and the enforced CSP only on inline HTML and script responses: an attachment
    download keeps whatever policy its own bytes declare.
    """
    present = {name.lower() for name, _value in headers}
    out = list(headers)
    for name, value in _BASELINE_RESPONSE_HEADERS:
        if name.lower() not in present:
            out.append((name, value))
    secure, _samesite = session_cookie_flags(environ)
    if secure and "strict-transport-security" not in present:
        out.append(("Strict-Transport-Security", HSTS_VALUE))
    if _wants_spa_csp(headers, present):
        out.append(("Content-Security-Policy", policy))
    return out


def with_security_headers(
    inner: Callable, *, policy: str = SPA_CONTENT_SECURITY_POLICY
) -> Callable:
    """WSGI middleware applying :func:`apply_security_headers` to every response."""

    def secured_app(environ: dict[str, Any], start_response: Callable) -> Any:
        def secured_start_response(
            status: str, headers: list[tuple[str, str]], exc_info: Any = None
        ) -> Any:
            secured = apply_security_headers(environ, headers, policy)
            if exc_info is not None:
                return start_response(status, secured, exc_info)
            return start_response(status, secured)

        return inner(environ, secured_start_response)

    return secured_app
