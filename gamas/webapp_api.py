"""Stdlib WSGI JSON API & static Gamas Web SPA handler for cPanel Passenger.

The routes themselves live in :mod:`gamas.api` (one module per domain, wired
into :data:`gamas.api.routes.ROUTER`); this module composes them into the WSGI
callable and keeps the process-wide settings cache.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import mimetypes
import re
from pathlib import Path
from typing import Any, Callable

from . import payment_gateway, web_rbac, web_auth
from .api.context import AppServices, RequestContext, with_db
from .api.http import (
    AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE,
    AUTH_OTP_POSTS_PER_IP_PER_MINUTE,
    COMPRESSIBLE_SUFFIXES as _COMPRESSIBLE_SUFFIXES,
    GZIP_MIN_BYTES as _GZIP_MIN_BYTES,
    STREAM_THRESHOLD_BYTES as _STREAM_THRESHOLD_BYTES,
    SlidingWindowLimiter as _SlidingWindowLimiter,
    accepts_gzip as _accepts_gzip,
    cookie_value as _cookie_value,
    csrf_error as _csrf_error,
    decode_path_info as _decode_path_info,
    gzip_bytes as _gzip_bytes,
    parse_byte_range as _parse_byte_range,
    set_cookie as _set_cookie,
    stream_file_range as _stream_file_range,
)
from .api.routes import ROUTER
from .api.security import (
    HSTS_VALUE,
    SPA_CONTENT_SECURITY_POLICY,
    apply_security_headers,
    with_security_headers,
)
from .config import PROJECT_DIR, Settings, from_web_env
from .db import Database
from .http_utils import _SECURITY_HEADERS, _json_response, _paging, _query_params, _read_json_body

__all__ = [
    "AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE",
    "AUTH_OTP_POSTS_PER_IP_PER_MINUTE",
    "HSTS_VALUE",
    "SPA_CONTENT_SECURITY_POLICY",
    "apply_security_headers",
    "make_wsgi_app",
    "with_security_headers",
]

logger = logging.getLogger(__name__)


# Match paths before authentication so an unknown API path never falls through
# to the SPA and is consistently 404. Keep in sync with the handlers below.
_API_PATHS = ROUTER.literal_paths | frozenset({
    "/api/v1/me",
    "/api/v1/me/plan",
    "/api/v1/me/credits", "/api/v1/me/referrals",
    "/api/v1/me/credits/events",
    "/api/v1/auth/session", "/api/v1/auth/register", "/api/v1/auth/login",
    "/api/v1/auth/logout", "/api/v1/auth/password/recovery",
    "/api/v1/auth/password/recovery/verify", "/api/v1/auth/password/reset",
    "/api/v1/auth/password/change", "/api/v1/auth/verify/email",
    "/api/v1/auth/verify/email/resend",
})
_API_PATH_PATTERNS = ROUTER.patterns


def _known_api_path(path: str) -> bool:
    return (
        path in _API_PATHS
        or any(pattern.fullmatch(path) for pattern in _API_PATH_PATTERNS)
    )


# --------------------------------------------------------------- settings cache
_env_settings_cache: tuple[tuple[Any, ...], Settings] | None = None


def _env_file_stamp() -> tuple[Any, ...]:
    """Cheap staleness key for the ``.env`` files ``from_env`` would load."""
    stamp: list[Any] = []
    for candidate in (PROJECT_DIR / ".env", Path.cwd() / ".env"):
        try:
            stat = candidate.stat()
        except OSError:
            stamp.append(None)
        else:
            stamp.append((stat.st_mtime_ns, stat.st_size))
    return tuple(stamp)


def _cached_env_settings() -> Settings:
    """``from_env()`` once per process; re-parsed only when ``.env`` changes.

    Production calls ``make_wsgi_app()`` without explicit settings, and parsing
    ~100 environment variables on every request cost ~0.4 ms for a result that
    only changes when the deployment file changes.
    """
    global _env_settings_cache
    key = _env_file_stamp()
    if _env_settings_cache is not None and _env_settings_cache[0] == key:
        return _env_settings_cache[1]
    settings = from_web_env()
    _env_settings_cache = (key, settings)
    return settings



def make_wsgi_app(
    settings: Settings | None = None,
    *,
    web_dist: Path | None = None,
    miniapp_dist: Path | None = None,
    private_assets_dir: Path | None = None,
    root_spa: bool = False,
    otp_sender: web_auth.OtpSender | None = None,
    gateway: payment_gateway.PaymentGateway | None = None,
) -> Callable:
    """Create a WSGI callable for ``/api/*``, ``/api/v1/*``, and the Gamas Web SPA.

    ``otp_sender`` is the one-time-code delivery channel for web verification
    and recovery. ``None`` defers to :func:`web_auth.otp_sender_from_env`; with
    nothing configured, the dependent flows are refused honestly (``503``)
    instead of pretending a message was sent.
    ``gateway`` is the online payment gateway adapter; ``None`` defers to
    :func:`payment_gateway.payment_gateway_from_env`.
    """
    resolved_dist = web_dist if web_dist is not None else miniapp_dist
    dist_dir = (
        Path(resolved_dist)
        if resolved_dist is not None
        else Path(__file__).resolve().parent.parent / "web" / "dist"
    )
    otp_delivery = (
        otp_sender if otp_sender is not None else web_auth.otp_sender_from_env()
    )
    pay_gateway = (
        gateway
        if gateway is not None
        else payment_gateway.payment_gateway_from_env()
    )
    # Per-app (per-worker) IP budgets for auth & payment POSTs.
    _credential_limiter = _SlidingWindowLimiter(
        AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE, 60.0
    )
    _otp_limiter = _SlidingWindowLimiter(AUTH_OTP_POSTS_PER_IP_PER_MINUTE, 60.0)
    _payment_limiter = _SlidingWindowLimiter(20, 60.0)

    def _get_settings() -> Settings:
        return settings if settings is not None else _cached_env_settings()

    def _assets_root(cfg: Settings) -> Path:
        if private_assets_dir is not None:
            return Path(private_assets_dir)
        return Path(cfg.temp_dir).parent / "private_assets"

    _with_db = with_db
    services = AppServices(
        settings=settings,
        settings_loader=_cached_env_settings,
        dist_dir=dist_dir,
        root_spa=root_spa,
        private_assets_dir=private_assets_dir,
        otp_sender=otp_delivery,
        gateway=pay_gateway,
        credential_limiter=_credential_limiter,
        otp_limiter=_otp_limiter,
        payment_limiter=_payment_limiter,
    )

    # ------------------------------------------------------------ web sessions
    AUTH_PREFIX = "/api/v1/auth/"
    _MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
    _AUTH_STATUS = {
        400: "400 Bad Request",
        401: "401 Unauthorized",
        403: "403 Forbidden",
        409: "409 Conflict",
        429: "429 Too Many Requests",
    }

    def _session_cookies(
        environ: dict[str, Any], cookie_token: str, csrf_token: str
    ) -> list[tuple[str, str]]:
        max_age = web_auth.SESSION_TTL_DAYS * 86_400
        return [
            _set_cookie(
                environ,
                web_auth.SESSION_COOKIE,
                cookie_token,
                http_only=True,
                max_age=max_age,
            ),
            _set_cookie(
                environ,
                web_auth.CSRF_COOKIE,
                csrf_token,
                http_only=False,
                max_age=max_age,
            ),
        ]

    def _auth_routes(
        environ: dict[str, Any],
        start_response: Callable,
        cfg: Settings,
        method: str,
        path: str,
    ) -> list[bytes] | None:
        """The independent web session endpoints; ``None`` when not one of them."""
        if not path.startswith(AUTH_PREFIX):
            return None
        sub = path[len(AUTH_PREFIX):]

        # --- session restoration (public) --------------------------------
        if sub == "session" and method in {"GET", "HEAD"}:
            headers: list[tuple[str, str]] = []
            raw = _cookie_value(environ, web_auth.SESSION_COOKIE)
            session = (
                asyncio.run(_with_db(cfg, lambda db: web_auth.load_session(db, raw)))
                if raw
                else None
            )
            user = None
            if session is not None:
                active_uid = session.user_id
                user = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.web_user_payload(
                            db, active_uid, admin_ids=cfg.admin_ids
                        ),
                    )
                )
                if user is None:
                    session = None
            csrf_token = _cookie_value(environ, web_auth.CSRF_COOKIE)
            if session is not None:
                # Keep the readable CSRF cookie synchronized with the session's
                # persisted digest so a dropped/stale cookie never wedges mutations.
                if not csrf_token or not hmac.compare_digest(
                    web_auth.token_digest(csrf_token), session.csrf_hash
                ):
                    csrf_token = asyncio.run(
                        _with_db(
                            cfg, lambda db: web_auth.rotate_session_csrf(db, raw)
                        )
                    )
                    headers.append(
                        _set_cookie(
                            environ,
                            web_auth.CSRF_COOKIE,
                            csrf_token,
                            http_only=False,
                            max_age=web_auth.SESSION_TTL_DAYS * 86_400,
                        )
                    )
            elif not csrf_token:
                csrf_token = web_auth.new_token()
                headers.append(
                    _set_cookie(
                        environ,
                        web_auth.CSRF_COOKIE,
                        csrf_token,
                        http_only=False,
                        max_age=web_auth.SESSION_TTL_DAYS * 86_400,
                    )
                )
            if raw and session is None:
                # A dead or expired cookie is cleared so the browser stops
                # sending it; the client is told the session expired.
                headers.append(
                    _set_cookie(
                        environ, web_auth.SESSION_COOKIE, "", http_only=True, max_age=0
                    )
                )
            return _json_response(
                start_response,
                "200 OK",
                {
                    "authenticated": session is not None,
                    "user": user,
                    "csrf_token": csrf_token,
                    "session_expired": bool(raw) and session is None,
                },
                method=method,
                extra_headers=headers,
            )

        if method != "POST":
            return _json_response(
                start_response, "404 Not Found", {"error": "not found"}, method=method
            )

        # Per-IP budgets for credential probing and OTP email flows. Checked
        # before any hashing or delivery work so a noisy client cannot make the
        # process expensive; the durable per-account limits still apply below.
        _otp_routes = {
            "verify/email",
            "verify/email/resend",
            "password/recovery",
            "password/recovery/verify",
            "password/reset",
        }
        _limiter = _otp_limiter if sub in _otp_routes else _credential_limiter
        if not _limiter.allow(str(environ.get("REMOTE_ADDR") or "")):
            return _json_response(
                start_response,
                "429 Too Many Requests",
                {"error": "rate_limited"},
            )

        # Every state-changing auth call needs the double-submit CSRF pair, so
        # a third-party page can never post a login or recovery form on behalf
        # of a visiting browser.
        csrf_err = _csrf_error(environ, None)
        if csrf_err:
            return _json_response(
                start_response, "403 Forbidden", {"error": csrf_err}
            )
        body = _read_json_body(environ)

        def _auth_error(exc: web_auth.AuthError) -> list[bytes]:
            status = _AUTH_STATUS.get(exc.status, "400 Bad Request")
            return _json_response(start_response, status, {"error": exc.code})

        def _issue_session(
            user: dict[str, Any],
            *,
            status: str = "200 OK",
            extra: dict[str, Any] | None = None,
        ) -> list[bytes]:
            # Session fixation: whatever session the request presented is
            # revoked before the fresh one is issued, so a planted cookie can
            # never survive the moment of authentication.
            presented = _cookie_value(environ, web_auth.SESSION_COOKIE)
            if presented:
                asyncio.run(
                    _with_db(cfg, lambda db: web_auth.revoke_session(db, presented))
                )
            cookie_token, csrf_token, _session = asyncio.run(
                _with_db(cfg, lambda db: web_auth.create_session(db, user["user_id"]))
            )
            # The session's role is resolved from the database plus ADMIN_IDS
            # so the client only mirrors what the server will enforce.
            role = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_rbac.effective_role(
                        db, int(user["user_id"]), admin_ids=cfg.admin_ids
                    ),
                )
            )
            user["role"] = role
            user["admin"] = web_rbac.has_role(role, web_rbac.ROLE_ADMIN)
            payload: dict[str, Any] = {"user": user, "csrf_token": csrf_token}
            if extra:
                payload.update(extra)
            return _json_response(
                start_response,
                status,
                payload,
                extra_headers=_session_cookies(environ, cookie_token, csrf_token),
            )

        # --- registration ------------------------------------------------
        if sub == "register":
            try:
                user = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.create_web_account(
                            db,
                            email=body.get("email"),
                            password=body.get("password"),
                            display_name=body.get("display_name"),
                            referral_code=body.get("referral_code"),
                        ),
                    )
                )
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            # Verification is best-effort and never blocks registration: when
            # no delivery provider is configured (or delivery fails) the
            # account simply stays unverified and the response says exactly
            # that — the client never pretends a message was sent.
            # Outbound SMTP/HTTP runs outside ``_with_db`` so slow providers
            # never stall other requests behind the DatabaseBroker lock.
            verification_sent = False
            if otp_delivery is not None and user is not None:
                reg_email = str(user["email"])
                prepared = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.prepare_otp(
                            db,
                            purpose=web_auth.PURPOSE_EMAIL_VERIFICATION,
                            identifier=reg_email,
                        ),
                    )
                )
                if prepared is not None:
                    otp_id, raw_code = prepared
                    verification_sent = web_auth.deliver_otp_sync(
                        otp_delivery,
                        otp_id=otp_id,
                        purpose=web_auth.PURPOSE_EMAIL_VERIFICATION,
                        identifier=reg_email,
                        code=raw_code,
                    )
                    if not verification_sent:
                        asyncio.run(
                            _with_db(
                                cfg,
                                lambda db: web_auth.cancel_undelivered_otp(db, otp_id),
                            )
                        )
            return _issue_session(
                user,
                status="201 Created",
                extra={"verification_sent": verification_sent},
            )

        # --- login -------------------------------------------------------
        if sub == "login":
            try:
                user = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.authenticate_password(
                            db, email=body.get("email"), password=body.get("password")
                        ),
                    )
                )
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            return _issue_session(user)

        # --- logout ------------------------------------------------------
        if sub == "logout":
            raw = _cookie_value(environ, web_auth.SESSION_COOKIE)
            if raw:
                asyncio.run(_with_db(cfg, lambda db: web_auth.revoke_session(db, raw)))
            # Rotate to a fresh anonymous CSRF cookie rather than deleting it,
            # so a user who logs out can immediately log back in or register
            # without hitting a client-side csrf_required error.
            anon_csrf = web_auth.new_token()
            return _json_response(
                start_response,
                "200 OK",
                {"ok": True},
                extra_headers=[
                    _set_cookie(
                        environ, web_auth.SESSION_COOKIE, "", http_only=True, max_age=0
                    ),
                    _set_cookie(
                        environ,
                        web_auth.CSRF_COOKIE,
                        anon_csrf,
                        http_only=False,
                        max_age=web_auth.SESSION_TTL_DAYS * 86_400,
                    ),
                ],
            )

        # --- email verification -----------------------------------------
        if sub == "verify/email":
            email = str(body.get("email") or "").strip().lower()
            if not asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.verify_otp(
                        db,
                        purpose=web_auth.PURPOSE_EMAIL_VERIFICATION,
                        identifier=email,
                        code=body.get("code"),
                    ),
                )
            ):
                return _json_response(
                    start_response, "400 Bad Request", {"error": "invalid_code"}
                )
            user_id = asyncio.run(
                _with_db(cfg, lambda db: web_auth.user_id_for_email(db, email))
            )
            if user_id is not None:
                asyncio.run(
                    _with_db(cfg, lambda db: web_auth.mark_email_verified(db, user_id))
                )
            return _json_response(start_response, "200 OK", {"ok": True})

        if sub == "verify/email/resend":
            if otp_delivery is None:
                return _json_response(
                    start_response,
                    "503 Service Unavailable",
                    {"error": "delivery_unavailable"},
                )
            try:
                email = web_auth.normalize_email(body.get("email"))
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            user_id = asyncio.run(
                _with_db(cfg, lambda db: web_auth.user_id_for_email(db, email))
            )
            if user_id is not None:
                prepared = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.prepare_otp(
                            db,
                            purpose=web_auth.PURPOSE_EMAIL_VERIFICATION,
                            identifier=email,
                        ),
                    )
                )
                if prepared is not None:
                    otp_id, raw_code = prepared
                    if not web_auth.deliver_otp_sync(
                        otp_delivery,
                        otp_id=otp_id,
                        purpose=web_auth.PURPOSE_EMAIL_VERIFICATION,
                        identifier=email,
                        code=raw_code,
                    ):
                        asyncio.run(
                            _with_db(
                                cfg,
                                lambda db: web_auth.cancel_undelivered_otp(db, otp_id),
                            )
                        )
            return _json_response(start_response, "202 Accepted", {"status": "accepted"})

        # --- password recovery ------------------------------------------
        if sub == "password/recovery":
            if otp_delivery is None:
                # Honest refusal: nothing was or will be sent. This answer is
                # independent of whether the email has an account.
                return _json_response(
                    start_response,
                    "503 Service Unavailable",
                    {"error": "delivery_unavailable"},
                )
            try:
                email = web_auth.normalize_email(body.get("email"))
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            user_id = asyncio.run(
                _with_db(cfg, lambda db: web_auth.user_id_for_email(db, email))
            )
            if user_id is not None:
                prepared = asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.prepare_otp(
                            db,
                            purpose=web_auth.PURPOSE_PASSWORD_RESET,
                            identifier=email,
                        ),
                    )
                )
                if prepared is not None:
                    otp_id, raw_code = prepared
                    if not web_auth.deliver_otp_sync(
                        otp_delivery,
                        otp_id=otp_id,
                        purpose=web_auth.PURPOSE_PASSWORD_RESET,
                        identifier=email,
                        code=raw_code,
                    ):
                        asyncio.run(
                            _with_db(
                                cfg,
                                lambda db: web_auth.cancel_undelivered_otp(db, otp_id),
                            )
                        )
            # Enumeration-resistant: identical answer for unknown emails.
            return _json_response(
                start_response, "202 Accepted", {"status": "accepted"}
            )

        if sub == "password/recovery/verify":
            email = str(body.get("email") or "").strip().lower()
            ok = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.verify_otp(
                        db,
                        purpose=web_auth.PURPOSE_PASSWORD_RESET,
                        identifier=email,
                        code=body.get("code"),
                    ),
                )
            )
            if not ok:
                return _json_response(
                    start_response, "400 Bad Request", {"error": "invalid_code"}
                )
            grant = asyncio.run(
                _with_db(cfg, lambda db: web_auth.issue_reset_grant(db, email=email))
            )
            return _json_response(start_response, "200 OK", {"reset_token": grant})

        if sub == "password/reset":
            # Validate the new password BEFORE consuming the one-use reset token
            # so a typo/weak password does not force a brand-new recovery email.
            try:
                web_auth.validate_password(body.get("password"))
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            email = asyncio.run(
                _with_db(
                    cfg, lambda db: web_auth.consume_reset_grant(db, body.get("reset_token"))
                )
            )
            if email is None:
                return _json_response(
                    start_response, "400 Bad Request", {"error": "invalid_token"}
                )
            user_id = asyncio.run(
                _with_db(cfg, lambda db: web_auth.user_id_for_email(db, email))
            )
            if user_id is None:
                return _json_response(
                    start_response, "400 Bad Request", {"error": "invalid_token"}
                )
            asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.update_password(db, user_id, body.get("password")),
                )
            )
            # A recovered account must not leave old sessions behind.
            asyncio.run(
                _with_db(cfg, lambda db: web_auth.revoke_user_sessions(db, user_id))
            )
            return _json_response(start_response, "200 OK", {"ok": True})

        # --- password change (authenticated) -----------------------------
        if sub == "password/change":
            raw = _cookie_value(environ, web_auth.SESSION_COOKIE)
            session = (
                asyncio.run(_with_db(cfg, lambda db: web_auth.load_session(db, raw)))
                if raw
                else None
            )
            if session is None:
                return _json_response(
                    start_response,
                    "401 Unauthorized",
                    {"error": "session_expired" if raw else "authentication_required"},
                )
            bound_err = _csrf_error(environ, session)
            if bound_err:
                return _json_response(
                    start_response, "403 Forbidden", {"error": bound_err}
                )
            user = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.web_user_payload(
                        db, session.user_id, admin_ids=cfg.admin_ids
                    ),
                )
            )
            if user is None:
                return _json_response(
                    start_response, "401 Unauthorized", {"error": "authentication_required"}
                )
            ok = asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.verify_user_password(
                        db, session.user_id, body.get("current_password")
                    ),
                )
            )
            if not ok:
                return _json_response(
                    start_response, "400 Bad Request", {"error": "invalid_credentials"}
                )
            try:
                asyncio.run(
                    _with_db(
                        cfg,
                        lambda db: web_auth.update_password(
                            db, session.user_id, body.get("new_password")
                        ),
                    )
                )
            except web_auth.AuthError as exc:
                return _auth_error(exc)
            asyncio.run(
                _with_db(
                    cfg,
                    lambda db: web_auth.revoke_user_sessions(
                        db, session.user_id, keep_token=raw
                    ),
                )
            )
            return _json_response(start_response, "200 OK", {"ok": True})

        return _json_response(
            start_response, "404 Not Found", {"error": "not found"}, method=method
        )

    def app(environ: dict[str, Any], start_response: Callable) -> Any:
        path = _decode_path_info(str(environ.get("PATH_INFO", "/") or "/"))
        method = (environ.get("REQUEST_METHOD") or "GET").upper()

        ctx = RequestContext(environ, start_response, services, method, path)
        routed = ROUTER.dispatch_public(ctx)
        if routed is not None:
            return routed

        if path.startswith("/api/"):
            if not _known_api_path(path):
                return _json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
            cfg = _get_settings()

            auth_result = _auth_routes(environ, start_response, cfg, method, path)
            if auth_result is not None:
                return auth_result

            # Every private API request is owned by an authenticated web
            # session. User identity is never accepted from request data or a
            # transport-specific header.
            raw_session = _cookie_value(environ, web_auth.SESSION_COOKIE)
            if not raw_session:
                return _json_response(
                    start_response,
                    "401 Unauthorized",
                    {"error": "authentication_required"},
                    method=method,
                )
            session = asyncio.run(
                _with_db(cfg, lambda db: web_auth.load_session(db, raw_session))
            )
            if session is None:
                return _json_response(
                    start_response,
                    "401 Unauthorized",
                    {"error": "session_expired"},
                    method=method,
                    extra_headers=[
                        _set_cookie(
                            environ,
                            web_auth.SESSION_COOKIE,
                            "",
                            http_only=True,
                            max_age=0,
                        )
                    ],
                )
            user_id = session.user_id
            if method in _MUTATING_METHODS:
                csrf_err = _csrf_error(environ, session)
                if csrf_err:
                    return _json_response(
                        start_response,
                        "403 Forbidden",
                        {"error": csrf_err},
                        method=method,
                    )

            ctx.session = session
            routed = ROUTER.dispatch_session(ctx)
            if routed is not None:
                return routed

            # ------------------------------------------------ Account APIs
            if path == "/api/v1/me" and method == "GET":
                async def _me(db: Database) -> dict[str, Any]:
                    await db.ensure_user(int(user_id))
                    ident = await db.user_identity(user_id) or {}
                    # ``user_identity`` carries no credit balance, so reading one
                    # from it always produced 0. Ask the ledger instead: this is
                    # the same authoritative number a redemption increases.
                    bal = int(await db.available_seconds(int(user_id)))
                    pts = await db.study_packs.reward_points_balance(user_id)
                    return {
                        "user_id": user_id,
                        "credit_seconds": bal,
                        "reward_points": int(pts),
                        "free_uses": ident.get("free_uses", {"quiz": True}),
                        "banned": bool(ident.get("banned", False)),
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _me))
                )

            if path == "/api/v1/me/plan" and method == "GET":
                """The user's current plan, read from the rows that own it.

                Nothing here is derived from the client: the plan is the one on
                the latest *approved* payment, and the active window is the
                earliest expiry among live credit lots. An admin-granted
                unlimited flag is reported as ``unlimited``.
                """

                async def _plan(db: Database) -> dict[str, Any]:
                    unlimited = bool(await db.is_unlimited(int(user_id)))
                    credit = int(await db.available_seconds(int(user_id)))
                    expiry_rows = list(await db.db.execute_fetchall(
                        """
                        SELECT MIN(l.expires_at) AS expires_at
                        FROM ledger l
                        WHERE l.user_id = ? AND l.kind = 'credit'
                          AND l.expires_at IS NOT NULL
                          AND julianday(l.expires_at) > julianday('now')
                          AND l.seconds > COALESCE(
                              (SELECT SUM(d.seconds) FROM debit_allocations d
                               WHERE d.credit_id = l.id),
                              0
                          )
                        """,
                        (int(user_id),),
                    ))
                    expires_at = expiry_rows[0]["expires_at"] if expiry_rows else None
                    plan_rows = list(await db.db.execute_fetchall(
                        """
                        SELECT p.plan_code,
                               p.purchased_seconds, p.purchased_price, p.purchased_validity_days,
                               p.created_at, p.reviewed_at,
                               pl.hours AS plan_hours, pl.price AS plan_price,
                               pl.original_price AS plan_original_price,
                               pl.validity_days AS plan_validity_days
                        FROM payments p
                        LEFT JOIN plans pl ON pl.code = p.plan_code
                        WHERE p.user_id = ? AND p.status = 'approved'
                        ORDER BY p.payment_id DESC LIMIT 1
                        """,
                        (int(user_id),),
                    ))
                    plan: dict[str, Any] | None = None
                    if plan_rows:
                        row = dict(plan_rows[0])
                        purchased_seconds = row.get("purchased_seconds")
                        if purchased_seconds is None and row.get("plan_hours") is not None:
                            purchased_seconds = int(round(float(row["plan_hours"]) * 3600))
                        hours = (
                            int(round(int(purchased_seconds) / 3600))
                            if purchased_seconds is not None
                            else row.get("plan_hours")
                        )
                        purchased_price = row.get("purchased_price")
                        if purchased_price is None:
                            purchased_price = row.get("plan_price")
                        purchased_validity_days = row.get("purchased_validity_days")
                        if purchased_validity_days is None:
                            purchased_validity_days = row.get("plan_validity_days")
                        plan = {
                            "code": row.get("plan_code"),
                            "hours": hours,
                            "price": (
                                int(purchased_price)
                                if purchased_price is not None
                                else None
                            ),
                            "original_price": (
                                int(row["plan_original_price"])
                                if row.get("plan_original_price") is not None
                                else None
                            ),
                            "validity_days": purchased_validity_days,
                            "purchased_at": row.get("reviewed_at") or row.get("created_at"),
                        }
                    return {
                        "unlimited": unlimited,
                        "credit_seconds": credit,
                        "expires_at": expires_at,
                        "plan": plan,
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _plan))
                )

            if path == "/api/v1/me/credits" and method == "GET":
                async def _credits(db: Database) -> dict[str, Any]:
                    ident = await db.user_identity(user_id) or {}
                    return {
                        "credit_seconds": int(await db.available_seconds(int(user_id))),
                        "free_uses": ident.get("free_uses", {"quiz": True}),
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _credits))
                )

            if path == "/api/v1/me/credits/events" and method == "GET":
                # Every credit movement for the signed-in user, straight from
                # the append-only ledger (never from a client-supplied id).
                params = _query_params(environ)
                limit, offset = _paging(params, default=50, maximum=200)

                async def _events(db: Database) -> dict[str, Any]:
                    return {
                        "events": await db.financial_events(
                            int(user_id), limit=limit, offset=offset
                        ),
                        "limit": limit,
                        "offset": offset,
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _events))
                )

            if path == "/api/v1/me/referrals" and method == "GET":
                async def _refs(db: Database) -> dict[str, Any]:
                    await db.ensure_user(int(user_id))
                    rows = await db.db.execute_fetchall(
                        "SELECT COUNT(*) AS cnt FROM referrals WHERE referrer_id = ?",
                        (user_id,),
                    )
                    first = next(iter(rows), None)
                    return {
                        "invited_count": int(first["cnt"]) if first is not None else 0,
                        "referral_code": await db.ensure_referral_code(user_id),
                    }

                return _json_response(
                    start_response, "200 OK", asyncio.run(_with_db(cfg, _refs))
                )

            return _json_response(
                start_response, "404 Not Found", {"error": "not found"}, method=method
            )

        # Keep the legacy /app mount by default. Production may mount the
        # built frontend at the domain root, outside the API namespace.
        if root_spa or path == "/app" or path.startswith("/app/"):
            if method not in {"GET", "HEAD"} or path == "/api" or path.startswith("/api/"):
                return _json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
            rel = path.lstrip("/") if root_spa else path[len("/app"):].lstrip("/")
            parts = rel.split("/") if rel else []
            # Never serve dotfiles, path traversal or Windows-style separators.
            if any(part.startswith(".") for part in parts) or "\\" in rel or "\x00" in rel:
                return _json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
            if dist_dir.is_dir():
                candidate = (
                    (dist_dir / rel).resolve()
                    if rel
                    else (dist_dir / "index.html").resolve()
                )
                spa_fallback = False
                if not candidate.is_relative_to(dist_dir.resolve()):
                    return _json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
                if not candidate.is_file():
                    # A missing *file* request must 404 — a <script> or <img>
                    # request must never receive the HTML shell. Only
                    # extension-less view paths fall back to the SPA entry.
                    if Path(rel).suffix:
                        return _json_response(
                            start_response,
                            "404 Not Found",
                            {"error": "not found"},
                            method=method,
                        )
                    candidate = (dist_dir / "index.html").resolve()
                    spa_fallback = True
                if candidate.is_file():
                    # Only expected frontend file types may be published, even
                    # if a database, log or receipt is accidentally in dist.
                    allowed = {".html", ".js", ".mjs", ".css", ".json", ".webmanifest",
                               ".svg", ".png", ".jpg", ".jpeg", ".webp", ".ico",
                               ".woff", ".woff2", ".ttf", ".txt", ".xml", ".map",
                               # Local TinyASR assets (fetch_tinyasr_assets.py): public
                               # GPL binaries the browser fetches once into OPFS/IndexedDB.
                               ".wasm", ".tzf", ".gz"}
                    if candidate.suffix.lower() not in allowed or (candidate.suffix.lower() == ".txt" and rel != "robots.txt"):
                        return _json_response(start_response, "404 Not Found", {"error": "not found"}, method=method)
                    ctype, _ = mimetypes.guess_type(str(candidate))
                    if candidate.suffix.lower() == ".webmanifest":
                        ctype = "application/manifest+json"
                    if not ctype:
                        ctype = {
                            ".js": "text/javascript; charset=utf-8",
                            ".mjs": "text/javascript; charset=utf-8",
                            ".css": "text/css; charset=utf-8",
                            ".html": "text/html; charset=utf-8",
                            ".json": "application/json; charset=utf-8",
                            ".svg": "image/svg+xml",
                            ".png": "image/png",
                            ".jpg": "image/jpeg",
                            ".jpeg": "image/jpeg",
                            ".webp": "image/webp",
                            ".ico": "image/x-icon",
                            ".woff": "font/woff",
                            ".woff2": "font/woff2",
                            ".ttf": "font/ttf",
                            ".map": "application/json; charset=utf-8",
                            ".wasm": "application/wasm",
                            ".tzf": "application/octet-stream",
                            ".gz": "application/gzip",
                        }.get(candidate.suffix.lower())
                    # index.html must be revalidated so deploys take effect;
                    # Vite-hashed assets under /assets/ are immutable.
                    if spa_fallback or candidate.name in {"index.html", "sw.js", "service-worker.js", "manifest.webmanifest"}:
                        cache_control = "no-store"
                    elif rel.startswith("assets/") and re.search(r"-[A-Za-z0-9_-]{8,}\.", candidate.name):
                        cache_control = "public, max-age=31536000, immutable"
                    else:
                        cache_control = "public, max-age=3600"

                    range_header = str(environ.get("HTTP_RANGE") or "").strip()
                    stat = candidate.stat()
                    total_size = stat.st_size
                    # Check byte-range requests before gzip negotiation so
                    # resumable TinyASR model/WASM downloads get honest 206 slices
                    # without buffering 30+ MB in RAM.
                    if range_header:
                        parsed_range = _parse_byte_range(range_header, total_size)
                        if parsed_range == "invalid":
                            start_response(
                                "416 Range Not Satisfiable",
                                [
                                    ("Content-Range", f"bytes */{total_size}"),
                                    ("Accept-Ranges", "bytes"),
                                    ("Content-Length", "0"),
                                    *_SECURITY_HEADERS,
                                ],
                            )
                            return [b""]
                        if isinstance(parsed_range, tuple):
                            start_pos, end_pos = parsed_range
                            slice_len = end_pos - start_pos + 1
                            headers = [
                                ("Content-Type", ctype or "application/octet-stream"),
                                ("Content-Length", str(slice_len)),
                                ("Content-Range", f"bytes {start_pos}-{end_pos}/{total_size}"),
                                ("Accept-Ranges", "bytes"),
                                ("Cache-Control", cache_control),
                                ("Vary", "Accept-Encoding"),
                                *_SECURITY_HEADERS,
                            ]
                            start_response("206 Partial Content", headers)
                            if method == "HEAD":
                                return [b""]
                            return _stream_file_range(candidate, start_pos, slice_len)

                    # Precompressed or on-the-fly gzip for text assets: check
                    # precompressed ``.gz`` sibling BEFORE reading the raw file.
                    encoding: str | None = None
                    serve_path = candidate
                    data: bytes | None = None
                    if _accepts_gzip(str(environ.get("HTTP_ACCEPT_ENCODING") or "")):
                        gz_sibling = candidate.with_name(candidate.name + ".gz")
                        if gz_sibling.is_file() and gz_sibling.resolve().is_relative_to(dist_dir.resolve()):
                            serve_path = gz_sibling
                            total_size = gz_sibling.stat().st_size
                            encoding = "gzip"
                        elif (
                            candidate.suffix.lower() in _COMPRESSIBLE_SUFFIXES
                            and total_size >= _GZIP_MIN_BYTES
                        ):
                            raw_data = candidate.read_bytes()
                            data = _gzip_bytes(
                                raw_data,
                                (str(candidate), stat.st_mtime_ns, stat.st_size),
                            )
                            total_size = len(data)
                            encoding = "gzip"
                    headers = [
                        ("Content-Type", ctype or "application/octet-stream"),
                        ("Content-Length", str(total_size)),
                        ("Accept-Ranges", "bytes"),
                        ("Cache-Control", cache_control),
                        ("Vary", "Accept-Encoding"),
                        *_SECURITY_HEADERS,
                    ]
                    if encoding is not None:
                        headers.append(("Content-Encoding", encoding))
                    start_response("200 OK", headers)
                    if method == "HEAD":
                        return [b""]
                    if data is not None:
                        return [data]
                    if total_size > _STREAM_THRESHOLD_BYTES:
                        return _stream_file_range(serve_path, 0, total_size)
                    return [serve_path.read_bytes()]
            # A deployed Python app without a built frontend should fail clearly,
            # not with a misleading JSON 404 from the API router.
            return _json_response(
                start_response,
                "503 Service Unavailable",
                {
                    "error": "web_not_built",
                    "detail": "web/dist is missing; build Gamas Web and upload web/dist.",
                },
                method=method,
            )

        return _json_response(
            start_response, "404 Not Found", {"error": "not found"}, method=method
        )

    return with_security_headers(app)
