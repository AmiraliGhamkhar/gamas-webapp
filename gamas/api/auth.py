"""Independent web-session endpoints under ``/api/v1/auth/``.

``GET|HEAD session`` is public. Everything else is an ``AUTH_FORM`` route: the
router answers ``404`` for any non-POST method before authentication, then
applies the per-IP budget (``otp`` or ``credential``) and the anonymous
double-submit CSRF pair before a handler runs (:func:`gates.form_gate`).
"""

from __future__ import annotations

import hmac
from typing import Any

from .. import web_auth, web_rbac
from .context import RequestContext
from .gates import CREDENTIAL_LIMITER, OTP_LIMITER, load_session
from .http import clear_session_cookie, cookie_value, csrf_cookie, csrf_error, session_cookies
from .router import AUTH_FORM, PUBLIC, route

AUTH_PREFIX = "/api/v1/auth/"

_AUTH_STATUS = {
    400: "400 Bad Request",
    401: "401 Unauthorized",
    403: "403 Forbidden",
    409: "409 Conflict",
    429: "429 Too Many Requests",
}


def _auth_error(ctx: RequestContext, exc: web_auth.AuthError) -> list[bytes]:
    return ctx.error(_AUTH_STATUS.get(exc.status, "400 Bad Request"), exc.code)


def _ok(ctx: RequestContext) -> list[bytes]:
    return ctx.json("200 OK", {"ok": True})


def _accepted(ctx: RequestContext) -> list[bytes]:
    return ctx.json("202 Accepted", {"status": "accepted"})


# ------------------------------------------------------------- session read
def session_restore(ctx: RequestContext) -> Any:
    """Restore the session for the SPA and keep its CSRF cookie in sync."""
    cfg = ctx.cfg
    raw, session = load_session(ctx)
    user = None
    if session is not None:
        active_uid = session.user_id
        user = ctx.run(lambda db: web_auth.web_user_payload(db, active_uid, admin_ids=cfg.admin_ids))
        if user is None:
            session = None
    headers: list[tuple[str, str]] = []
    csrf_token = cookie_value(ctx.environ, web_auth.CSRF_COOKIE)
    if session is not None:
        # Keep the readable CSRF cookie synchronized with the session's
        # persisted digest so a dropped/stale cookie never wedges mutations.
        if not csrf_token or not hmac.compare_digest(web_auth.token_digest(csrf_token), session.csrf_hash):
            csrf_token = ctx.run(lambda db: web_auth.rotate_session_csrf(db, raw))
            headers.append(csrf_cookie(ctx.environ, csrf_token))
    elif not csrf_token:
        csrf_token = web_auth.new_token()
        headers.append(csrf_cookie(ctx.environ, csrf_token))
    if raw and session is None:
        # A dead or expired cookie is cleared so the browser stops sending
        # it; the client is told the session expired.
        headers.append(clear_session_cookie(ctx.environ))
    return ctx.json(
        "200 OK",
        {
            "authenticated": session is not None,
            "user": user,
            "csrf_token": csrf_token,
            "session_expired": bool(raw) and session is None,
        },
        extra_headers=headers,
    )


# ---------------------------------------------------------------- helpers
def _issue_session(
    ctx: RequestContext,
    user: dict[str, Any],
    *,
    status: str = "200 OK",
    extra: dict[str, Any] | None = None,
) -> list[bytes]:
    cfg = ctx.cfg
    # Session fixation: whatever session the request presented is revoked
    # before the fresh one is issued, so a planted cookie can never survive
    # the moment of authentication.
    presented = cookie_value(ctx.environ, web_auth.SESSION_COOKIE)
    if presented:
        ctx.run(lambda db: web_auth.revoke_session(db, presented))
    cookie_token, csrf_token, _session = ctx.run(lambda db: web_auth.create_session(db, user["user_id"]))
    # The session's role is resolved from the database plus ADMIN_IDS so the
    # client only mirrors what the server will enforce.
    role = ctx.run(
        lambda db: web_rbac.effective_role(db, int(user["user_id"]), admin_ids=cfg.admin_ids)
    )
    user["role"] = role
    user["admin"] = web_rbac.has_role(role, web_rbac.ROLE_ADMIN)
    payload: dict[str, Any] = {"user": user, "csrf_token": csrf_token}
    if extra:
        payload.update(extra)
    return ctx.json(status, payload, extra_headers=session_cookies(ctx.environ, cookie_token, csrf_token))


