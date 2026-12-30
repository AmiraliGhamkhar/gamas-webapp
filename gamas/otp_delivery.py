"""Provider-independent one-time-code delivery for web verification and recovery.

This module owns *delivery* of OTP codes; :mod:`gamas.web_auth` owns their
lifecycle (issuance, expiry, single use, rate limits). The boundary is the
:class:`OtpSender` protocol: ``send()`` hands a code to a channel and reports
whether it was accepted for delivery. Nothing here stores, logs or returns a
code — it only ever travels to the account's own delivery address.

Three implementations, strictly separated by configuration:

* :class:`SmtpOtpSender` — a real production provider: any SMTP relay
  (cPanel mail, Postmark, SES SMTP, ...) configured through environment
  variables, with a request timeout, controlled retry of transient failures
  and no retry of permanent rejections.
* :class:`HttpJsonOtpSender` — a real production provider: any JSON HTTP
  delivery API (Resend, Brevo, Mailgun, ...) mapped through a body template.
* :class:`DevOutboxSender` — development/test only: writes the delivered
  message into a private directory. :func:`otp_sender_from_env` refuses it
  whenever ``GAMAS_ENV`` declares production.

:func:`otp_sender_from_env` is the single configuration entry point. Invalid
configuration raises :class:`OtpConfigError` at startup (fail fast, naming the
offending variable); *absent* configuration returns ``None``, and the dependent
API flows are then refused honestly (``503``) instead of pretending a message
was sent.
"""

from __future__ import annotations
from .errors import GamasError

import json
import logging
import os
import secrets
import smtplib
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Callable, Protocol
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

#: Minutes a delivered code stays valid; must match ``web_auth.OTP_TTL_SECONDS``.
CODE_TTL_MINUTES = 10

#: Machine-readable delivery status recorded by every sender as ``last_status``.
DELIVERED = "delivered"
REJECTED = "rejected"
TEMPORARY_FAILURE = "temporary_failure"
PERMANENT_FAILURE = "permanent_failure"


class OtpConfigError(GamasError, ValueError):
    """Invalid delivery configuration; message names variables, never values."""


class OtpDeliveryError(GamasError, RuntimeError):
    """Internal delivery failure; the message is safe to log (no code/keys)."""


@dataclass(frozen=True)
class DeliveryStatus:
    """The outcome of the most recent :meth:`OtpSender.send` call.

    ``detail`` is a sanitized provider reference (an SMTP reply line or HTTP
    status, with codes and credentials scrubbed) — never a secret.
    """

    outcome: str
    detail: str | None = None


class OtpSender(Protocol):
    """Delivery channel for one-time codes (email in production)."""

    def send(self, *, to_email: str, purpose: str, code: str) -> bool:
        """Deliver ``code``; ``True`` only when the message was handed off."""


_SUBJECTS = {
    "email_verification": "Verify your Gamas email",
    "password_reset": "Your Gamas password reset code",
}

_BODY_LEAD = {
    "email_verification": "Use this code to verify your Gamas email address:",
    "password_reset": "Use this code to reset your Gamas account password:",
}


def _subject_for(purpose: str) -> str:
    return _SUBJECTS.get(purpose, "Your Gamas one-time code")


def _body_for(purpose: str, code: str) -> str:
    lead = _BODY_LEAD.get(purpose, "Your Gamas one-time code is:")
    return (
        f"{lead}\n\n    {code}\n\n"
        f"The code is valid for {CODE_TTL_MINUTES} minutes and can be used once.\n"
        "If you did not request it, you can safely ignore this message.\n"
    )


def _scrub(text: str, secrets_to_hide: list[str | None]) -> str:
    """Remove delivered codes and credentials from anything we might log."""
    out = str(text)
    for secret in secrets_to_hide:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "[redacted]")
    return out


