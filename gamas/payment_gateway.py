"""Provider-independent online payment gateway adapters for web checkout.

Implements verified REST API contracts using Python's standard library
(:mod:`urllib.request`) with zero third-party SDK dependencies:

* :class:`ZarinpalPaymentGateway` — ZarinPal REST API v4
  (``/pg/v4/payment/request.json``, ``/pg/v4/payment/verify.json``,
  ``/pg/StartPay/{authority}``) and official ZarinPal sandbox
  (``https://sandbox.zarinpal.com``). Sends authoritative integer Rials with
  explicit ``currency: "IRR"`` on request and verifies against the database's
  stored ``amount_rial``.
* :class:`ZibalPaymentGateway` — Zibal IPG REST API v1
  (``/v1/request``, ``/v1/verify``, ``/v1/inquiry``, ``/start/{trackId}``).
  Verifies both ``result == 100`` (or ``201`` reconciled via ``/v1/inquiry``)
  and exact ``amount == amount_rial`` plus ``orderId`` match.
* :class:`SandboxMockPaymentGateway` — Clearly isolated local test/development
  adapter (``GAMAS_PAYMENT_PROVIDER=sandbox_mock``), strictly refused whenever
  ``GAMAS_ENV=production``.

Security invariants:
* Credentials come solely from server environment variables and are scrubbed
  from all error messages and logs.
* Sandbox modes (``ZARINPAL_SANDBOX=true``, ``ZIBAL_MERCHANT=zibal``,
  ``sandbox_mock``) are strictly refused when ``GAMAS_ENV=production``.
* Browser callback parameters are treated as untrusted hints; only a
  server-to-server ``verify()`` against the locally persisted ``amount_rial``
  and ``gateway_authority`` can report ``outcome == VERIFIED_PAID``.
"""

from __future__ import annotations
from .errors import GamasError

import json
import logging
import os
import re
import secrets
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Protocol
from urllib.parse import urlencode, urlparse

logger = logging.getLogger(__name__)

# Verification outcome constants
VERIFIED_PAID = "paid"
VERIFIED_ALREADY = "already_verified"
VERIFIED_FAILED = "failed"
VERIFIED_CANCELLED = "cancelled"
VERIFIED_AMOUNT_MISMATCH = "amount_mismatch"
VERIFIED_TRANSIENT_ERROR = "transient_error"


class PaymentGatewayConfigError(GamasError, ValueError):
    """Invalid payment gateway configuration; names variables, never secrets."""


