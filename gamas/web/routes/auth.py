"""The independent web session endpoints (/api/v1/auth/*).

Public routes with their own per-IP budgets and CSRF gates. Registration,
login, logout, email verification and password recovery all flow through
``_issue_session`` / ``_session_cookies`` so the cookie protocol never
forks.
"""

from __future__ import annotations

import hmac
from typing import Any, Callable

from gamas import web_auth, web_rbac
from gamas.http.wsgi import json_response

from ..context import RequestContext, cookie_value, set_cookie
from ..csrf import csrf_error
from ..deps import AppDependencies
from ..errors import error_response
from ..middleware import session_cookies
from ..router import Router

#: OTP-delivery routes get the narrower per-IP budget; everything else gets the
#: credential budget. Both are checked before any hashing or delivery work.
_OTP_ROUTES = {
    "verify/email",
    "verify/email/resend",
    "password/recovery",
    "password/recovery/verify",
    "password/reset",
}


def _auth_error(start_response: Callable, exc: web_auth.AuthError) -> list[bytes]:
    """Translate an ``AuthError`` via the central exception → HTTP table."""
    return error_response("auth", exc, start_response)


def _issue_session(
    environ: dict[str, Any],
    deps: AppDependencies,
    start_response: Callable,
    user: dict[str, Any],
    *,
    status: str = "200 OK",
    extra: dict[str, Any] | None = None,
) -> list[bytes]:
    # Session fixation: whatever session the request presented is revoked
    # before the fresh one is issued, so a planted cookie can never survive
    # the moment of authentication.
    presented = cookie_value(environ, web_auth.SESSION_COOKIE)
    if presented:
        deps.run_db(lambda db: web_auth.revoke_session(db, presented))
    cookie_token, csrf_token, _session = deps.run_db(
        lambda db: web_auth.create_session(db, user["user_id"])
    )
    # The session's role is resolved from the database plus ADMIN_IDS so the
    # client only mirrors what the server will enforce.
    role = deps.run_db(
        lambda db: web_rbac.effective_role(
            db, int(user["user_id"]), admin_ids=deps.settings.admin_ids
        )
    )
    user["role"] = role
    user["admin"] = web_rbac.has_role(role, web_rbac.ROLE_ADMIN)
    payload: dict[str, Any] = {"user": user, "csrf_token": csrf_token}
    if extra:
        payload.update(extra)
    return json_response(
        start_response,
        status,
        payload,
        extra_headers=session_cookies(environ, cookie_token, csrf_token),
    )


def _restore_session(
    ctx: RequestContext, deps: AppDependencies, start_response: Callable
) -> list[bytes]:
    headers: list[tuple[str, str]] = []
    raw = cookie_value(ctx.environ, web_auth.SESSION_COOKIE)
    session = deps.run_db(lambda db: web_auth.load_session(db, raw)) if raw else None
    user = None
    if session is not None:
        active_uid = session.user_id
        user = deps.run_db(
            lambda db: web_auth.web_user_payload(
                db, active_uid, admin_ids=deps.settings.admin_ids
            )
        )
        if user is None:
            session = None
    csrf_token = cookie_value(ctx.environ, web_auth.CSRF_COOKIE)
    if session is not None:
        # Keep the readable CSRF cookie synchronized with the session's
        # persisted digest so a dropped/stale cookie never wedges mutations.
        if not csrf_token or not hmac.compare_digest(
            web_auth.token_digest(csrf_token), session.csrf_hash
        ):
            csrf_token = deps.run_db(
                lambda db: web_auth.rotate_session_csrf(db, raw)
            )
            headers.append(
                set_cookie(
                    ctx.environ,
                    web_auth.CSRF_COOKIE,
                    csrf_token,
                    http_only=False,
                    max_age=web_auth.SESSION_TTL_DAYS * 86_400,
                )
            )
    elif not csrf_token:
        csrf_token = web_auth.new_token()
        headers.append(
            set_cookie(
                ctx.environ,
                web_auth.CSRF_COOKIE,
                csrf_token,
                http_only=False,
                max_age=web_auth.SESSION_TTL_DAYS * 86_400,
            )
        )
    if raw and session is None:
        # A dead or expired cookie is cleared so the browser stops sending it.
        headers.append(
            set_cookie(
                ctx.environ, web_auth.SESSION_COOKIE, "", http_only=True, max_age=0
            )
        )
    return json_response(
        start_response,
        "200 OK",
        {
            "authenticated": session is not None,
            "user": user,
            "csrf_token": csrf_token,
            "session_expired": bool(raw) and session is None,
        },
        method=ctx.method,
        extra_headers=headers,
    )


