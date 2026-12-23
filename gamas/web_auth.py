"""Independent web authentication for the web API: sessions, credentials, OTP.

This module owns the web identity layer consumed by ``webapp_api``. The rules
it enforces are the ones the migration audit called out:

* Passwords are stored as salted scrypt digests (:mod:`hashlib`, the maintained
  standard-library implementation) and compared in constant time.
* Session cookies carry opaque random secrets; only their sha256 digest is
  persisted, so a leaked database never yields a usable cookie. Sessions are
  revocable and expire absolutely.
* State-changing requests are guarded by a per-session CSRF token delivered in
  a readable companion cookie (double submit, bound to the session row).
* Verification / recovery codes are one-use, expiring and attempt-capped; they
  are stored as scrypt digests, never logged and only ever delivered through a
  configured :class:`OtpSender`. When no sender is configured the dependent
  flows are refused honestly instead of pretending a message was sent. Single
  use is enforced with atomic conditional updates, so concurrent verifications
  of the same code can never both succeed.
* Login, verification and recovery are enumeration-resistant at the response
  level and rate limited persistently (per-account lockout, OTP cooldown, a
  per-account issue budget per hour). Per-IP request budgets for the auth
  endpoints live in :mod:`gamas.webapp_api`.

Historical Telegram account identity records are untouched: the web layer only
adds rows and maps web accounts onto the existing ownership key with synthetic
negative ids (real Telegram ids are positive).
"""

from __future__ import annotations
from .errors import GamasError

import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import string
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from . import web_rbac
from .db import Database
from .otp_delivery import (
    DevOutboxSender as DevOutboxSender,
    OtpSender,
    otp_sender_from_env as otp_sender_from_env,
)

logger = logging.getLogger(__name__)

SESSION_COOKIE = "gamas_session"
CSRF_COOKIE = "gamas_csrf"
CSRF_HEADER = "X-CSRF-Token"

SESSION_TTL_DAYS = 30
#: Re-stamp ``last_seen_at`` at most once per this interval.
SESSION_TOUCH_SECONDS = 300
OTP_TTL_SECONDS = 600
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60
#: Hard ceiling on codes issued per (purpose, account) within the window,
#: independent of the resend cooldown — floods burn delivery budget without
#: ever producing more than this many usable codes.
OTP_MAX_ISSUES_PER_HOUR = 10
OTP_ISSUE_WINDOW_SECONDS = 3600
RESET_GRANT_TTL_SECONDS = 600
MAX_FAILED_LOGINS = 5
LOGIN_LOCK_SECONDS = 900
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 200
MAX_EMAIL_LENGTH = 254
MAX_DISPLAY_NAME_LENGTH = 80

PURPOSE_EMAIL_VERIFICATION = "email_verification"
PURPOSE_PASSWORD_RESET = "password_reset"
PURPOSE_RESET_GRANT = "password_reset_grant"

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


class AuthError(GamasError, ValueError):
    """A typed authentication failure safe to translate to an API error.

    ``code`` is a stable machine string for the client; ``status`` is the HTTP
    status the route should answer with. The message never carries secrets.
    """

    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


# Delivery providers (``OtpSender``, ``DevOutboxSender``, ``otp_sender_from_env``)
# live in :mod:`gamas.otp_delivery`; they are re-exported here so the web
# identity layer keeps a single import surface for its collaborators.


