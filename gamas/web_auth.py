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

from . import db_web_auth as repo
from . import web_rbac
from .db import Database
from .persistence.session import transaction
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
    await repo.web_session_insert(
        db,
        token_hash=token_digest(token),
        csrf_hash=session.csrf_hash,
        user_id=session.user_id,
        created_at=session.created_at,
        expires_at=session.expires_at,
    )
    return token, csrf, session


async def load_session(db: Database, raw_token: str) -> Session | None:
    """The live session behind a cookie secret, or ``None`` (never raises)."""
    if not raw_token:
        return None
    row = await repo.web_session_lookup(db, token_digest(raw_token))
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
        await repo.web_session_touch(db, token_digest(raw_token), _utc_now())
    return Session(
        user_id=int(row["user_id"]),
        csrf_hash=str(row["csrf_hash"]),
        created_at=str(row["created_at"]),
        expires_at=str(row["expires_at"]),
    )


async def revoke_session(db: Database, raw_token: str) -> None:
    await repo.web_session_revoke(db, token_digest(raw_token), _utc_now())


async def rotate_session_csrf(db: Database, raw_token: str) -> str:
    """Mint a new CSRF token and bind its digest to the active session row."""
    csrf = new_token()
    await repo.web_session_set_csrf(db, token_digest(raw_token), token_digest(csrf))
    return csrf


