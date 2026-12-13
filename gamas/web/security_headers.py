"""Baseline security headers applied to every response of the web surface.

One WSGI middleware (:func:`with_security_headers`) wraps the composed app so
API JSON, the admin dispatcher, the SPA shell, static assets, ranges,
redirects and errors all carry the same baseline. A header a handler already
set (for example the ``nosniff``/``Referrer-Policy`` pair that
:data:`gamas.http.wsgi.SECURITY_HEADERS` adds to most responses) is never
duplicated or overridden.
"""

from __future__ import annotations

from typing import Any, Callable

from .context import session_cookie_flags

#: Content-Security-Policy for the SPA HTML shell, sent *report-only* for now so
#: a directive the bundle still needs is reported instead of breaking the app.
#: It covers what web/ actually loads: Vite-hashed same-origin scripts/styles,
#: self-hosted @fontsource fonts (small subsets may be inlined as data: URIs),
#: React ``style=`` attributes and offline.html's inline <style>
#: ('unsafe-inline' styles only), TinyASR's WebAssembly.instantiate
#: ('wasm-unsafe-eval'), its module worker (same origin) and the multithread
#: helper worker built from a Blob URL (worker-src blob:), decoded-media
#: object URLs (media-src blob:) and image previews (img-src data: blob:).
#: Generated learning/review HTML artifacts carry their own stricter meta CSP and
#: are served as attachments, which never receive this header.
SPA_CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self' 'wasm-unsafe-eval'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "media-src 'self' blob:",
        "worker-src 'self' blob:",
        "manifest-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "frame-ancestors 'none'",
    )
)
HSTS_VALUE = "max-age=31536000; includeSubDomains"

_BASELINE_RESPONSE_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("X-Frame-Options", "DENY"),
)


def _header_value(headers: list[tuple[str, str]], wanted: str) -> str:
    return next((value for name, value in headers if name.lower() == wanted), "")


def _wants_spa_csp(headers: list[tuple[str, str]], present: set[str]) -> bool:
    content_type = _header_value(headers, "content-type")
    disposition = _header_value(headers, "content-disposition")
    return (
        content_type.split(";", 1)[0].strip().lower() == "text/html"
        and not disposition.strip().lower().startswith("attachment")
        and "content-security-policy" not in present
        and "content-security-policy-report-only" not in present
    )


def apply_security_headers(
    environ: dict[str, Any], headers: list[tuple[str, str]]
) -> list[tuple[str, str]]:
    """Return ``headers`` plus the security headers every response carries.

    A header the handler already set is never duplicated or overridden. HSTS
    is only sent on HTTPS requests (same scheme detection as session cookies),
    and the report-only CSP only on inline HTML documents: an attachment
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
        out.append(("Content-Security-Policy-Report-Only", SPA_CONTENT_SECURITY_POLICY))
    return out


def with_security_headers(inner: Callable) -> Callable:
    """WSGI middleware applying :func:`apply_security_headers` to every response."""

    def secured_app(environ: dict[str, Any], start_response: Callable) -> Any:
        def secured_start_response(
            status: str, headers: list[tuple[str, str]], exc_info: Any = None
        ) -> Any:
            secured = apply_security_headers(environ, headers)
            if exc_info is not None:
                return start_response(status, secured, exc_info)
            return start_response(status, secured)

        return inner(environ, secured_start_response)

    return secured_app