# ---------------------------------------------------------------- credentials
def hash_password(password: str) -> str:
    """Salted scrypt digest; the format carries its own cost parameters."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return "scrypt${}${}${}${}${}".format(
        _SCRYPT_N,
        _SCRYPT_R,
        _SCRYPT_P,
        _b64(salt),
        _b64(digest),
    )


def verify_password(password: str, stored: str) -> bool:
    """Constant-time check of ``password`` against a ``hash_password`` digest."""
    try:
        scheme, n_raw, r_raw, p_raw, salt_raw, digest_raw = stored.split("$")
        if scheme != "scrypt":
            return False
        n, r, p = int(n_raw), int(r_raw), int(p_raw)
        if n > 2**16 or r > 16 or p > 4 or not (1 <= len(password) <= 4096):
            return False
        salt = _unb64(salt_raw)
        expected = _unb64(digest_raw)
    except (ValueError, TypeError):
        return False
    try:
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected) or _SCRYPT_DKLEN,
        )
    except ValueError:
        return False
    return hmac.compare_digest(digest, expected)


def normalize_email(raw: Any) -> str:
    """Lowercased, validated email or :class:`AuthError`."""
    email = str(raw or "").strip().lower()
    if (
        not email
        or len(email) > MAX_EMAIL_LENGTH
        or _EMAIL_RE.fullmatch(email) is None
    ):
        raise AuthError("invalid_email")
    return email


def validate_password(raw: Any) -> str:
    password = str(raw if raw is not None else "")
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise AuthError("weak_password")
    return password


def validate_display_name(raw: Any) -> str:
    name = " ".join(str(raw or "").split())[:MAX_DISPLAY_NAME_LENGTH]
    return name


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utc_after(seconds: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def _parse_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def new_token() -> str:
    """Opaque secret for cookies and grants (32 bytes, URL-safe)."""
    return secrets.token_urlsafe(32)


def token_digest(value: str) -> str:
    """Only digests of secrets are ever persisted."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _digest_secret(value: str) -> str:
    """Slow digest for low-entropy secrets (OTP codes)."""
    return hash_password(value)


def _verify_secret(value: str, stored: str) -> bool:
    return verify_password(value, stored)


_DUMMY_CODE_HASH: str | None = None


def _dummy_code_hash() -> str:
    """A cached expensive digest for timing equalization.

    Unknown-identifier misses in :func:`verify_otp` verify against this dummy
    so probing a nonexistent account costs the same scrypt work as guessing a
    real code (computed once per process, the race just recomputes it).
    """
    global _DUMMY_CODE_HASH
    if _DUMMY_CODE_HASH is None:
        _DUMMY_CODE_HASH = _digest_secret("000000")
    return _DUMMY_CODE_HASH


# ------------------------------------------------------------------- sessions
@dataclass
class Session:
    user_id: int
    csrf_hash: str
    created_at: str
    expires_at: str


async def create_session(
    db: Database, user_id: int
) -> tuple[str, str, Session]:
    """Insert a fresh session; returns ``(cookie_token, csrf_token, session)``."""
    token = new_token()
    csrf = new_token()
    session = Session(
        user_id=int(user_id),
        csrf_hash=token_digest(csrf),
        created_at=_utc_now(),
        expires_at=_utc_after(SESSION_TTL_DAYS * 86_400),
    )
    await db._write(
        "INSERT INTO web_sessions(token_hash, csrf_hash, user_id, created_at,"
        " last_seen_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
        (
            token_digest(token),
            session.csrf_hash,
            session.user_id,
            session.created_at,
            session.created_at,
            session.expires_at,
        ),
    )
    return token, csrf, session


async def load_session(db: Database, raw_token: str) -> Session | None:
    """The live session behind a cookie secret, or ``None`` (never raises)."""
    if not raw_token:
        return None
    rows = await db.db.execute_fetchall(
        "SELECT s.user_id, s.csrf_hash, s.created_at, s.last_seen_at, s.expires_at,"
        " s.revoked_at, u.banned"
        " FROM web_sessions s JOIN users u ON u.telegram_id = s.user_id"
        " WHERE s.token_hash = ?",
        (token_digest(raw_token),),
    )
    row = next(iter(rows), None)
    if row is None:
        return None
    if row["revoked_at"] or row["banned"]:
        return None
    now = datetime.now(timezone.utc)
    expires = _parse_time(row["expires_at"])
    if expires is None or expires <= now:
        return None
    touched = _parse_time(row["last_seen_at"])
    if touched is None or (now - touched).total_seconds() > SESSION_TOUCH_SECONDS:
        await db._write(
            "UPDATE web_sessions SET last_seen_at = ? WHERE token_hash = ?",
            (_utc_now(), token_digest(raw_token)),
        )
    return Session(
        user_id=int(row["user_id"]),
        csrf_hash=str(row["csrf_hash"]),
        created_at=str(row["created_at"]),
        expires_at=str(row["expires_at"]),
    )