async def revoke_user_sessions(
    db: Database, user_id: int, *, keep_token: str | None = None
) -> None:
    """Revoke every session of an account (optionally keeping one)."""
    if keep_token is None:
        await repo.web_sessions_revoke_all(db, int(user_id), _utc_now())
        return
    await repo.web_sessions_revoke_others(
        db, int(user_id), token_digest(keep_token), _utc_now()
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
    row = await repo.web_account_profile(db, int(user_id))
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
    password_hash: str | None = None,
) -> dict[str, Any]:
    """Register a web account in one transaction and return its payload.

    The account joins the existing ownership key through a synthetic negative
    ``users.telegram_id`` (real Telegram ids are positive, so no collision is
    possible) and gets its own ('web', email) identity row. Existing identity
    records are never touched.
    """
    email_norm = normalize_email(email)
    name = validate_display_name(display_name) or email_norm.split("@", 1)[0]
    if password_hash is None:
        password_norm = validate_password(password)
        password_hash = hash_password(password_norm)
    now = _utc_now()

    async with transaction(db) as tx:
        if await repo.web_account_email_exists(tx, email_norm):
            raise AuthError("email_taken", 409)
        legacy_id = await repo.web_account_next_legacy_id(tx)
        await repo.web_account_insert(
            tx,
            legacy_id=legacy_id,
            email=email_norm,
            password_hash=password_hash,
            display_name=name,
            now=now,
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


def _scrypt_workers() -> int:
    """Bounded scrypt worker count (default 2, ~32 MiB peak — fits 2 GB / 3 vCPU hosts)."""
    raw = os.environ.get("GAMAS_SCRYPT_THREADS", "2").strip()
    try:
        value = int(raw)
    except ValueError:
        return 2
    return max(1, min(4, value))


def _hasher() -> ThreadPoolExecutor:
    """Bounded scrypt hashing pool per process, fed first come, first served.

    Capped via ``GAMAS_SCRYPT_THREADS`` (default 2, max 4) so concurrent logins
    do not serialise behind a single thread while keeping allocator buffers
    bounded (~16 MiB per thread) for 2 GB RAM shared hosts.
    """
    global _hash_executor
    pid = os.getpid()  # a forked worker does not inherit the thread
    with _hash_executor_lock:
        if _hash_executor is None or _hash_executor[0] != pid:
            executor = ThreadPoolExecutor(_scrypt_workers(), thread_name_prefix="gamas-scrypt")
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
    row = await repo.web_account_password_and_lock(db, email_norm)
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
    row = await repo.web_account_login_row(db, email_norm)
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
        async with transaction(db) as tx:
            cur = await repo.web_account_lock_state(tx, int(row["user_id"]))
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
            await repo.web_account_record_failure(
                tx, int(row["user_id"]), attempts=attempts, locked_until=lock, now=_utc_now()
            )
        raise AuthError("invalid_credentials", 401)

    if row["banned"]:
        raise AuthError("user_banned", 403)

    await repo.web_account_clear_failures(db, int(row["user_id"]), _utc_now())
    return _user_payload(
        int(row["user_id"]),
        email_norm,
        str(row["first_name"] or ""),
        row["email_verified_at"] is not None,
        False,
    )


async def update_password(
    db: Database,
    user_id: int,
    new_password: Any,
    *,
    password_hash: str | None = None,
) -> None:
    if password_hash is None:
        password_norm = validate_password(new_password)
        password_hash = hash_password(password_norm)
    await repo.web_account_set_password(
        db, int(user_id), password_hash, _utc_now()
    )


async def user_password_hash(db: Database, user_id: int) -> str | None:
    """Return the stored password digest for ``user_id`` without hashing."""
    row = await repo.web_account_password_hash(db, int(user_id))
    return str(row["password_hash"]) if row is not None else None


async def mark_email_verified(db: Database, user_id: int) -> None:
    await repo.web_account_mark_verified(db, int(user_id), _utc_now())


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

    async with transaction(db) as tx:
        if cooldown:
            latest = await repo.web_otp_latest_open_created(tx, purpose, identifier_norm)
            created = _parse_time(latest["created_at"]) if latest else None
            if created is not None and (
                now_dt - created
            ).total_seconds() < OTP_RESEND_COOLDOWN_SECONDS:
                return None

        recent = await repo.web_otp_recent_count(tx, purpose, identifier_norm, window_start)
        if recent is not None and int(recent["recent"] or 0) >= OTP_MAX_ISSUES_PER_HOUR:
            logger.warning("otp issue budget exhausted (purpose=%s)", purpose)
            return None

        await repo.web_otp_consume_open(tx, purpose, identifier_norm, now)
        otp_id = await repo.web_otp_insert(
            tx,
            purpose=purpose,
            identifier=identifier_norm,
            code_hash=code_hash,
            created_at=now,
            expires_at=expires,
        )
    return otp_id, code


async def cancel_undelivered_otp(db: Database, otp_id: int) -> None:
    """Invalidate an OTP whose outbound delivery failed so it does not trigger cooldown."""
    await repo.web_otp_cancel(db, int(otp_id), _utc_now())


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
    row = await repo.web_otp_latest_open(db, purpose, identifier_norm)
    if row is None:
        _verify_secret(submitted or "x", _dummy_code_hash())
        return False
    now = datetime.now(timezone.utc)
    expires = _parse_time(row["expires_at"])
    if expires is None or expires <= now:
        # Expired codes can never verify again; burn the row outright.
        await repo.web_otp_burn(db, int(row["otp_id"]), _utc_now())
        return False
    attempts = int(row["attempts"] or 0)
    if attempts >= OTP_MAX_ATTEMPTS:
        await repo.web_otp_burn(db, int(row["otp_id"]), _utc_now())
        return False
    if not _verify_secret(submitted, str(row["code_hash"])):
        # Atomic increment: concurrent guesses can never race past the cap.
        await repo.web_otp_count_attempt(db, int(row["otp_id"]), OTP_MAX_ATTEMPTS)
        return False
    async with transaction(db) as tx:
        latest = await repo.web_otp_latest_open(db, purpose, identifier_norm)
        if (
            latest is None
            or int(latest["otp_id"]) != int(row["otp_id"])
            or int(latest["attempts"] or 0) >= OTP_MAX_ATTEMPTS
        ):
            return False
        claimed = await repo.web_otp_claim(tx, int(row["otp_id"]), _utc_now())
    return claimed


async def issue_reset_grant(db: Database, *, email: str) -> str:
    """After a verified recovery code, hand out one one-use reset token."""
    identifier_norm = str(email or "").strip().lower()
    token = new_token()
    now = _utc_now()
    async with transaction(db) as tx:
        await repo.web_otp_consume_open(tx, PURPOSE_RESET_GRANT, identifier_norm, now)
        await repo.web_otp_insert(
            tx,
            purpose=PURPOSE_RESET_GRANT,
            identifier=identifier_norm,
            code_hash=token_digest(token),
            created_at=now,
            expires_at=_utc_after(RESET_GRANT_TTL_SECONDS),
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
    row = await repo.web_otp_open_by_hash(db, PURPOSE_RESET_GRANT, token_digest(raw))
    if row is None:
        return None
    expires = _parse_time(row["expires_at"])
    if expires is None or expires <= datetime.now(timezone.utc):
        return None
    async with transaction(db) as tx:
        claimed = await repo.web_otp_claim(tx, int(row["otp_id"]), _utc_now())
    return str(row["identifier"]) if claimed else None


async def user_id_for_email(db: Database, email: str) -> int | None:
    row = await repo.web_account_user_id(db, str(email or "").strip().lower())
    return int(row["user_id"]) if row is not None else None