class PaymentGatewayError(GamasError, RuntimeError):
    """Sanitized gateway communication or rejection error."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        transient: bool = False,
        provider_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.transient = transient
        self.provider_code = provider_code


@dataclass(frozen=True, slots=True)
class GatewaySession:
    """Authorized payment session returned by ``request_payment``."""

    provider: str
    authority: str
    redirect_url: str
    amount_rial: int
    currency: str = "IRR"
    fee_rial: int | None = None


@dataclass(frozen=True, slots=True)
class CallbackData:
    """Normalized, untrusted query parameters from a browser gateway return."""

    authority: str
    claimed_ok: bool
    cancelled: bool
    raw_status: str
    order_id: str | None = None


@dataclass(frozen=True, slots=True)
class GatewayVerification:
    """Authoritative server-to-server verification outcome."""

    outcome: str
    provider: str
    authority: str
    ref_id: str | None = None
    card_pan: str | None = None
    card_hash: str | None = None
    fee_rial: int | None = None
    verified_amount_rial: int | None = None
    provider_code: str | None = None
    detail: str | None = None

    @property
    def is_paid(self) -> bool:
        return self.outcome in {VERIFIED_PAID, VERIFIED_ALREADY}


class PaymentGateway(Protocol):
    """Gateway adapter boundary."""

    @property
    def slug(self) -> str: ...

    @property
    def is_sandbox(self) -> bool: ...

    def request_payment(
        self,
        *,
        order_id: int,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str | None = None,
        email: str | None = None,
    ) -> GatewaySession: ...

    def parse_callback(self, params: dict[str, str]) -> CallbackData: ...

    def verify_payment(
        self,
        *,
        order_id: int,
        authority: str,
        expected_amount_rial: int,
    ) -> GatewayVerification: ...


def _scrub(text: str, secrets_to_hide: list[str | None]) -> str:
    out = " ".join(str(text).split())
    for secret in secrets_to_hide:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "[redacted]")
    return out[:240]


def _validate_endpoint_url(url: str, *, label: str) -> str:
    cleaned = str(url or "").strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise PaymentGatewayConfigError(f"{label} must be an absolute http(s) URL")
    if parsed.scheme != "https" and parsed.hostname not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        raise PaymentGatewayConfigError(f"{label} must use https outside loopback")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise PaymentGatewayConfigError(
            f"{label} must not contain credentials, query parameters, or fragments"
        )
    return cleaned


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse unexpected upstream HTTP redirects on server-to-server gateway calls."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ARG002
        raise urllib.error.HTTPError(
            req.full_url, code, "unexpected gateway redirect", headers, fp
        )


def _default_json_urlopen(request: urllib.request.Request, timeout: float) -> Any:
    opener = urllib.request.build_opener(_NoRedirectHandler)
    return opener.open(request, timeout=timeout)


def _post_json(
    url: str,
    payload: dict[str, Any],
    *,
    timeout: float,
    opener: Callable[..., Any],
    secrets_to_hide: list[str | None],
) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "GamasWebPayment/1.0",
        },
    )
    try:
        with opener(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200) or 200)
            raw = response.read(262_144)
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        try:
            raw = exc.read(262_144) if exc.fp is not None else b""
        except Exception:  # noqa: BLE001
            raw = b""
        if status >= 500 or status == 429:
            raise PaymentGatewayError(
                "gateway_unavailable",
                _scrub(f"gateway HTTP {status}", secrets_to_hide),
                transient=True,
                provider_code=f"http_{status}",
            ) from exc
        if raw:
            try:
                parsed_err = json.loads(raw.decode("utf-8", "replace"))
                if isinstance(parsed_err, dict):
                    return status, parsed_err
            except ValueError:
                pass
        raise PaymentGatewayError(
            "gateway_rejected",
            _scrub(f"gateway HTTP {status}", secrets_to_hide),
            transient=False,
            provider_code=f"http_{status}",
        ) from exc
    except Exception as exc:  # noqa: BLE001 - socket timeout, DNS, TLS, reset
        raise PaymentGatewayError(
            "gateway_timeout",
            _scrub(str(exc), secrets_to_hide),
            transient=True,
        ) from exc

    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PaymentGatewayError(
            "gateway_invalid_response",
            "gateway returned non-JSON payload",
            transient=True,
        ) from exc
    if not isinstance(parsed, dict):
        raise PaymentGatewayError(
            "gateway_invalid_response",
            "gateway JSON root must be an object",
            transient=True,
        )
    return status, parsed


# -------------------------------------------------------------------- ZarinPal
_ZARINPAL_MERCHANT_RE = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
_ZARINPAL_AUTHORITY_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class ZarinpalPaymentGateway:
    """Official ZarinPal REST API v4 payment gateway adapter.

    Production endpoints:
      * Request: ``https://payment.zarinpal.com/pg/v4/payment/request.json``
      * Verify:  ``https://payment.zarinpal.com/pg/v4/payment/verify.json``
      * StartPay: ``https://payment.zarinpal.com/pg/StartPay/{authority}``
    Sandbox endpoints (``sandbox=True``, refused in production):
      * Request: ``https://sandbox.zarinpal.com/pg/v4/payment/request.json``
      * Verify:  ``https://sandbox.zarinpal.com/pg/v4/payment/verify.json``
      * StartPay: ``https://sandbox.zarinpal.com/pg/StartPay/{authority}``
    """

    PROD_API_BASE = "https://payment.zarinpal.com"
    SANDBOX_API_BASE = "https://sandbox.zarinpal.com"

    def __init__(
        self,
        *,
        merchant_id: str,
        sandbox: bool = False,
        api_base_url: str | None = None,
        startpay_base_url: str | None = None,
        timeout: float = 15.0,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        merchant = str(merchant_id or "").strip()
        if not _ZARINPAL_MERCHANT_RE.fullmatch(merchant):
            raise PaymentGatewayConfigError(
                "ZARINPAL_MERCHANT_ID must be a 36-character UUID"
            )
        if not 1.0 <= float(timeout) <= 60.0:
            raise PaymentGatewayConfigError(
                "GAMAS_PAYMENT_TIMEOUT_SECONDS must be in 1..60"
            )
        default_base = self.SANDBOX_API_BASE if sandbox else self.PROD_API_BASE
        self.merchant_id = merchant
        self._sandbox = bool(sandbox)
        self.api_base_url = _validate_endpoint_url(
            api_base_url or default_base, label="ZARINPAL_API_BASE_URL"
        )
        self.startpay_base_url = _validate_endpoint_url(
            startpay_base_url or f"{self.api_base_url}/pg/StartPay",
            label="ZARINPAL_STARTPAY_BASE_URL",
        )
        self.timeout = float(timeout)
        self._opener = opener or _default_json_urlopen

    @property
    def slug(self) -> str:
        return "zarinpal_sandbox" if self._sandbox else "zarinpal"

    @property
    def is_sandbox(self) -> bool:
        return self._sandbox

    @staticmethod
    def _extract_error(payload: dict[str, Any]) -> tuple[int | None, str]:
        errors = payload.get("errors")
        if isinstance(errors, dict):
            code = errors.get("code")
            msg = str(errors.get("message") or "")
            try:
                return (int(code) if code is not None else None), msg
            except (TypeError, ValueError):
                return None, msg
        if isinstance(errors, list) and errors:
            first = errors[0]
            if isinstance(first, dict):
                code = first.get("code")
                msg = str(first.get("message") or "")
                try:
                    return (int(code) if code is not None else None), msg
                except (TypeError, ValueError):
                    return None, msg
        return None, str(payload.get("message") or "")

    def request_payment(
        self,
        *,
        order_id: int,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str | None = None,
        email: str | None = None,
    ) -> GatewaySession:
        if not isinstance(amount_rial, int) or isinstance(amount_rial, bool) or amount_rial < 10_000:
            raise PaymentGatewayError(
                "invalid_amount", "amount_rial must be an integer >= 10000"
            )
        metadata: dict[str, str] = {"order_id": str(order_id)}
        if mobile:
            metadata["mobile"] = str(mobile)[:20]
        if email:
            metadata["email"] = str(email)[:120]
        payload: dict[str, Any] = {
            "merchant_id": self.merchant_id,
            "amount": int(amount_rial),
            "currency": "IRR",
            "callback_url": str(callback_url),
            "description": str(description)[:255],
            "metadata": metadata,
        }
        _, resp = _post_json(
            f"{self.api_base_url}/pg/v4/payment/request.json",
            payload,
            timeout=self.timeout,
            opener=self._opener,
            secrets_to_hide=[self.merchant_id],
        )
        data = resp.get("data")
        if isinstance(data, dict) and data.get("code") == 100:
            authority = str(data.get("authority") or "").strip()
            if not _ZARINPAL_AUTHORITY_RE.fullmatch(authority):
                raise PaymentGatewayError(
                    "gateway_invalid_response",
                    "ZarinPal returned an invalid authority format",
                    transient=True,
                )
            fee_raw = data.get("fee")
            fee_rial = int(fee_raw) if isinstance(fee_raw, int) and not isinstance(fee_raw, bool) else None
            return GatewaySession(
                provider=self.slug,
                authority=authority,
                redirect_url=f"{self.startpay_base_url}/{authority}",
                amount_rial=int(amount_rial),
                currency="IRR",
                fee_rial=fee_rial,
            )
        err_code, err_msg = self._extract_error(resp)
        raise PaymentGatewayError(
            "gateway_rejected",
            _scrub(err_msg or "ZarinPal payment request rejected", [self.merchant_id]),
            transient=err_code == -52,
            provider_code=f"zarinpal_{err_code}" if err_code is not None else "zarinpal_error",
        )

    def parse_callback(self, params: dict[str, str]) -> CallbackData:
        authority = str(params.get("Authority") or params.get("authority") or "").strip()
        status = str(params.get("Status") or params.get("status") or "").strip().upper()
        if not authority or not _ZARINPAL_AUTHORITY_RE.fullmatch(authority):
            raise PaymentGatewayError("invalid_callback", "missing or invalid Authority")
        if status not in {"OK", "NOK"}:
            raise PaymentGatewayError("invalid_callback", "missing or invalid Status")
        return CallbackData(
            authority=authority,
            claimed_ok=(status == "OK"),
            cancelled=(status == "NOK"),
            raw_status=status,
        )

    def verify_payment(
        self,
        *,
        order_id: int,
        authority: str,
        expected_amount_rial: int,
    ) -> GatewayVerification:
        del order_id  # ZarinPal verify binds (merchant_id, authority, amount)
        clean_auth = str(authority or "").strip()
        if not _ZARINPAL_AUTHORITY_RE.fullmatch(clean_auth):
            raise PaymentGatewayError("invalid_callback", "invalid authority")
        if not isinstance(expected_amount_rial, int) or expected_amount_rial < 10_000:
            raise PaymentGatewayError("invalid_amount", "invalid expected_amount_rial")
        payload = {
            "merchant_id": self.merchant_id,
            "amount": int(expected_amount_rial),
            "authority": clean_auth,
        }
        try:
            _, resp = _post_json(
                f"{self.api_base_url}/pg/v4/payment/verify.json",
                payload,
                timeout=self.timeout,
                opener=self._opener,
                secrets_to_hide=[self.merchant_id],
            )
        except PaymentGatewayError as exc:
            if exc.transient:
                return GatewayVerification(
                    outcome=VERIFIED_TRANSIENT_ERROR,
                    provider=self.slug,
                    authority=clean_auth,
                    provider_code=exc.provider_code or exc.code,
                    detail=str(exc),
                )
            raise

        data = resp.get("data")
        if isinstance(data, dict) and data.get("code") in {100, 101}:
            code = int(data["code"])
            raw_ref = data.get("ref_id")
            ref_id = str(raw_ref).strip() if raw_ref is not None and str(raw_ref).strip() else None
            if ref_id is None:
                return GatewayVerification(
                    outcome=VERIFIED_TRANSIENT_ERROR,
                    provider=self.slug,
                    authority=clean_auth,
                    provider_code=f"zarinpal_{code}_missing_ref",
                    detail="ZarinPal verify succeeded without ref_id",
                )
            card_pan = str(data.get("card_pan") or "").strip() or None
            card_hash = str(data.get("card_hash") or "").strip() or None
            fee_raw = data.get("fee")
            fee_rial = int(fee_raw) if isinstance(fee_raw, int) and not isinstance(fee_raw, bool) else None
            return GatewayVerification(
                outcome=VERIFIED_PAID if code == 100 else VERIFIED_ALREADY,
                provider=self.slug,
                authority=clean_auth,
                ref_id=ref_id,
                card_pan=card_pan,
                card_hash=card_hash,
                fee_rial=fee_rial,
                verified_amount_rial=int(expected_amount_rial),
                provider_code=str(code),
            )

        err_code, err_msg = self._extract_error(resp)
        clean_msg = _scrub(err_msg or "ZarinPal verification failed", [self.merchant_id])
        # Official ZarinPal v4 error codes:
        # -50: Session amount does not match paid amount (amount manipulation!)
        # -52: Unexpected upstream error (undecided / transient)
        # -51, -53, -54, -55: Unpaid / wrong merchant / invalid authority
        if err_code == -50:
            outcome = VERIFIED_AMOUNT_MISMATCH
        elif err_code == -52:
            outcome = VERIFIED_TRANSIENT_ERROR
        else:
            outcome = VERIFIED_FAILED
        return GatewayVerification(
            outcome=outcome,
            provider=self.slug,
            authority=clean_auth,
            provider_code=str(err_code) if err_code is not None else "error",
            detail=clean_msg,
        )


# ----------------------------------------------------------------------- Zibal
_ZIBAL_TRACK_ID_RE = re.compile(r"^\d{4,24}$")


class ZibalPaymentGateway:
    """Official Zibal IPG REST API v1 adapter.

    Endpoints:
      * Request: ``https://gateway.zibal.ir/v1/request``
      * Verify:  ``https://gateway.zibal.ir/v1/verify``
      * Inquiry: ``https://gateway.zibal.ir/v1/inquiry``
      * Start:   ``https://gateway.zibal.ir/start/{trackId}``
    Note: ``merchant="zibal"`` is Zibal's documented test merchant and is
    strictly refused when ``GAMAS_ENV=production``.
    """

    DEFAULT_BASE_URL = "https://gateway.zibal.ir"

    def __init__(
        self,
        *,
        merchant: str,
        base_url: str | None = None,
        timeout: float = 15.0,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        clean_merchant = str(merchant or "").strip()
        if len(clean_merchant) < 4 or len(clean_merchant) > 64:
            raise PaymentGatewayConfigError(
                "ZIBAL_MERCHANT must be between 4 and 64 characters"
            )
        if not 1.0 <= float(timeout) <= 60.0:
            raise PaymentGatewayConfigError(
                "GAMAS_PAYMENT_TIMEOUT_SECONDS must be in 1..60"
            )
        self.merchant = clean_merchant
        self._sandbox = clean_merchant.lower() == "zibal"
        self.base_url = _validate_endpoint_url(
            base_url or self.DEFAULT_BASE_URL, label="ZIBAL_BASE_URL"
        )
        self.timeout = float(timeout)
        self._opener = opener or _default_json_urlopen

    @property
    def slug(self) -> str:
        return "zibal_sandbox" if self._sandbox else "zibal"

    @property
    def is_sandbox(self) -> bool:
        return self._sandbox

    def request_payment(
        self,
        *,
        order_id: int,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str | None = None,
        email: str | None = None,
    ) -> GatewaySession:
        del email
        if not isinstance(amount_rial, int) or isinstance(amount_rial, bool) or amount_rial < 1_000:
            raise PaymentGatewayError(
                "invalid_amount", "amount_rial must be an integer >= 1000"
            )
        payload: dict[str, Any] = {
            "merchant": self.merchant,
            "amount": int(amount_rial),
            "callbackUrl": str(callback_url),
            "description": str(description)[:255],
            "orderId": str(order_id),
        }
        if mobile:
            payload["mobile"] = str(mobile)[:20]
        _, resp = _post_json(
            f"{self.base_url}/v1/request",
            payload,
            timeout=self.timeout,
            opener=self._opener,
            secrets_to_hide=[self.merchant],
        )
        result_code = resp.get("result")
        track_id = str(resp.get("trackId") or "").strip()
        if result_code == 100 and _ZIBAL_TRACK_ID_RE.fullmatch(track_id):
            return GatewaySession(
                provider=self.slug,
                authority=track_id,
                redirect_url=f"{self.base_url}/start/{track_id}",
                amount_rial=int(amount_rial),
                currency="IRR",
            )
        raise PaymentGatewayError(
            "gateway_rejected",
            _scrub(str(resp.get("message") or "Zibal request rejected"), [self.merchant]),
            transient=False,
            provider_code=f"zibal_{result_code}",
        )

    def parse_callback(self, params: dict[str, str]) -> CallbackData:
        track_id = str(params.get("trackId") or params.get("authority") or "").strip()
        success = str(params.get("success") or "").strip()
        status = str(params.get("status") or "").strip()
        order_id = str(params.get("orderId") or "").strip() or None
        if not track_id or not _ZIBAL_TRACK_ID_RE.fullmatch(track_id):
            raise PaymentGatewayError("invalid_callback", "missing or invalid trackId")
        if success not in {"0", "1"}:
            raise PaymentGatewayError("invalid_callback", "missing or invalid success flag")
        return CallbackData(
            authority=track_id,
            claimed_ok=(success == "1"),
            cancelled=(status == "3" or success == "0"),
            raw_status=status or ("OK" if success == "1" else "NOK"),
            order_id=order_id,
        )

    def verify_payment(
        self,
        *,
        order_id: int,
        authority: str,
        expected_amount_rial: int,
    ) -> GatewayVerification:
        clean_track = str(authority or "").strip()
        if not _ZIBAL_TRACK_ID_RE.fullmatch(clean_track):
            raise PaymentGatewayError("invalid_callback", "invalid trackId")
        try:
            _, resp = _post_json(
                f"{self.base_url}/v1/verify",
                {"merchant": self.merchant, "trackId": int(clean_track)},
                timeout=self.timeout,
                opener=self._opener,
                secrets_to_hide=[self.merchant],
            )
        except PaymentGatewayError as exc:
            if exc.transient:
                return GatewayVerification(
                    outcome=VERIFIED_TRANSIENT_ERROR,
                    provider=self.slug,
                    authority=clean_track,
                    provider_code=exc.provider_code or exc.code,
                    detail=str(exc),
                )
            raise

        result_code = resp.get("result")
        already = False
        if result_code == 201:
            # Zibal 201 means previously verified; /v1/verify omits amount/refNumber
            # on 201, so reconcile via /v1/inquiry before accepting.
            already = True
            try:
                _, resp = _post_json(
                    f"{self.base_url}/v1/inquiry",
                    {"merchant": self.merchant, "trackId": int(clean_track)},
                    timeout=self.timeout,
                    opener=self._opener,
                    secrets_to_hide=[self.merchant],
                )
            except PaymentGatewayError as exc:
                return GatewayVerification(
                    outcome=VERIFIED_TRANSIENT_ERROR,
                    provider=self.slug,
                    authority=clean_track,
                    provider_code="201_inquiry_failed",
                    detail=str(exc),
                )
            result_code = resp.get("result")

        if result_code == 100 and resp.get("status") == 1:
            paid_amount = resp.get("amount")
            if not isinstance(paid_amount, int) or isinstance(paid_amount, bool):
                return GatewayVerification(
                    outcome=VERIFIED_AMOUNT_MISMATCH,
                    provider=self.slug,
                    authority=clean_track,
                    provider_code="missing_amount",
                    detail="Zibal verification omitted amount",
                )
            if int(paid_amount) != int(expected_amount_rial):
                return GatewayVerification(
                    outcome=VERIFIED_AMOUNT_MISMATCH,
                    provider=self.slug,
                    authority=clean_track,
                    verified_amount_rial=int(paid_amount),
                    provider_code="amount_mismatch",
                    detail="Zibal paid amount does not match order amount_rial",
                )
            returned_order = str(resp.get("orderId") or "").strip()
            if not returned_order or returned_order != str(order_id):
                return GatewayVerification(
                    outcome=VERIFIED_FAILED,
                    provider=self.slug,
                    authority=clean_track,
                    provider_code="order_mismatch",
                    detail="Zibal orderId missing or does not match local payment_id",
                )
            raw_ref = resp.get("refNumber")
            ref_id = str(raw_ref).strip() if raw_ref is not None else ""
            if not ref_id:
                return GatewayVerification(
                    outcome=VERIFIED_TRANSIENT_ERROR,
                    provider=self.slug,
                    authority=clean_track,
                    provider_code="missing_ref_number",
                    detail="Zibal verification omitted refNumber",
                )
            return GatewayVerification(
                outcome=VERIFIED_ALREADY if already else VERIFIED_PAID,
                provider=self.slug,
                authority=clean_track,
                ref_id=ref_id,
                card_pan=str(resp.get("cardNumber") or "").strip() or None,
                verified_amount_rial=int(paid_amount),
                provider_code="201" if already else "100",
            )

        status_code = resp.get("status")
        outcome = VERIFIED_CANCELLED if status_code == 3 else VERIFIED_FAILED
        return GatewayVerification(
            outcome=outcome,
            provider=self.slug,
            authority=clean_track,
            provider_code=f"{result_code}:{status_code}",
            detail=_scrub(str(resp.get("message") or "Zibal verification failed"), [self.merchant]),
        )


# --------------------------------------------------- Isolated Local Test Adapter
@dataclass
class _MockEntry:
    order_id: int
    amount_rial: int
    callback_url: str
    state: str = "paid"  # 'paid' | 'verified' | 'failed' | 'cancelled' | 'amount_mismatch' | 'timeout'
    ref_id: str = ""


class SandboxMockPaymentGateway:
    """Explicitly isolated non-production gateway adapter for local/automated testing.

    Follows ZarinPal's callback query convention (``Authority=...&Status=OK``)
    and redirects back to the application's callback URL so local browser and
    integration tests can exercise the full checkout -> redirect -> server-side
    verification -> atomic ledger settlement flow without live bank credentials.
    Refused whenever ``GAMAS_ENV=production``.
    """

    def __init__(self, *, default_outcome: str = "paid") -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, _MockEntry] = {}
        self.default_outcome = default_outcome

    @property
    def slug(self) -> str:
        return "sandbox_mock"

    @property
    def is_sandbox(self) -> bool:
        return True

    def set_session_outcome(self, authority: str, outcome: str) -> None:
        """Control the verification result of one session in automated tests."""
        with self._lock:
            if authority in self._sessions:
                self._sessions[authority].state = outcome

    def redirect_url_for(self, authority: str) -> str | None:
        with self._lock:
            entry = self._sessions.get(authority)
            if entry is None:
                return None
            sep = "&" if "?" in entry.callback_url else "?"
            status_flag = "NOK" if entry.state == "cancelled" else "OK"
            return f"{entry.callback_url}{sep}{urlencode({'Authority': authority, 'Status': status_flag})}"

    def request_payment(
        self,
        *,
        order_id: int,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str | None = None,
        email: str | None = None,
    ) -> GatewaySession:
        del description, mobile, email
        if not isinstance(amount_rial, int) or isinstance(amount_rial, bool) or amount_rial <= 0:
            raise PaymentGatewayError("invalid_amount", "amount_rial must be positive")
        authority = f"MOCK{order_id:08d}{secrets.token_hex(8).upper()}"
        ref_id = f"99{order_id:06d}{secrets.randbelow(9000) + 1000}"
        with self._lock:
            self._sessions[authority] = _MockEntry(
                order_id=int(order_id),
                amount_rial=int(amount_rial),
                callback_url=str(callback_url),
                state=self.default_outcome,
                ref_id=ref_id,
            )
        sep = "&" if "?" in callback_url else "?"
        status_flag = "NOK" if self.default_outcome == "cancelled" else "OK"
        redirect_url = f"{callback_url}{sep}{urlencode({'Authority': authority, 'Status': status_flag})}"
        return GatewaySession(
            provider=self.slug,
            authority=authority,
            redirect_url=redirect_url,
            amount_rial=int(amount_rial),
            currency="IRR",
            fee_rial=0,
        )

    def parse_callback(self, params: dict[str, str]) -> CallbackData:
        authority = str(params.get("Authority") or params.get("authority") or "").strip()
        status = str(params.get("Status") or params.get("status") or "").strip().upper()
        if not authority or not _ZARINPAL_AUTHORITY_RE.fullmatch(authority):
            raise PaymentGatewayError("invalid_callback", "missing or invalid Authority")
        if status not in {"OK", "NOK"}:
            raise PaymentGatewayError("invalid_callback", "missing or invalid Status")
        return CallbackData(
            authority=authority,
            claimed_ok=(status == "OK"),
            cancelled=(status == "NOK"),
            raw_status=status,
        )

    def verify_payment(
        self,
        *,
        order_id: int,
        authority: str,
        expected_amount_rial: int,
    ) -> GatewayVerification:
        with self._lock:
            entry = self._sessions.get(authority)
            if entry is None:
                return GatewayVerification(
                    outcome=VERIFIED_FAILED,
                    provider=self.slug,
                    authority=authority,
                    provider_code="-54",
                    detail="unknown mock authority",
                )
            if entry.order_id != int(order_id):
                return GatewayVerification(
                    outcome=VERIFIED_FAILED,
                    provider=self.slug,
                    authority=authority,
                    provider_code="order_mismatch",
                    detail="authority belongs to another order",
                )
            if entry.state == "timeout":
                return GatewayVerification(
                    outcome=VERIFIED_TRANSIENT_ERROR,
                    provider=self.slug,
                    authority=authority,
                    provider_code="timeout",
                    detail="simulated gateway timeout",
                )
            if entry.state == "cancelled":
                return GatewayVerification(
                    outcome=VERIFIED_CANCELLED,
                    provider=self.slug,
                    authority=authority,
                    provider_code="-51",
                    detail="payment cancelled by user",
                )
            if entry.state == "failed":
                return GatewayVerification(
                    outcome=VERIFIED_FAILED,
                    provider=self.slug,
                    authority=authority,
                    provider_code="-51",
                    detail="payment failed at gateway",
                )
            if entry.state == "amount_mismatch" or entry.amount_rial != int(expected_amount_rial):
                return GatewayVerification(
                    outcome=VERIFIED_AMOUNT_MISMATCH,
                    provider=self.slug,
                    authority=authority,
                    verified_amount_rial=entry.amount_rial,
                    provider_code="-50",
                    detail="amount mismatch",
                )
            already = entry.state == "verified"
            entry.state = "verified"
            return GatewayVerification(
                outcome=VERIFIED_ALREADY if already else VERIFIED_PAID,
                provider=self.slug,
                authority=authority,
                ref_id=entry.ref_id,
                card_pan="603799******0000",
                fee_rial=0,
                verified_amount_rial=entry.amount_rial,
                provider_code="101" if already else "100",
            )


# ----------------------------------------------------------- env configuration
def _env_str(name: str) -> str:
    return os.environ.get(name, "").strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = _env_str(name).lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise PaymentGatewayConfigError(
        f"{name} must be one of 1/0, true/false, yes/no, on/off"
    )


def _env_float(name: str, default: float, low: float, high: float) -> float:
    raw = _env_str(name)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise PaymentGatewayConfigError(f"{name} must be a number") from exc
    if not low <= value <= high:
        raise PaymentGatewayConfigError(f"{name} must be in {low}..{high}")
    return value


def _production_mode() -> bool:
    return _env_str("GAMAS_ENV").lower() in {"production", "prod"}


def payment_callback_base_url() -> str | None:
    """Validated public origin for payment callbacks, or ``None`` for request origin."""
    raw = _env_str("GAMAS_PAYMENT_CALLBACK_BASE_URL")
    if not raw:
        return None
    cleaned = _validate_endpoint_url(raw, label="GAMAS_PAYMENT_CALLBACK_BASE_URL")
    if _production_mode() and not cleaned.lower().startswith("https://"):
        raise PaymentGatewayConfigError(
            "GAMAS_PAYMENT_CALLBACK_BASE_URL must use https when GAMAS_ENV=production"
        )
    return cleaned


def payment_gateway_from_env() -> PaymentGateway | None:
    """Build the configured online payment gateway, or ``None`` when disabled.

    ``GAMAS_PAYMENT_PROVIDER`` selects ``auto``, ``disabled``, ``zarinpal``,
    ``zibal``, or ``sandbox_mock``.
    * ``auto`` (default): selects ``zarinpal`` if ``ZARINPAL_MERCHANT_ID`` is
      set, else ``zibal`` if ``ZIBAL_MERCHANT`` is set, else ``None``.
    * Invalid configuration fails fast with :class:`PaymentGatewayConfigError`.
    * Any sandbox/mock configuration is strictly refused when
      ``GAMAS_ENV=production``.
    """
    # Validate GAMAS_PAYMENT_CALLBACK_BASE_URL eagerly at startup too.
    payment_callback_base_url()
    provider = (_env_str("GAMAS_PAYMENT_PROVIDER") or "auto").lower()
    if provider not in {"auto", "disabled", "zarinpal", "zibal", "sandbox_mock"}:
        raise PaymentGatewayConfigError(
            "GAMAS_PAYMENT_PROVIDER must be one of auto, disabled, zarinpal, zibal, sandbox_mock"
        )
    if provider == "disabled":
        return None
    timeout = _env_float("GAMAS_PAYMENT_TIMEOUT_SECONDS", 15.0, 1.0, 60.0)
    prod = _production_mode()

    if provider == "auto":
        if _env_str("ZARINPAL_MERCHANT_ID"):
            provider = "zarinpal"
        elif _env_str("ZIBAL_MERCHANT"):
            provider = "zibal"
        else:
            return None

    if provider == "sandbox_mock":
        if prod:
            raise PaymentGatewayConfigError(
                "GAMAS_PAYMENT_PROVIDER=sandbox_mock is refused when GAMAS_ENV=production; "
                "configure zarinpal or zibal with live merchant credentials"
            )
        return SandboxMockPaymentGateway()

    if prod and payment_callback_base_url() is None:
        raise PaymentGatewayConfigError(
            "GAMAS_PAYMENT_CALLBACK_BASE_URL is required when GAMAS_ENV=production"
        )

    if provider == "zarinpal":
        merchant_id = _env_str("ZARINPAL_MERCHANT_ID")
        if not merchant_id:
            raise PaymentGatewayConfigError(
                "ZARINPAL_MERCHANT_ID is required when GAMAS_PAYMENT_PROVIDER=zarinpal"
            )
        sandbox = _env_bool("ZARINPAL_SANDBOX", False)
        if sandbox and prod:
            raise PaymentGatewayConfigError(
                "ZARINPAL_SANDBOX=true is refused when GAMAS_ENV=production"
            )
        return ZarinpalPaymentGateway(
            merchant_id=merchant_id,
            sandbox=sandbox,
            api_base_url=_env_str("ZARINPAL_API_BASE_URL") or None,
            startpay_base_url=_env_str("ZARINPAL_STARTPAY_BASE_URL") or None,
            timeout=timeout,
        )

    merchant = _env_str("ZIBAL_MERCHANT")
    if not merchant:
        raise PaymentGatewayConfigError(
            "ZIBAL_MERCHANT is required when GAMAS_PAYMENT_PROVIDER=zibal"
        )
    if merchant.lower() == "zibal" and prod:
        raise PaymentGatewayConfigError(
            "ZIBAL_MERCHANT=zibal (test merchant) is refused when GAMAS_ENV=production"
        )
    return ZibalPaymentGateway(
        merchant=merchant,
        base_url=_env_str("ZIBAL_BASE_URL") or None,
        timeout=timeout,
    )