async def revoke_session(db: Database, raw_token: str) -> None:
    await db._write(
        "UPDATE web_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
        (_utc_now(), token_digest(raw_token)),
    )


async def rotate_session_csrf(db: Database, raw_token: str) -> str:
    """Mint a new CSRF token and bind its digest to the active session row."""
    csrf = new_token()
    await db._write(
        "UPDATE web_sessions SET csrf_hash = ? WHERE token_hash = ? AND revoked_at IS NULL",
        (token_digest(csrf), token_digest(raw_token)),
    )
    return csrf


async def revoke_user_sessions(
    db: Database, user_id: int, *, keep_token: str | None = None
) -> None:
    """Revoke every session of an account (optionally keeping one)."""
    if keep_token is None:
        await db._write(
            "UPDATE web_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (_utc_now(), int(user_id)),
        )
        return
    await db._write(
        "UPDATE web_sessions SET revoked_at = ? WHERE user_id = ?"
        " AND token_hash != ? AND revoked_at IS NULL",
        (_utc_now(), int(user_id), token_digest(keep_token)),
    )


# ----------------------------------------------------------------- web users
def _user_payload(
    user_id: int,
    email: str,
    display_name: str,
    verified: bool,
    admin: bool,
    role: str = web_rbac.ROLE_USER,
) -> dict[str, Any]:
    return {
        "user_id": int(user_id),
        "email": email,
        "display_name": display_name,
        "email_verified": bool(verified),
        "admin": bool(admin),
        "role": role,
    }


async def web_user_payload(
    db: Database, user_id: int, *, admin_ids: Any = ()
) -> dict[str, Any] | None:
    """The session identity of one web account, or ``None``.

    ``role`` is resolved through :mod:`gamas.web_rbac` — the persisted
    role combined with ``ADMIN_IDS`` — so every consumer (session restore,
    payment flows, the admin dispatcher) sees the same authorization facts.
    """
    rows = await db.db.execute_fetchall(
        "SELECT w.email, w.email_verified_at, u.first_name"
        " FROM web_accounts w JOIN users u ON u.telegram_id = w.user_id"
        " WHERE w.user_id = ?",
        (int(user_id),),
    )
    row = next(iter(rows), None)
    if row is None:
        return None
    role = await web_rbac.effective_role(db, int(user_id), admin_ids=admin_ids)
    return _user_payload(
        int(user_id),
        str(row["email"]),
        str(row["first_name"] or ""),
        row["email_verified_at"] is not None,
        web_rbac.has_role(role, web_rbac.ROLE_ADMIN),
        role,
    )


async def create_web_account(
    db: Database,
    *,
    email: Any,
    password: Any,
    display_name: Any = "",
    referral_code: Any = "",
) -> dict[str, Any]:
    """Register a web account in one transaction and return its payload.

    The account joins the existing ownership key through a synthetic negative
    ``users.telegram_id`` (real Telegram ids are positive, so no collision is
    possible) and gets its own ('web', email) identity row. Existing identity
    records are never touched.
    """
    email_norm = normalize_email(email)
    password_norm = validate_password(password)
    name = validate_display_name(display_name) or email_norm.split("@", 1)[0]
    password_hash = hash_password(password_norm)
    now = _utc_now()

    async with db._transaction():
        existing = await db.db.execute_fetchall(
            "SELECT 1 FROM web_accounts WHERE email = ?", (email_norm,)
        )
        if existing:
            raise AuthError("email_taken", 409)
        rows = await db.db.execute_fetchall(
            "SELECT MIN(telegram_id) AS smallest FROM users"
        )
        smallest = next(iter(rows), None)
        low = int(smallest["smallest"]) if smallest and smallest["smallest"] is not None else 0
        legacy_id = min(0, low) - 1
        await db.db.execute(
            "INSERT INTO users(telegram_id, joined_at, last_seen_at, first_name)"
            " VALUES (?, ?, ?, ?)",
            (legacy_id, now, now, name),
        )
        await db.db.execute(
            "INSERT INTO internal_users(legacy_user_id, created_at) VALUES (?, ?)",
            (legacy_id, now),
        )
        await db.db.execute(
            "INSERT INTO user_identities(user_id, provider, subject, created_at)"
            " SELECT id, 'web', ?, ? FROM internal_users WHERE legacy_user_id = ?",
            (email_norm, now, legacy_id),
        )
        await db.db.execute(
            "INSERT INTO web_accounts(user_id, email, password_hash,"
            " failed_attempts, created_at, updated_at) VALUES (?, ?, ?, 0, ?, ?)",
            (legacy_id, email_norm, password_hash, now, now),
        )
        user = _user_payload(legacy_id, email_norm, name, False, False)

    code = str(referral_code or "").strip().upper()
    if code:
        try:
            await db.attribute_referral(legacy_id, code)
        except Exception:
            # Account creation is authoritative; a referral accounting failure
            # must not strand an otherwise valid new account. The operation is
            # idempotent and can be retried by an operational repair if needed.
            logger.exception("web registration referral attribution failed")
    return user