class DevOutboxSender:
    """Development/test provider: drops the message into a private directory.

    This is an explicit operator choice (``GAMAS_OTP_OUTBOX_DIR``), never the
    silent default: production must configure a real delivery service or the
    dependent flows stay refused. Files are written with ``0600`` and are the
    delivered message itself, not an application log. :func:`otp_sender_from_env`
    refuses to build this sender when ``GAMAS_ENV`` is production.
    """

    def __init__(self, outbox_dir: Path) -> None:
        self.outbox_dir = Path(outbox_dir)
        self.last_status = DeliveryStatus(DELIVERED)

    def send(self, *, to_email: str, purpose: str, code: str) -> bool:
        try:
            self.outbox_dir.mkdir(parents=True, exist_ok=True)
            name = (
                f"otp-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}"
                f"-{secrets.token_hex(4)}.txt"
            )
            path = self.outbox_dir / name
            body = (
                f"To: {to_email}\nPurpose: {purpose}\nCode: {code}\n"
                f"Sent-At: {datetime.now(timezone.utc).isoformat()}\n"
            )
            path.write_text(body, encoding="utf-8")
            path.chmod(0o600)
            self.last_status = DeliveryStatus(DELIVERED)
            return True
        except OSError as exc:
            self.last_status = DeliveryStatus(
                TEMPORARY_FAILURE, _scrub(str(exc), [code])
            )
            logger.warning("otp outbox delivery failed (purpose=%s)", purpose)
            return False


class SmtpOtpSender:
    """Production delivery through an SMTP relay (stdlib :mod:`smtplib`).

    One message per call, always over a fresh connection with an explicit
    timeout. Transient failures (connect, disconnect, timeout, 4xx SMTP
    replies) are retried up to ``max_attempts`` with linear backoff; permanent
    rejections are not. Failures never surface the code or credentials.
    """

    def __init__(
        self,
        *,
        host: str,
        port: int = 587,
        username: str | None = None,
        password: str | None = None,
        from_addr: str = "",
        starttls: bool = True,
        use_ssl: bool = False,
        timeout: float = 10.0,
        max_attempts: int = 2,
        retry_backoff_seconds: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
        smtp_factory: Callable[..., Any] | None = None,
    ) -> None:
        if not host or not str(host).strip():
            raise OtpConfigError("smtp host is required")
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise OtpConfigError("smtp port must be an integer in 1..65535")
        if not from_addr or "@" not in from_addr:
            raise OtpConfigError("smtp from address must be a valid email address")
        if starttls and use_ssl:
            raise OtpConfigError("smtp starttls and ssl are mutually exclusive")
        if not 0.1 <= float(timeout) <= 120.0:
            raise OtpConfigError("smtp timeout must be in 0.1..120 seconds")
        if not 1 <= int(max_attempts) <= 5:
            raise OtpConfigError("smtp max attempts must be in 1..5")
        if (username is None) != (password is None):
            raise OtpConfigError("smtp username and password must be set together")
        self.host = str(host).strip()
        self.port = int(port)
        self.username = str(username) if username else None
        self.password = str(password) if password else None
        self.from_addr = str(from_addr).strip()
        self.starttls = bool(starttls)
        self.use_ssl = bool(use_ssl)
        self.timeout = float(timeout)
        self.max_attempts = int(max_attempts)
        self.retry_backoff_seconds = float(retry_backoff_seconds)
        self._sleep = sleep
        self._smtp_factory = smtp_factory
        self.last_status = DeliveryStatus(DELIVERED)

    def send(self, *, to_email: str, purpose: str, code: str) -> bool:
        message = EmailMessage()
        message["From"] = self.from_addr
        message["To"] = to_email
        message["Subject"] = _subject_for(purpose)
        message.set_content(_body_for(purpose, code))

        last_error = "no attempt made"
        for attempt in range(self.max_attempts):
            if attempt:
                self._sleep(self.retry_backoff_seconds * attempt)
            try:
                self._deliver_once(message)
            except Exception as exc:  # noqa: BLE001 - classified below, never 500s
                last_error = _scrub(str(exc), [code, self.password])
                if _smtp_transient(exc):
                    self.last_status = DeliveryStatus(TEMPORARY_FAILURE, last_error)
                    logger.warning(
                        "otp smtp delivery transient failure (purpose=%s attempt=%d)",
                        purpose,
                        attempt + 1,
                    )
                    continue
                self.last_status = DeliveryStatus(REJECTED, last_error)
                logger.warning(
                    "otp smtp delivery rejected (purpose=%s attempt=%d)",
                    purpose,
                    attempt + 1,
                )
                return False
            self.last_status = DeliveryStatus(DELIVERED)
            return True
        self.last_status = DeliveryStatus(PERMANENT_FAILURE, last_error)
        return False

    def _deliver_once(self, message: EmailMessage) -> None:
        factory = self._smtp_factory
        if self.use_ssl:
            client = (
                factory(self.host, self.port, timeout=self.timeout)
                if factory is not None
                else smtplib.SMTP_SSL(
                    self.host,
                    self.port,
                    timeout=self.timeout,
                    context=ssl.create_default_context(),
                )
            )
        else:
            client = (
                factory(self.host, self.port, timeout=self.timeout)
                if factory is not None
                else smtplib.SMTP(self.host, self.port, timeout=self.timeout)
            )
        with client:
            client.ehlo()
            if self.starttls:
                client.starttls(context=ssl.create_default_context())
                client.ehlo()
            if self.username is not None:
                client.login(self.username, self.password or "")
            client.send_message(message)