def _send_otp(ctx: RequestContext, purpose: str, email: str) -> bool:
    """Prepare and deliver one code; an undelivered code is cancelled.

    Outbound SMTP/HTTP runs outside the database runner so slow providers
    never stall other requests behind the DatabaseBroker lock.
    """
    sender = ctx.otp_sender
    assert sender is not None
    prepared = ctx.run(lambda db: web_auth.prepare_otp(db, purpose=purpose, identifier=email))
    if prepared is None:
        return False
    otp_id, raw_code = prepared
    sent = web_auth.deliver_otp_sync(
        sender, otp_id=otp_id, purpose=purpose, identifier=email, code=raw_code
    )
    if not sent:
        ctx.run(lambda db: web_auth.cancel_undelivered_otp(db, otp_id))
    return bool(sent)


def _user_id_for(ctx: RequestContext, email: str) -> int | None:
    result: int | None = ctx.run(lambda db: web_auth.user_id_for_email(db, email))
    return result


def _otp_request(ctx: RequestContext, purpose: str) -> Any:
    """Send a code to an account's email; enumeration-resistant ``202`` either way."""
    if ctx.otp_sender is None:
        # Honest refusal: nothing was or will be sent. This answer is
        # independent of whether the email has an account.
        return ctx.error("503 Service Unavailable", "delivery_unavailable")
    try:
        email = web_auth.normalize_email(ctx.body.get("email"))
    except web_auth.AuthError as exc:
        return _auth_error(ctx, exc)
    if _user_id_for(ctx, email) is not None:
        _send_otp(ctx, purpose, email)
    return _accepted(ctx)


def _verify_code(ctx: RequestContext, purpose: str) -> tuple[str, bool]:
    body = ctx.body
    email = str(body.get("email") or "").strip().lower()
    ok = ctx.run(
        lambda db: web_auth.verify_otp(db, purpose=purpose, identifier=email, code=body.get("code"))
    )
    return email, bool(ok)


# ------------------------------------------------------- account creation
def register(ctx: RequestContext) -> Any:
    body = ctx.body
    try:
        user = ctx.run(
            lambda db: web_auth.create_web_account(
                db,
                email=body.get("email"),
                password=body.get("password"),
                display_name=body.get("display_name"),
                referral_code=body.get("referral_code"),
            )
        )
    except web_auth.AuthError as exc:
        return _auth_error(ctx, exc)
    # Verification is best-effort and never blocks registration: when no
    # delivery provider is configured (or delivery fails) the account simply
    # stays unverified and the response says exactly that — the client never
    # pretends a message was sent.
    verification_sent = False
    if ctx.otp_sender is not None and user is not None:
        verification_sent = _send_otp(ctx, web_auth.PURPOSE_EMAIL_VERIFICATION, str(user["email"]))
    return _issue_session(ctx, user, status="201 Created", extra={"verification_sent": verification_sent})


def login(ctx: RequestContext) -> Any:
    body = ctx.body
    try:
        user = ctx.run(
            lambda db: web_auth.authenticate_password(db, email=body.get("email"), password=body.get("password"))
        )
    except web_auth.AuthError as exc:
        return _auth_error(ctx, exc)
    return _issue_session(ctx, user)


def logout(ctx: RequestContext) -> Any:
    raw = cookie_value(ctx.environ, web_auth.SESSION_COOKIE)
    if raw:
        ctx.run(lambda db: web_auth.revoke_session(db, raw))
    # Rotate to a fresh anonymous CSRF cookie rather than deleting it, so a
    # user who logs out can immediately log back in or register without
    # hitting a client-side csrf_required error.
    return ctx.json(
        "200 OK",
        {"ok": True},
        extra_headers=[
            clear_session_cookie(ctx.environ),
            csrf_cookie(ctx.environ, web_auth.new_token()),
        ],
    )