@dataclass(frozen=True, slots=True)
class PasswordCheck:
    """One scrypt comparison computed ahead of :func:`authenticate_password`."""

    stored_hash: str
    matches: bool


_hash_executor: tuple[int, ThreadPoolExecutor] | None = None
_hash_executor_lock = threading.Lock()


def _hasher() -> ThreadPoolExecutor:
    """One hashing thread per process, fed first come, first served.

    Hashing on every request thread instead would leave each with its own
    ~16 MiB scrypt buffer cached by the allocator, too much for small hosts.
    """
    global _hash_executor
    pid = os.getpid()  # a forked worker does not inherit the thread
    with _hash_executor_lock:
        if _hash_executor is None or _hash_executor[0] != pid:
            executor = ThreadPoolExecutor(1, thread_name_prefix="gamas-scrypt")
            _hash_executor = (pid, executor)
        return _hash_executor[1]


async def password_hash_to_check(db: Database, email: Any) -> str | None:
    """The digest a login for ``email`` will be compared with (read only).

    An unknown email gets the dummy digest, so it costs the same. ``None``
    means the account is locked and no hash is worth computing.
    """
    try:
        email_norm = normalize_email(email)
    except AuthError:
        email_norm = ""
    rows = await db.db.execute_fetchall(
        "SELECT password_hash, locked_until FROM web_accounts WHERE email = ?",
        (email_norm,),
    )
    row = next(iter(rows), None)
    if row is None:
        return _dummy_code_hash()
    locked_until = _parse_time(row["locked_until"])
    if locked_until is not None and locked_until > datetime.now(timezone.utc):
        return None
    return str(row["password_hash"])


def precheck_password(password: Any, stored_hash: str) -> PasswordCheck:
    """Run scrypt off the database loop, blocking. Decides nothing on its own."""
    candidate = str(password if password is not None else "")
    if stored_hash == _dummy_code_hash():
        candidate = candidate or "x"
    matched = _hasher().submit(verify_password, candidate, stored_hash).result()
    return PasswordCheck(stored_hash, matched)