def _smtp_transient(exc: Exception) -> bool:
    """Connection-level failures and 4xx SMTP replies are worth retrying."""
    if isinstance(
        exc,
        (
            TimeoutError,
            ConnectionError,
            smtplib.SMTPServerDisconnected,
            smtplib.SMTPConnectError,
        ),
    ):
        return True
    if isinstance(exc, smtplib.SMTPResponseException):
        return 400 <= exc.smtp_code < 500
    return False


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse HTTP 3xx redirects so OTP payloads/auth headers cannot be forwarded."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ARG002
        raise urllib.error.HTTPError(
            req.full_url, code, "redirects are not permitted", headers, fp
        )


def _default_no_redirect_open(request: urllib.request.Request, *, timeout: float):
    opener = urllib.request.build_opener(_NoRedirectHandler())
    return opener.open(request, timeout=timeout)


class HttpJsonOtpSender:
    """Production delivery through any JSON HTTP API (stdlib :mod:`urllib`).

    The provider's request body is mapped by a JSON template whose string
    values may contain the placeholders ``{to}``, ``{subject}``, ``{text}``,
    ``{code}``, ``{purpose}`` and ``{from}``; substitution happens after JSON
    parsing, so values are always correctly escaped. ``2xx`` delivers; ``4xx``
    is a permanent rejection; ``5xx``, timeouts and connection errors are
    transient and retried up to ``max_attempts``. The endpoint must be HTTPS
    (plain HTTP is accepted for loopback hosts so integration tests can run
    against a local server).
    """

    DEFAULT_TEMPLATE = '{"to": "{to}", "subject": "{subject}", "text": "{text}"}'

    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        auth_header: str = "Authorization",
        auth_scheme: str = "Bearer",
        from_addr: str = "",
        template: str | None = None,
        timeout: float = 10.0,
        max_attempts: int = 2,
        retry_backoff_seconds: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        parsed = urlparse(str(url or ""))
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise OtpConfigError("http endpoint must be an absolute http(s) URL")
        if parsed.scheme != "https" and parsed.hostname not in {
            "localhost",
            "127.0.0.1",
            "::1",
        }:
            raise OtpConfigError("http endpoint must use https outside loopback")
        if not api_key or not str(api_key).strip():
            raise OtpConfigError("http api key is required")
        if not auth_header or not str(auth_header).strip():
            raise OtpConfigError("http auth header name is required")
        if not 0.1 <= float(timeout) <= 120.0:
            raise OtpConfigError("http timeout must be in 0.1..120 seconds")
        if not 1 <= int(max_attempts) <= 5:
            raise OtpConfigError("http max attempts must be in 1..5")
        template_text = template if template is not None else self.DEFAULT_TEMPLATE
        try:
            parsed_template = json.loads(template_text)
        except (TypeError, ValueError) as exc:
            raise OtpConfigError("http body template must be valid JSON") from exc
        if not isinstance(parsed_template, dict) or not parsed_template:
            raise OtpConfigError("http body template must be a JSON object")
        self.url = str(url)
        self.api_key = str(api_key)
        self.auth_header = str(auth_header).strip()
        self.auth_scheme = str(auth_scheme or "").strip()
        self.from_addr = str(from_addr)
        self._template = parsed_template
        self.timeout = float(timeout)
        self.max_attempts = int(max_attempts)
        self.retry_backoff_seconds = float(retry_backoff_seconds)
        self._sleep = sleep
        self._opener = opener or _default_no_redirect_open
        self.last_status = DeliveryStatus(DELIVERED)

    def send(self, *, to_email: str, purpose: str, code: str) -> bool:
        payload = _substitute(self._template, {
            "to": to_email,
            "subject": _subject_for(purpose),
            "text": _body_for(purpose, code),
            "code": code,
            "purpose": purpose,
            "from": self.from_addr,
        })
        body = json.dumps(payload).encode("utf-8")
        auth_value = (
            f"{self.auth_scheme} {self.api_key}".strip()
            if self.auth_scheme
            else self.api_key
        )
        last_error = "no attempt made"
        for attempt in range(self.max_attempts):
            if attempt:
                self._sleep(self.retry_backoff_seconds * attempt)
            try:
                status = self._deliver_once(body, auth_value)
            except urllib.error.HTTPError as exc:
                last_error = _scrub(f"http {exc.code}", [code, self.api_key])
                if 400 <= exc.code < 500 and exc.code != 429:
                    self.last_status = DeliveryStatus(REJECTED, last_error)
                    logger.warning(
                        "otp http delivery rejected (purpose=%s status=%d)",
                        purpose,
                        exc.code,
                    )
                    return False
                self.last_status = DeliveryStatus(TEMPORARY_FAILURE, last_error)
                logger.warning(
                    "otp http delivery transient failure (purpose=%s status=%d attempt=%d)",
                    purpose,
                    exc.code,
                    attempt + 1,
                )
                continue
            except Exception as exc:  # noqa: BLE001 - timeouts, DNS, resets, ...
                last_error = _scrub(str(exc), [code, self.api_key])
                self.last_status = DeliveryStatus(TEMPORARY_FAILURE, last_error)
                logger.warning(
                    "otp http delivery transient failure (purpose=%s attempt=%d)",
                    purpose,
                    attempt + 1,
                )
                continue
            if 200 <= status < 300:
                self.last_status = DeliveryStatus(DELIVERED, f"http {status}")
                return True
            last_error = f"http {status}"
            self.last_status = DeliveryStatus(REJECTED, last_error)
            return False
        self.last_status = DeliveryStatus(PERMANENT_FAILURE, last_error)
        return False

    def _deliver_once(self, body: bytes, auth_value: str) -> int:
        request = urllib.request.Request(
            self.url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                self.auth_header: auth_value,
            },
        )
        with self._opener(request, timeout=self.timeout) as response:
            return int(getattr(response, "status", 200) or 200)