def _send_otp(
    ctx: RequestContext,
    deps: AppDependencies,
    purpose: str,
    identifier: str,
) -> bool:
    """Best-effort OTP delivery; never blocks registration/recovery."""
    prepared = deps.run_db(
        lambda db: web_auth.prepare_otp(db, purpose=purpose, identifier=identifier)
    )
    if prepared is None:
        return False
    otp_id, raw_code = prepared
    sent = web_auth.deliver_otp_sync(
        deps.otp_delivery,
        otp_id=otp_id,
        purpose=purpose,
        identifier=identifier,
        code=raw_code,
    )
    if not sent:
        deps.run_db(lambda db: web_auth.cancel_undelivered_otp(db, otp_id))
    return sent


def _register(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    body = ctx.body
    try:
        email_norm = web_auth.normalize_email(body.get("email"))
        password_norm = web_auth.validate_password(body.get("password"))
        name = web_auth.validate_display_name(body.get("display_name"))
        password_hash = web_auth.hash_password(password_norm)
        user = deps.run_db(
            lambda db: web_auth.create_web_account(
                db,
                email=email_norm,
                password=password_norm,
                display_name=name,
                referral_code=body.get("referral_code"),
                password_hash=password_hash,
            )
        )
    except web_auth.AuthError as exc:
        return _auth_error(start_response, exc)
    # Verification is best-effort and never blocks registration: when no
    # delivery provider is configured (or delivery fails) the account simply
    # stays unverified and the response says exactly that.
    # Outbound SMTP/HTTP runs outside ``run_db`` so slow providers never stall
    # other requests behind the DatabaseBroker lock.
    verification_sent = False
    if deps.otp_delivery is not None and user is not None:
        verification_sent = _send_otp(
            ctx, deps, web_auth.PURPOSE_EMAIL_VERIFICATION, str(user["email"])
        )
    return _issue_session(
        ctx.environ,
        deps,
        start_response,
        user,
        status="201 Created",
        extra={"verification_sent": verification_sent},
    )


def _login(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    body = ctx.body
    email, password = body.get("email"), body.get("password")
    # Hash outside ``run_db``: inside it, scrypt stalls the database for every
    # other request in the process.
    stored = deps.run_db(lambda db: web_auth.password_hash_to_check(db, email))
    precheck = web_auth.precheck_password(password, stored) if stored else None
    try:
        user = deps.run_db(
            lambda db: web_auth.authenticate_password(
                db, email=email, password=password, precheck=precheck
            )
        )
    except web_auth.AuthError as exc:
        return _auth_error(start_response, exc)
    return _issue_session(ctx.environ, deps, start_response, user)


def _logout(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    raw = cookie_value(ctx.environ, web_auth.SESSION_COOKIE)
    if raw:
        deps.run_db(lambda db: web_auth.revoke_session(db, raw))
    # Rotate to a fresh anonymous CSRF cookie rather than deleting it, so a
    # user who logs out can immediately log back in or register.
    anon_csrf = web_auth.new_token()
    return json_response(
        start_response,
        "200 OK",
        {"ok": True},
        extra_headers=[
            set_cookie(
                ctx.environ, web_auth.SESSION_COOKIE, "", http_only=True, max_age=0
            ),
            set_cookie(
                ctx.environ,
                web_auth.CSRF_COOKIE,
                anon_csrf,
                http_only=False,
                max_age=web_auth.SESSION_TTL_DAYS * 86_400,
            ),
        ],
    )


def _email_verify(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    body = ctx.body
    email = str(body.get("email") or "").strip().lower()
    if not deps.run_db(
        lambda db: web_auth.verify_otp(
            db,
            purpose=web_auth.PURPOSE_EMAIL_VERIFICATION,
            identifier=email,
            code=body.get("code"),
        )
    ):
        return json_response(
            start_response, "400 Bad Request", {"error": "invalid_code"}
        )
    user_id = deps.run_db(lambda db: web_auth.user_id_for_email(db, email))
    if user_id is not None:
        deps.run_db(lambda db: web_auth.mark_email_verified(db, user_id))
    return json_response(start_response, "200 OK", {"ok": True})


def _email_verify_resend(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    if deps.otp_delivery is None:
        return json_response(
            start_response,
            "503 Service Unavailable",
            {"error": "delivery_unavailable"},
        )
    body = ctx.body
    try:
        email = web_auth.normalize_email(body.get("email"))
    except web_auth.AuthError as exc:
        return _auth_error(start_response, exc)
    user_id = deps.run_db(lambda db: web_auth.user_id_for_email(db, email))
    if user_id is not None:
        _send_otp(ctx, deps, web_auth.PURPOSE_EMAIL_VERIFICATION, email)
    return json_response(start_response, "202 Accepted", {"status": "accepted"})


def _password_recovery(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    if deps.otp_delivery is None:
        # Honest refusal: nothing was or will be sent. This answer is
        # independent of whether the email has an account.
        return json_response(
            start_response,
            "503 Service Unavailable",
            {"error": "delivery_unavailable"},
        )
    body = ctx.body
    try:
        email = web_auth.normalize_email(body.get("email"))
    except web_auth.AuthError as exc:
        return _auth_error(start_response, exc)
    user_id = deps.run_db(lambda db: web_auth.user_id_for_email(db, email))
    if user_id is not None:
        _send_otp(ctx, deps, web_auth.PURPOSE_PASSWORD_RESET, email)
    # Enumeration-resistant: identical answer for unknown emails.
    return json_response(start_response, "202 Accepted", {"status": "accepted"})


def _password_recovery_verify(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    body = ctx.body
    email = str(body.get("email") or "").strip().lower()
    ok = deps.run_db(
        lambda db: web_auth.verify_otp(
            db,
            purpose=web_auth.PURPOSE_PASSWORD_RESET,
            identifier=email,
            code=body.get("code"),
        )
    )
    if not ok:
        return json_response(
            start_response, "400 Bad Request", {"error": "invalid_code"}
        )
    grant = deps.run_db(lambda db: web_auth.issue_reset_grant(db, email=email))
    return json_response(start_response, "200 OK", {"reset_token": grant})


def _password_reset(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    body = ctx.body
    # Validate the new password BEFORE consuming the one-use reset token so a
    # typo/weak password does not force a brand-new recovery email.
    try:
        password_norm = web_auth.validate_password(body.get("password"))
    except web_auth.AuthError as exc:
        return _auth_error(start_response, exc)
    email = deps.run_db(
        lambda db: web_auth.consume_reset_grant(db, body.get("reset_token"))
    )
    if email is None:
        return json_response(
            start_response, "400 Bad Request", {"error": "invalid_token"}
        )
    user_id = deps.run_db(lambda db: web_auth.user_id_for_email(db, email))
    if user_id is None:
        return json_response(
            start_response, "400 Bad Request", {"error": "invalid_token"}
        )
    password_hash = web_auth.hash_password(password_norm)
    deps.run_db(
        lambda db: web_auth.update_password(
            db, user_id, password_norm, password_hash=password_hash
        )
    )
    # A recovered account must not leave old sessions behind.
    deps.run_db(lambda db: web_auth.revoke_user_sessions(db, user_id))
    return json_response(start_response, "200 OK", {"ok": True})


def _password_change(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    raw = cookie_value(ctx.environ, web_auth.SESSION_COOKIE)
    session = deps.run_db(lambda db: web_auth.load_session(db, raw)) if raw else None
    if session is None:
        return json_response(
            start_response,
            "401 Unauthorized",
            {"error": "session_expired" if raw else "authentication_required"},
        )
    bound_err = csrf_error(ctx.environ, session)
    if bound_err:
        return json_response(
            start_response, "403 Forbidden", {"error": bound_err}
        )
    user = deps.run_db(
        lambda db: web_auth.web_user_payload(
            db, session.user_id, admin_ids=deps.settings.admin_ids
        )
    )
    if user is None:
        return json_response(
            start_response, "401 Unauthorized", {"error": "authentication_required"}
        )
    stored_hash = deps.run_db(
        lambda db: web_auth.user_password_hash(db, session.user_id)
    )
    current_pw = ctx.body.get("current_password")
    ok = (
        stored_hash is not None
        and web_auth.verify_password(
            str(current_pw if current_pw is not None else ""), stored_hash
        )
    )
    if not ok:
        return json_response(
            start_response, "400 Bad Request", {"error": "invalid_credentials"}
        )
    try:
        new_pw = web_auth.validate_password(ctx.body.get("new_password"))
        new_hash = web_auth.hash_password(new_pw)
        deps.run_db(
            lambda db: web_auth.update_password(
                db, session.user_id, new_pw, password_hash=new_hash
            )
        )
    except web_auth.AuthError as exc:
        return _auth_error(start_response, exc)
    deps.run_db(
        lambda db: web_auth.revoke_user_sessions(
            db, session.user_id, keep_token=raw
        )
    )
    return json_response(start_response, "200 OK", {"ok": True})


def _auth_routes(
    ctx: RequestContext, deps: AppDependencies, start_response: Callable
) -> list[bytes] | None:
    if not ctx.path.startswith("/api/v1/auth/"):
        return None
    sub = ctx.path[len("/api/v1/auth/"):]

    # --- session restoration (public) ------------------------------------
    if sub == "session" and ctx.method in {"GET", "HEAD"}:
        return _restore_session(ctx, deps, start_response)

    if ctx.method != "POST":
        return json_response(
            start_response, "404 Not Found", {"error": "not found"}, method=ctx.method
        )

    # Per-IP budgets for credential probing and OTP email flows. Checked
    # before any hashing or delivery work so a noisy client cannot make the
    # process expensive; the durable per-account limits still apply below.
    limiter = deps.otp_limiter if sub in _OTP_ROUTES else deps.credential_limiter
    if not limiter.allow(deps.client_ip(ctx.environ)):
        return json_response(
            start_response,
            "429 Too Many Requests",
            {"error": "rate_limited"},
        )

    # Every state-changing auth call needs the double-submit CSRF pair, so a
    # third-party page can never post a login or recovery form on behalf of a
    # visiting browser.
    csrf_err = csrf_error(ctx.environ, None)
    if csrf_err:
        return json_response(start_response, "403 Forbidden", {"error": csrf_err})

    if sub == "register":
        return _register(ctx, deps, start_response)
    if sub == "login":
        return _login(ctx, deps, start_response)
    if sub == "logout":
        return _logout(ctx, deps, start_response)
    if sub == "verify/email":
        return _email_verify(ctx, deps, start_response)
    if sub == "verify/email/resend":
        return _email_verify_resend(ctx, deps, start_response)
    if sub == "password/recovery":
        return _password_recovery(ctx, deps, start_response)
    if sub == "password/recovery/verify":
        return _password_recovery_verify(ctx, deps, start_response)
    if sub == "password/reset":
        return _password_reset(ctx, deps, start_response)
    if sub == "password/change":
        return _password_change(ctx, deps, start_response)

    return json_response(
        start_response, "404 Not Found", {"error": "not found"}, method=ctx.method
    )


def register(router: Router, deps: AppDependencies) -> None:
    router.add_prefix("POST", "/api/v1/auth/", _auth_routes, name="auth.dispatch")
    router.add_prefix(("GET", "HEAD"), "/api/v1/auth/", _auth_routes, name="auth.dispatch.read")