async def authenticate_password(
    db: Database,
    *,
    email: Any,
    password: Any,
    precheck: PasswordCheck | None = None,
) -> dict[str, Any]:
    """Verify credentials; raises :class:`AuthError` on any failure.

    ``invalid_credentials`` covers both unknown email and wrong password
    (enumeration-resistant); an unknown email still pays one password hash.

    ``precheck`` only saves recomputing a hash: it is used when it was made
    against the digest stored *now*, otherwise the password is hashed here.
    Lockout, ban and counters are always read and written by this call.
    """

    def matches(candidate: str, stored_hash: str) -> bool:
        if precheck is not None and precheck.stored_hash == stored_hash:
            return precheck.matches
        return verify_password(candidate, stored_hash)

    try:
        email_norm = normalize_email(email)
    except AuthError:
        email_norm = ""
    password_norm = str(password if password is not None else "")
    rows = await db.db.execute_fetchall(
        "SELECT w.user_id, w.password_hash, w.failed_attempts, w.locked_until,"
        " w.email_verified_at, u.first_name, u.banned"
        " FROM web_accounts w JOIN users u ON u.telegram_id = w.user_id"
        " WHERE w.email = ?",
        (email_norm,),
    )
    row = next(iter(rows), None)
    if row is None:
        # Equalize the unknown-email timing path with one scrypt verification
        # against a cached dummy digest (avoids double-hashing per probe).
        matches(password_norm or "x", _dummy_code_hash())
        raise AuthError("invalid_credentials", 401)

    now_dt = datetime.now(timezone.utc)
    locked_until = _parse_time(row["locked_until"])
    if locked_until is not None and locked_until > now_dt:
        raise AuthError("locked", 429)

    if not matches(password_norm, str(row["password_hash"])):
        async with db._transaction():
            cur_rows = await db.db.execute_fetchall(
                "SELECT failed_attempts, locked_until FROM web_accounts WHERE user_id = ?",
                (int(row["user_id"]),),
            )
            cur = next(iter(cur_rows), None)
            prev_lock = _parse_time(cur["locked_until"]) if cur else None
            # After a lockout expires, start a fresh attempt window instead of
            # locking again on the very first mistyped password forever.
            base = (
                0
                if (prev_lock is not None and prev_lock <= now_dt)
                else int((cur["failed_attempts"] if cur else 0) or 0)
            )
            attempts = base + 1
            lock = _utc_after(LOGIN_LOCK_SECONDS) if attempts >= MAX_FAILED_LOGINS else None
            await db.db.execute(
                "UPDATE web_accounts SET failed_attempts = ?, locked_until = ?, updated_at = ?"
                " WHERE user_id = ?",
                (attempts, lock, _utc_now(), int(row["user_id"])),
            )
        raise AuthError("invalid_credentials", 401)

    if row["banned"]:
        raise AuthError("user_banned", 403)

    await db._write(
        "UPDATE web_accounts SET failed_attempts = 0, locked_until = NULL, updated_at = ?"
        " WHERE user_id = ?",
        (_utc_now(), int(row["user_id"])),
    )
    return _user_payload(
        int(row["user_id"]),
        email_norm,
        str(row["first_name"] or ""),
        row["email_verified_at"] is not None,
        False,
    )


async def update_password(db: Database, user_id: int, new_password: Any) -> None:
    password_norm = validate_password(new_password)
    await db._write(
        "UPDATE web_accounts SET password_hash = ?, updated_at = ? WHERE user_id = ?",
        (hash_password(password_norm), _utc_now(), int(user_id)),
    )


async def verify_user_password(db: Database, user_id: int, password: Any) -> bool:
    """Check a password against one account's stored digest (no side effects)."""
    rows = await db.db.execute_fetchall(
        "SELECT password_hash FROM web_accounts WHERE user_id = ?", (int(user_id),)
    )
    row = next(iter(rows), None)
    if row is None:
        return False
    return verify_password(str(password if password is not None else ""), str(row["password_hash"]))


async def mark_email_verified(db: Database, user_id: int) -> None:
    await db._write(
        "UPDATE web_accounts SET email_verified_at = ?, updated_at = ?"
        " WHERE user_id = ? AND email_verified_at IS NULL",
        (_utc_now(), _utc_now(), int(user_id)),
    )


# ----------------------------------------------------------------------- OTP
@dataclass
class OtpOutcome:
    created: bool
    delivered: bool