def _substitute(template: Any, values: dict[str, str]) -> Any:
    """Replace placeholders inside JSON string values (correctly escaped)."""
    if isinstance(template, str):
        out = template
        for key, value in values.items():
            out = out.replace("{" + key + "}", value)
        return out
    if isinstance(template, dict):
        return {k: _substitute(v, values) for k, v in template.items()}
    if isinstance(template, list):
        return [_substitute(v, values) for v in template]
    return template


# ----------------------------------------------------------- env configuration
def _env_str(name: str) -> str:
    return os.environ.get(name, "").strip()


def _env_int(name: str, default: int, low: int, high: int) -> int:
    raw = _env_str(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise OtpConfigError(f"{name} must be an integer") from exc
    if not low <= value <= high:
        raise OtpConfigError(f"{name} must be in {low}..{high}")
    return value


def _env_float(name: str, default: float, low: float, high: float) -> float:
    raw = _env_str(name)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise OtpConfigError(f"{name} must be a number") from exc
    if not low <= value <= high:
        raise OtpConfigError(f"{name} must be in {low}..{high}")
    return value


def _env_bool(name: str, default: bool) -> bool:
    raw = _env_str(name).lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise OtpConfigError(f"{name} must be one of 1/0, true/false, yes/no, on/off")


def _production_mode() -> bool:
    return _env_str("GAMAS_ENV").lower() in {"production", "prod"}


def _smtp_sender_from_env() -> SmtpOtpSender:
    host = _env_str("GAMAS_OTP_SMTP_HOST")
    if not host:
        raise OtpConfigError(
            "GAMAS_OTP_SMTP_HOST is required when the smtp delivery provider is selected"
        )
    user = _env_str("GAMAS_OTP_SMTP_USER") or None
    password = _env_str("GAMAS_OTP_SMTP_PASSWORD") or None
    if (user is None) != (password is None):
        raise OtpConfigError(
            "GAMAS_OTP_SMTP_USER and GAMAS_OTP_SMTP_PASSWORD must be set together"
        )
    from_addr = _env_str("GAMAS_OTP_SMTP_FROM")
    if not from_addr:
        raise OtpConfigError(
            "GAMAS_OTP_SMTP_FROM is required when the smtp delivery provider is selected"
        )
    starttls = _env_bool("GAMAS_OTP_SMTP_STARTTLS", True)
    use_ssl = _env_bool("GAMAS_OTP_SMTP_SSL", False)
    if starttls and use_ssl:
        raise OtpConfigError(
            "GAMAS_OTP_SMTP_STARTTLS and GAMAS_OTP_SMTP_SSL are mutually exclusive"
        )
    if _production_mode() and not starttls and not use_ssl:
        raise OtpConfigError(
            "GAMAS_OTP_SMTP_STARTTLS or GAMAS_OTP_SMTP_SSL must be enabled when GAMAS_ENV=production"
        )
    try:
        return SmtpOtpSender(
            host=host,
            port=_env_int("GAMAS_OTP_SMTP_PORT", 587, 1, 65535),
            username=user,
            password=password,
            from_addr=from_addr,
            starttls=starttls,
            use_ssl=use_ssl,
            timeout=_env_float("GAMAS_OTP_SMTP_TIMEOUT_SECONDS", 10.0, 0.1, 120.0),
            max_attempts=_env_int("GAMAS_OTP_SMTP_MAX_ATTEMPTS", 2, 1, 5),
        )
    except OtpConfigError as exc:
        raise OtpConfigError(f"GAMAS_OTP_SMTP configuration: {exc}") from exc


def _http_sender_from_env() -> HttpJsonOtpSender:
    url = _env_str("GAMAS_OTP_HTTP_URL")
    if not url:
        raise OtpConfigError(
            "GAMAS_OTP_HTTP_URL is required when the http delivery provider is selected"
        )
    api_key = _env_str("GAMAS_OTP_HTTP_API_KEY")
    if not api_key:
        raise OtpConfigError(
            "GAMAS_OTP_HTTP_API_KEY is required when the http delivery provider is selected"
        )
    try:
        return HttpJsonOtpSender(
            url=url,
            api_key=api_key,
            auth_header=_env_str("GAMAS_OTP_HTTP_AUTH_HEADER") or "Authorization",
            auth_scheme=os.environ.get("GAMAS_OTP_HTTP_AUTH_SCHEME", "Bearer").strip(),
            from_addr=_env_str("GAMAS_OTP_HTTP_FROM"),
            template=_env_str("GAMAS_OTP_HTTP_TEMPLATE") or None,
            timeout=_env_float("GAMAS_OTP_HTTP_TIMEOUT_SECONDS", 10.0, 0.1, 120.0),
            max_attempts=_env_int("GAMAS_OTP_HTTP_MAX_ATTEMPTS", 2, 1, 5),
        )
    except OtpConfigError as exc:
        raise OtpConfigError(f"GAMAS_OTP_HTTP configuration: {exc}") from exc


def otp_sender_from_env() -> OtpSender | None:
    """Build the configured delivery provider, or ``None`` (no provider).

    ``GAMAS_OTP_PROVIDER`` selects the channel (``auto``, ``smtp``, ``http``,
    ``outbox``; ``auto`` prefers smtp, then http, then the development
    outbox). Present-but-invalid configuration raises :class:`OtpConfigError`
    at startup; absent configuration returns ``None`` and the dependent flows
    answer ``503 delivery_unavailable`` honestly. The development outbox is
    refused whenever ``GAMAS_ENV`` is ``production``.
    """
    provider = (_env_str("GAMAS_OTP_PROVIDER") or "auto").lower()
    if provider not in {"auto", "smtp", "http", "outbox"}:
        raise OtpConfigError(
            "GAMAS_OTP_PROVIDER must be one of auto, smtp, http, outbox"
        )
    if provider == "auto":
        if _env_str("GAMAS_OTP_SMTP_HOST"):
            provider = "smtp"
        elif _env_str("GAMAS_OTP_HTTP_URL"):
            provider = "http"
        elif _env_str("GAMAS_OTP_OUTBOX_DIR"):
            provider = "outbox"
        else:
            return None
    if provider == "outbox":
        if _production_mode():
            raise OtpConfigError(
                "the development outbox (GAMAS_OTP_OUTBOX_DIR) cannot deliver OTP"
                " codes when GAMAS_ENV=production; configure GAMAS_OTP_PROVIDER"
                " smtp or http"
            )
        raw = _env_str("GAMAS_OTP_OUTBOX_DIR")
        if not raw:
            raise OtpConfigError(
                "GAMAS_OTP_OUTBOX_DIR is required when the outbox delivery provider is selected"
            )
        return DevOutboxSender(Path(raw))
    if provider == "smtp":
        return _smtp_sender_from_env()
    return _http_sender_from_env()