# ------------------------------------------------------- email verification
def verify_email(ctx: RequestContext) -> Any:
    email, ok = _verify_code(ctx, web_auth.PURPOSE_EMAIL_VERIFICATION)
    if not ok:
        return ctx.error("400 Bad Request", "invalid_code")
    user_id = _user_id_for(ctx, email)
    if user_id is not None:
        verified_uid: int = user_id
        ctx.run(lambda db: web_auth.mark_email_verified(db, verified_uid))
    return _ok(ctx)


def resend_verification(ctx: RequestContext) -> Any:
    return _otp_request(ctx, web_auth.PURPOSE_EMAIL_VERIFICATION)


# --------------------------------------------------------- password reset
def password_recovery(ctx: RequestContext) -> Any:
    return _otp_request(ctx, web_auth.PURPOSE_PASSWORD_RESET)


def password_recovery_verify(ctx: RequestContext) -> Any:
    email, ok = _verify_code(ctx, web_auth.PURPOSE_PASSWORD_RESET)
    if not ok:
        return ctx.error("400 Bad Request", "invalid_code")
    grant = ctx.run(lambda db: web_auth.issue_reset_grant(db, email=email))
    return ctx.json("200 OK", {"reset_token": grant})


def password_reset(ctx: RequestContext) -> Any:
    body = ctx.body
    # Validate the new password BEFORE consuming the one-use reset token so a
    # typo/weak password does not force a brand-new recovery email.
    try:
        web_auth.validate_password(body.get("password"))
    except web_auth.AuthError as exc:
        return _auth_error(ctx, exc)
    email = ctx.run(lambda db: web_auth.consume_reset_grant(db, body.get("reset_token")))
    if email is None:
        return ctx.error("400 Bad Request", "invalid_token")
    user_id = _user_id_for(ctx, email)
    if user_id is None:
        return ctx.error("400 Bad Request", "invalid_token")
    uid: int = user_id
    ctx.run(lambda db: web_auth.update_password(db, uid, body.get("password")))
    # A recovered account must not leave old sessions behind.
    ctx.run(lambda db: web_auth.revoke_user_sessions(db, uid))
    return _ok(ctx)


def password_change(ctx: RequestContext) -> Any:
    """Authenticated change: needs the session plus its bound CSRF pair."""
    cfg = ctx.cfg
    body = ctx.body
    raw, session = load_session(ctx)
    if session is None:
        return ctx.error("401 Unauthorized", "session_expired" if raw else "authentication_required")
    bound_err = csrf_error(ctx.environ, session)
    if bound_err:
        return ctx.error("403 Forbidden", bound_err)
    uid = session.user_id
    user = ctx.run(lambda db: web_auth.web_user_payload(db, uid, admin_ids=cfg.admin_ids))
    if user is None:
        return ctx.error("401 Unauthorized", "authentication_required")
    if not ctx.run(lambda db: web_auth.verify_user_password(db, uid, body.get("current_password"))):
        return ctx.error("400 Bad Request", "invalid_credentials")
    try:
        ctx.run(lambda db: web_auth.update_password(db, uid, body.get("new_password")))
    except web_auth.AuthError as exc:
        return _auth_error(ctx, exc)
    ctx.run(lambda db: web_auth.revoke_user_sessions(db, uid, keep_token=raw))
    return _ok(ctx)


def _form(sub: str, handler: Any, limiter: str = CREDENTIAL_LIMITER) -> Any:
    return route("POST", AUTH_PREFIX + sub, handler, auth=AUTH_FORM, limiter=limiter)


ROUTES = (
    route("GET HEAD", AUTH_PREFIX + "session", session_restore, auth=PUBLIC),
    _form("register", register),
    _form("login", login),
    _form("logout", logout),
    _form("verify/email", verify_email, OTP_LIMITER),
    _form("verify/email/resend", resend_verification, OTP_LIMITER),
    _form("password/recovery", password_recovery, OTP_LIMITER),
    _form("password/recovery/verify", password_recovery_verify, OTP_LIMITER),
    _form("password/reset", password_reset, OTP_LIMITER),
    _form("password/change", password_change),
)