async def prepare_otp(
    db: Database,
    *,
    purpose: str,
    identifier: str,
    cooldown: bool = True,
) -> tuple[int, str] | None:
    """Atomically check cooldown/hourly quota and persist a new OTP code.

    Returns ``(otp_id, raw_code)`` when a new code should be delivered, or
    ``None`` when suppressed by cooldown or hourly quota. Keeping network
    delivery out of this function allows callers (like WSGI handlers sharing
    ``DatabaseBroker``) to release the DB lock before performing SMTP/HTTP I/O.
    """
    identifier_norm = str(identifier or "").strip().lower()
    code = "".join(secrets.choice(string.digits) for _ in range(6))
    code_hash = _digest_secret(code)
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    window_start = (now_dt - timedelta(seconds=OTP_ISSUE_WINDOW_SECONDS)).isoformat()
    expires = (now_dt + timedelta(seconds=OTP_TTL_SECONDS)).isoformat()

    async with db._transaction():
        if cooldown:
            rows = await db.db.execute_fetchall(
                "SELECT created_at FROM web_otp_codes WHERE purpose = ? AND identifier = ?"
                " AND consumed_at IS NULL ORDER BY otp_id DESC LIMIT 1",
                (purpose, identifier_norm),
            )
            latest = next(iter(rows), None)
            created = _parse_time(latest["created_at"]) if latest else None
            if created is not None and (
                now_dt - created
            ).total_seconds() < OTP_RESEND_COOLDOWN_SECONDS:
                return None

        rows = await db.db.execute_fetchall(
            "SELECT COUNT(*) AS recent FROM web_otp_codes WHERE purpose = ?"
            " AND identifier = ? AND created_at >= ?",
            (purpose, identifier_norm, window_start),
        )
        recent = next(iter(rows), None)
        if recent is not None and int(recent["recent"] or 0) >= OTP_MAX_ISSUES_PER_HOUR:
            logger.warning("otp issue budget exhausted (purpose=%s)", purpose)
            return None

        await db.db.execute(
            "UPDATE web_otp_codes SET consumed_at = ? WHERE purpose = ?"
            " AND identifier = ? AND consumed_at IS NULL",
            (now, purpose, identifier_norm),
        )
        cur = await db.db.execute(
            "INSERT INTO web_otp_codes(purpose, identifier, code_hash, created_at,"
            " expires_at) VALUES (?, ?, ?, ?, ?)",
            (purpose, identifier_norm, code_hash, now, expires),
        )
        otp_id = int(cur.lastrowid or 0)
    return otp_id, code


async def cancel_undelivered_otp(db: Database, otp_id: int) -> None:
    """Invalidate an OTP whose outbound delivery failed so it does not trigger cooldown."""
    await db._write(
        "UPDATE web_otp_codes SET consumed_at = ? WHERE otp_id = ? AND consumed_at IS NULL",
        (_utc_now(), int(otp_id)),
    )


def deliver_otp_sync(
    sender: OtpSender,
    *,
    otp_id: int,
    purpose: str,
    identifier: str,
    code: str,
) -> bool:
    """Invoke synchronous SMTP/HTTP delivery without ever raising or logging ``code``."""
    try:
        delivered = bool(
            sender.send(
                to_email=str(identifier or "").strip().lower(),
                purpose=purpose,
                code=code,
            )
        )
    except Exception:  # noqa: BLE001 - a broken provider must not 500 the API
        delivered = False
    if not delivered:
        logger.warning("otp delivery failed (otp_id=%s purpose=%s)", otp_id, purpose)
    return delivered


async def issue_otp(
    db: Database,
    *,
    purpose: str,
    identifier: str,
    sender: OtpSender | None,
    cooldown: bool = True,
) -> OtpOutcome:
    """Create and deliver a one-time code; safely defers when impossible.

    A repeat within the cooldown window is accepted silently without a second
    code (the caller's response must not reveal whether the account exists);
    the same silent answer covers the per-account hourly issue budget. Delivery
    failure is logged by reference only and never echoes the code.
    """
    identifier_norm = str(identifier or "").strip().lower()
    if sender is None:
        return OtpOutcome(created=False, delivered=False)
    prepared = await prepare_otp(
        db, purpose=purpose, identifier=identifier_norm, cooldown=cooldown
    )
    if prepared is None:
        return OtpOutcome(created=False, delivered=True)
    otp_id, code = prepared
    delivered = deliver_otp_sync(
        sender, otp_id=otp_id, purpose=purpose, identifier=identifier_norm, code=code
    )
    if not delivered:
        await cancel_undelivered_otp(db, otp_id)
    return OtpOutcome(created=True, delivered=delivered)


async def verify_otp(
    db: Database, *, purpose: str, identifier: str, code: Any
) -> bool:
    """Consume a live code on success; every miss burns one attempt.

    Single use is race-proof: success claims the row with an atomic
    ``consumed_at IS NULL`` update, so two concurrent verifications of the same
    code can never both succeed. An unknown identifier pays the same scrypt
    cost as a wrong code (timing equalization) and answers identically.
    """
    identifier_norm = str(identifier or "").strip().lower()
    submitted = str(code or "").strip()
    rows = await db.db.execute_fetchall(
        "SELECT otp_id, code_hash, expires_at, attempts FROM web_otp_codes"
        " WHERE purpose = ? AND identifier = ? AND consumed_at IS NULL"
        " ORDER BY otp_id DESC LIMIT 1",
        (purpose, identifier_norm),
    )
    row = next(iter(rows), None)
    if row is None:
        _verify_secret(submitted or "x", _dummy_code_hash())
        return False
    now = datetime.now(timezone.utc)
    expires = _parse_time(row["expires_at"])
    if expires is None or expires <= now:
        # Expired codes can never verify again; burn the row outright.
        await db._write(
            "UPDATE web_otp_codes SET consumed_at = ? WHERE otp_id = ?"
            " AND consumed_at IS NULL",
            (_utc_now(), int(row["otp_id"])),
        )
        return False
    attempts = int(row["attempts"] or 0)
    if attempts >= OTP_MAX_ATTEMPTS:
        await db._write(
            "UPDATE web_otp_codes SET consumed_at = ? WHERE otp_id = ?"
            " AND consumed_at IS NULL",
            (_utc_now(), int(row["otp_id"])),
        )
        return False
    if not _verify_secret(submitted, str(row["code_hash"])):
        # Atomic increment: concurrent guesses can never race past the cap.
        await db._write(
            "UPDATE web_otp_codes SET attempts = attempts + 1 WHERE otp_id = ?"
            " AND consumed_at IS NULL AND attempts < ?",
            (int(row["otp_id"]), OTP_MAX_ATTEMPTS),
        )
        return False
    async with db._transaction():
        cur = await db.db.execute(
            "UPDATE web_otp_codes SET consumed_at = ? WHERE otp_id = ?"
            " AND consumed_at IS NULL",
            (_utc_now(), int(row["otp_id"])),
        )
        claimed = cur.rowcount == 1
    return claimed


async def issue_reset_grant(db: Database, *, email: str) -> str:
    """After a verified recovery code, hand out one one-use reset token."""
    identifier_norm = str(email or "").strip().lower()
    token = new_token()
    now = _utc_now()
    async with db._transaction():
        await db.db.execute(
            "UPDATE web_otp_codes SET consumed_at = ? WHERE purpose = ?"
            " AND identifier = ? AND consumed_at IS NULL",
            (now, PURPOSE_RESET_GRANT, identifier_norm),
        )
        await db.db.execute(
            "INSERT INTO web_otp_codes(purpose, identifier, code_hash, created_at,"
            " expires_at) VALUES (?, ?, ?, ?, ?)",
            (
                PURPOSE_RESET_GRANT,
                identifier_norm,
                token_digest(token),
                now,
                _utc_after(RESET_GRANT_TTL_SECONDS),
            ),
        )
    return token


async def consume_reset_grant(db: Database, token: Any) -> str | None:
    """Consume a reset grant; returns the account email or ``None``.

    The claim is an atomic ``consumed_at IS NULL`` update: two concurrent
    submissions of the same grant can never both reset the password.
    """
    raw = str(token or "").strip()
    if not raw:
        return None
    rows = await db.db.execute_fetchall(
        "SELECT otp_id, identifier, expires_at FROM web_otp_codes"
        " WHERE purpose = ? AND code_hash = ? AND consumed_at IS NULL"
        " ORDER BY otp_id DESC LIMIT 1",
        (PURPOSE_RESET_GRANT, token_digest(raw)),
    )
    row = next(iter(rows), None)
    if row is None:
        return None
    expires = _parse_time(row["expires_at"])
    if expires is None or expires <= datetime.now(timezone.utc):
        return None
    async with db._transaction():
        cur = await db.db.execute(
            "UPDATE web_otp_codes SET consumed_at = ? WHERE otp_id = ?"
            " AND consumed_at IS NULL",
            (_utc_now(), int(row["otp_id"])),
        )
        claimed = cur.rowcount == 1
    return str(row["identifier"]) if claimed else None


async def user_id_for_email(db: Database, email: str) -> int | None:
    rows = await db.db.execute_fetchall(
        "SELECT user_id FROM web_accounts WHERE email = ?",
        (str(email or "").strip().lower(),),
    )
    row = next(iter(rows), None)
    return int(row["user_id"]) if row is not None else None
