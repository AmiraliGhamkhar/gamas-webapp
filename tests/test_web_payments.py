"""Comprehensive backend & security tests for Web Payments and Wallet Integration.

Covers:
1. Official ZarinPal v4 & Zibal v1 gateway adapter request/verify/inquiry wire
   protocols against a real local HTTP server, plus credential scrubbing and
   GAMAS_ENV=production sandbox/mock blocking.
2. Authoritative server-side pricing & rejection of client-supplied prices,
   amounts, hours, or credits.
3. Forged callbacks (fake Status=OK without gateway settlement, forged tokens,
   swapped Authority across orders, mismatched orderId).
4. Duplicate callbacks & replay attacks (sequential and concurrent callback
   invocations, code 100 vs 101 / Zibal 201, exactly-once ledger credit &
   referral reward).
5. Amount manipulation detection (ZarinPal -50 and Zibal paid-amount mismatch).
6. Unauthorized & cross-user payment access (cookie + CSRF enforcement, user A
   cannot view, cancel, or verify user B's payment).
7. Gateway timeout / transient failure (`verification_failed` state) and
   delayed callback / manual inquiry recovery (`POST /api/v1/me/payments/{id}/verify`).
8. Order expiration, cancellation, idempotent order creation, and SQLite
   trigger enforcement against invalid state transitions or financial mutations
   while preserving the existing manual receipt payment flow.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

from gamas.billing import PACK_1000_CODE, PACK_10000_CODE
from gamas.db import Database
from gamas.payment_gateway import (
    PaymentGatewayConfigError,
    SandboxMockPaymentGateway,
    VERIFIED_ALREADY,
    VERIFIED_AMOUNT_MISMATCH,
    VERIFIED_PAID,
    VERIFIED_TRANSIENT_ERROR,
    ZarinpalPaymentGateway,
    ZibalPaymentGateway,
    payment_gateway_from_env,
)
from gamas.webapp_api import make_wsgi_app
from tests.support import make_settings

SESSION_COOKIE = "gamas_session"
CSRF_COOKIE = "gamas_csrf"
TEST_MERCHANT_UUID = "1344b5d4-0048-11e8-94db-005056a205be"



#: The two real credit packs plus two test-only packs, so the lifecycle tests
#: can open distinct orders. Prices are test values (the owner configures the
#: real ones); amounts are in credits (1 credit = 6 ledger seconds).
PLAN_6_CODE = PACK_1000_CODE
PLAN_20_CODE = PACK_10000_CODE
PLAN_3_CODE = "test_pack_500"
PLAN_10_CODE = "test_pack_2000"
TEST_PLANS = (
    # code, credits, original price, sale price
    (PLAN_6_CODE, 1_000, 200_000, 99_000),
    (PLAN_20_CODE, 10_000, 360_000, 179_000),
    (PLAN_3_CODE, 500, 160_000, 79_000),
    (PLAN_10_CODE, 2_000, 220_000, 109_000),
)

class _FakeGatewayState:
    """Programmable local HTTP double speaking ZarinPal v4 and Zibal v1 JSON."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: list[tuple[str, dict]] = []
        self.zarinpal_next_authority = "A00000000000000000000000000000000101"
        self.zarinpal_verify_mode = "ok"  # ok | mismatch | failed | timeout_502 | upstream_52
        self.zarinpal_verified_authorities: set[str] = set()
        self.zarinpal_request_fail = False

        self.zibal_next_track = 9988776655
        self.zibal_verify_mode = "ok"  # ok | mismatch | order_mismatch | cancel | already_201
        self.zibal_paid_amount_rial = 0
        self.zibal_order_id = ""
        self.zibal_verified_tracks: set[int] = set()


class _FakeGatewayHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        del format, args

    def do_POST(self) -> None:  # noqa: N802
        state: _FakeGatewayState = self.server.gw_state  # type: ignore[attr-defined]
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        with state.lock:
            state.requests.append((self.path, body))

            if self.path == "/pg/v4/payment/request.json":
                if state.zarinpal_request_fail:
                    self._json(400, {"data": [], "errors": {"code": -10, "message": f"bad merchant {body.get('merchant_id')}"}})
                    return
                auth = state.zarinpal_next_authority
                self._json(
                    200,
                    {
                        "data": {
                            "code": 100,
                            "message": "Success",
                            "authority": auth,
                            "fee_type": "Merchant",
                            "fee": 5000,
                        },
                        "errors": [],
                    },
                )
                return

            if self.path == "/pg/v4/payment/verify.json":
                auth = str(body.get("authority") or "")
                mode = state.zarinpal_verify_mode
                if mode == "timeout_502":
                    self._json(502, {"error": "bad gateway"})
                    return
                if mode == "upstream_52":
                    self._json(200, {"data": [], "errors": {"code": -52, "message": "Oops"}})
                    return
                if mode == "mismatch":
                    self._json(200, {"data": [], "errors": {"code": -50, "message": "Session amounts not same"}})
                    return
                if mode == "failed":
                    self._json(200, {"data": [], "errors": {"code": -51, "message": "Session is not active paid try"}})
                    return
                already = auth in state.zarinpal_verified_authorities
                state.zarinpal_verified_authorities.add(auth)
                self._json(
                    200,
                    {
                        "data": {
                            "code": 101 if already else 100,
                            "message": "Verified",
                            "card_hash": "HASH123",
                            "card_pan": "502229******5995",
                            "ref_id": 777888999,
                            "fee_type": "Merchant",
                            "fee": 5000,
                        },
                        "errors": [],
                    },
                )
                return

            if self.path == "/v1/request":
                track = state.zibal_next_track
                state.zibal_next_track += 1
                state.zibal_paid_amount_rial = int(body["amount"])
                state.zibal_order_id = str(body.get("orderId") or "")
                self._json(200, {"trackId": track, "result": 100, "message": "success"})
                return

            if self.path == "/v1/verify":
                track = int(body["trackId"])
                mode = state.zibal_verify_mode
                if mode == "already_201" or track in state.zibal_verified_tracks:
                    self._json(200, {"result": 201, "message": "previously verified"})
                    return
                if mode == "cancel":
                    self._json(200, {"result": 202, "status": 3, "message": "cancelled"})
                    return
                state.zibal_verified_tracks.add(track)
                reported_amount = (
                    state.zibal_paid_amount_rial - 10_000
                    if mode == "mismatch"
                    else state.zibal_paid_amount_rial
                )
                reported_order = (
                    "999999" if mode == "order_mismatch" else state.zibal_order_id
                )
                self._json(
                    200,
                    {
                        "result": 100,
                        "status": 1,
                        "amount": reported_amount,
                        "refNumber": 44556677,
                        "cardNumber": "621986******1111",
                        "orderId": reported_order,
                        "paidAt": "2026-12-06T12:00:00",
                        "message": "success",
                    },
                )
                return

            if self.path == "/v1/inquiry":
                self._json(
                    200,
                    {
                        "result": 100,
                        "status": 1,
                        "amount": state.zibal_paid_amount_rial,
                        "refNumber": 44556677,
                        "cardNumber": "621986******1111",
                        "orderId": state.zibal_order_id,
                        "message": "success",
                    },
                )
                return

        self._json(404, {"error": "unknown endpoint"})

    def _json(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)


class _WsgiResp:
    def __init__(self, status: str, headers: list[tuple[str, str]], body: bytes) -> None:
        self.status = status
        self.headers = headers
        self.body = body

    @property
    def code(self) -> int:
        return int(self.status.split(" ", 1)[0])

    @property
    def json(self) -> dict:
        return json.loads(self.body.decode("utf-8")) if self.body else {}

    def header(self, name: str) -> str | None:
        target = name.lower()
        for k, v in self.headers:
            if k.lower() == target:
                return v
        return None

    def cookies(self) -> SimpleCookie:
        jar = SimpleCookie()
        for name, value in self.headers:
            if name.lower() == "set-cookie":
                jar.load(value)
        return jar


def _wsgi_call(
    app,
    method: str,
    path: str,
    *,
    body: dict | None = None,
    cookies: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> _WsgiResp:
    captured: list[tuple[str, list[tuple[str, str]]]] = []

    def start_response(status, response_headers, _exc=None):
        captured.append((status, list(response_headers)))

    raw = json.dumps(body).encode("utf-8") if body is not None else b""
    path_only, _, query = path.partition("?")
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path_only,
        "QUERY_STRING": query,
        "SERVER_NAME": "gamas.example",
        "SERVER_PORT": "443",
        "HTTP_HOST": "gamas.example",
        "wsgi.url_scheme": "https",
        "CONTENT_LENGTH": str(len(raw)),
        "wsgi.input": io.BytesIO(raw),
    }
    if cookies:
        environ["HTTP_COOKIE"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    for k, v in (headers or {}).items():
        environ[f"HTTP_{k.upper().replace('-', '_')}"] = v
    chunks = b"".join(app(environ, start_response))
    status, resp_headers = captured[0]
    return _WsgiResp(status, resp_headers, chunks)


class PaymentGatewayAdapterTests(unittest.TestCase):
    """Protocol & config tests against real local HTTP sockets."""

    def setUp(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeGatewayHandler)
        self.server.gw_state = _FakeGatewayState()  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address
        self.base_url = f"http://{host}:{port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_zarinpal_v4_request_verify_and_idempotent_101(self) -> None:
        gw = ZarinpalPaymentGateway(
            merchant_id=TEST_MERCHANT_UUID,
            api_base_url=self.base_url,
            startpay_base_url=f"{self.base_url}/pg/StartPay",
        )
        session = gw.request_payment(
            order_id=42,
            amount_rial=690_000,
            callback_url="https://gamas.example/api/v1/payments/callback?token=t1",
            description="خرید بسته ۵ ساعته",
            email="student@example.com",
        )
        self.assertEqual(session.provider, "zarinpal")
        self.assertEqual(session.amount_rial, 690_000)
        self.assertTrue(session.redirect_url.endswith(f"/pg/StartPay/{session.authority}"))

        # Verify request wire format sent currency="IRR" and integer Rials
        req_path, req_body = self.server.gw_state.requests[0]  # type: ignore[attr-defined]
        self.assertEqual(req_path, "/pg/v4/payment/request.json")
        self.assertEqual(req_body["currency"], "IRR")
        self.assertEqual(req_body["amount"], 690_000)
        self.assertEqual(req_body["metadata"]["order_id"], "42")

        # First verify -> code 100 (VERIFIED_PAID)
        v1 = gw.verify_payment(
            order_id=42, authority=session.authority, expected_amount_rial=690_000
        )
        self.assertEqual(v1.outcome, VERIFIED_PAID)
        self.assertEqual(v1.ref_id, "777888999")
        self.assertTrue(v1.is_paid)

        # Second verify -> code 101 (VERIFIED_ALREADY)
        v2 = gw.verify_payment(
            order_id=42, authority=session.authority, expected_amount_rial=690_000
        )
        self.assertEqual(v2.outcome, VERIFIED_ALREADY)
        self.assertTrue(v2.is_paid)

    def test_zarinpal_amount_mismatch_and_transient_errors_and_secret_redaction(self) -> None:
        gw = ZarinpalPaymentGateway(
            merchant_id=TEST_MERCHANT_UUID,
            api_base_url=self.base_url,
            startpay_base_url=f"{self.base_url}/pg/StartPay",
        )
        state: _FakeGatewayState = self.server.gw_state  # type: ignore[attr-defined]
        state.zarinpal_verify_mode = "mismatch"
        res_mismatch = gw.verify_payment(
            order_id=1,
            authority="A00000000000000000000000000000000101",
            expected_amount_rial=690_000,
        )
        self.assertEqual(res_mismatch.outcome, VERIFIED_AMOUNT_MISMATCH)
        self.assertFalse(res_mismatch.is_paid)

        state.zarinpal_verify_mode = "timeout_502"
        res_timeout = gw.verify_payment(
            order_id=1,
            authority="A00000000000000000000000000000000101",
            expected_amount_rial=690_000,
        )
        self.assertEqual(res_timeout.outcome, VERIFIED_TRANSIENT_ERROR)

        state.zarinpal_request_fail = True
        with self.assertRaises(Exception) as ctx:
            gw.request_payment(
                order_id=2,
                amount_rial=690_000,
                callback_url="https://gamas.example/cb",
                description="test",
            )
        # Merchant secret UUID must never appear in error strings
        self.assertNotIn(TEST_MERCHANT_UUID, str(ctx.exception))

    def test_zibal_v1_verify_amount_validation_and_201_inquiry_reconciliation(self) -> None:
        gw = ZibalPaymentGateway(merchant="prod_merchant_key", base_url=self.base_url)
        session = gw.request_payment(
            order_id=77,
            amount_rial=1_090_000,
            callback_url="https://gamas.example/cb",
            description="بسته ۱۰ ساعته",
        )
        self.assertEqual(session.provider, "zibal")
        v1 = gw.verify_payment(
            order_id=77, authority=session.authority, expected_amount_rial=1_090_000
        )
        self.assertEqual(v1.outcome, VERIFIED_PAID)
        self.assertEqual(v1.ref_id, "44556677")

        # Second verify hits result=201 -> reconciles via /v1/inquiry and still validates amount
        v2 = gw.verify_payment(
            order_id=77, authority=session.authority, expected_amount_rial=1_090_000
        )
        self.assertEqual(v2.outcome, VERIFIED_ALREADY)
        self.assertEqual(v2.verified_amount_rial, 1_090_000)

        # Tampered expected amount fails reconciliation even on 201
        v_bad = gw.verify_payment(
            order_id=77, authority=session.authority, expected_amount_rial=2_990_000
        )
        self.assertEqual(v_bad.outcome, VERIFIED_AMOUNT_MISMATCH)
        self.assertFalse(v_bad.is_paid)

    def test_production_env_strictly_refuses_sandbox_and_mock_gateways(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "GAMAS_ENV": "production",
                "GAMAS_PAYMENT_PROVIDER": "sandbox_mock",
            },
            clear=True,
        ):
            with self.assertRaises(PaymentGatewayConfigError):
                payment_gateway_from_env()

        with mock.patch.dict(
            os.environ,
            {
                "GAMAS_ENV": "production",
                "GAMAS_PAYMENT_PROVIDER": "zarinpal",
                "ZARINPAL_MERCHANT_ID": TEST_MERCHANT_UUID,
                "ZARINPAL_SANDBOX": "1",
            },
            clear=True,
        ):
            with self.assertRaises(PaymentGatewayConfigError):
                payment_gateway_from_env()

        with mock.patch.dict(
            os.environ,
            {
                "GAMAS_ENV": "production",
                "GAMAS_PAYMENT_PROVIDER": "zibal",
                "ZIBAL_MERCHANT": "zibal",
            },
            clear=True,
        ):
            with self.assertRaises(PaymentGatewayConfigError):
                payment_gateway_from_env()


class WebPaymentSecurityAndLifecycleTests(unittest.IsolatedAsyncioTestCase):
    """End-to-end WSGI + SQLite security, idempotency, and wallet ledger tests."""

    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.settings = make_settings(
            db_path=root / "web_payments.sqlite3",
            temp_dir=root / "tmp",
        )
        db = Database(self.settings.db_path)
        await db.connect()
        await db.sync_plans(
            [
                {
                    "code": code,
                    "credits": credits,
                    "original_price": original,
                    "price": price,
                    "validity_days": 30,
                }
                for code, credits, original, price in TEST_PLANS
            ],
            full_sync=True,
        )
        await db.close()

        self.gateway = SandboxMockPaymentGateway()
        self.app = make_wsgi_app(self.settings, gateway=self.gateway)

        self.alice_cookies, self.alice_csrf, self.alice_id = await self._register_user(
            "alice@example.com", "Alice"
        )
        self.bob_cookies, self.bob_csrf, self.bob_id = await self._register_user(
            "bob@example.com", "Bob"
        )

    async def asyncTearDown(self) -> None:
        self.tmp.cleanup()

    async def _register_user(
        self, email: str, name: str
    ) -> tuple[dict[str, str], str, int]:
        boot = await asyncio.to_thread(_wsgi_call, self.app, "GET", "/api/v1/auth/session")
        self.assertEqual(boot.code, 200)
        boot_csrf = boot.cookies()[CSRF_COOKIE].value
        resp = await asyncio.to_thread(
            _wsgi_call,
            self.app,
            "POST",
            "/api/v1/auth/register",
            body={"email": email, "password": "strong-password-123", "display_name": name},
            cookies={CSRF_COOKIE: boot_csrf},
            headers={"X-CSRF-Token": boot_csrf},
        )
        self.assertEqual(resp.code, 201)
        jar = resp.cookies()
        cookies = {
            SESSION_COOKIE: jar[SESSION_COOKIE].value,
            CSRF_COOKIE: jar[CSRF_COOKIE].value,
        }
        csrf = jar[CSRF_COOKIE].value
        uid = int(resp.json["user"]["user_id"])
        return cookies, csrf, uid

    async def _post_auth(
        self,
        path: str,
        body: dict,
        *,
        cookies: dict[str, str],
        csrf: str,
    ) -> _WsgiResp:
        return await asyncio.to_thread(
            _wsgi_call,
            self.app,
            "POST",
            path,
            body=body,
            cookies=cookies,
            headers={"X-CSRF-Token": csrf},
        )

    async def _get_auth(self, path: str, *, cookies: dict[str, str]) -> _WsgiResp:
        return await asyncio.to_thread(
            _wsgi_call, self.app, "GET", path, cookies=cookies
        )

    async def test_gateway_request_failure_closes_the_order_and_reports_502_or_400(self) -> None:
        # Pins the PaymentGatewayError branch of order creation: the pending
        # order is closed as failed with the sanitized reason and provider
        # code, and the HTTP status follows ``transient``.
        from gamas.payment_gateway import PaymentGatewayError

        for transient, expected_code in ((True, 502), (False, 400)):
            with self.subTest(transient=transient):
                error = PaymentGatewayError(
                    "gateway_http_error",
                    "provider said no",
                    transient=transient,
                    provider_code="-9" if transient else None,
                )
                with mock.patch.object(self.gateway, "request_payment", side_effect=error):
                    resp = await self._post_auth(
                        "/api/v1/me/payments",
                        {"plan_code": PLAN_6_CODE},
                        cookies=self.alice_cookies,
                        csrf=self.alice_csrf,
                    )
                self.assertEqual(resp.code, expected_code)
                self.assertEqual(resp.json, {"error": "gateway_request_failed"})
                listing = await self._get_auth("/api/v1/me/payments", cookies=self.alice_cookies)
                latest = listing.json["payments"][0]
                self.assertEqual(latest["status"], "failed")

        db = Database(self.settings.db_path)
        await db.connect()
        try:
            rows = await db.db.execute_fetchall(
                "SELECT review_reason, gateway_status_code FROM payments "
                "WHERE user_id = ? ORDER BY payment_id",
                (self.alice_id,),
            )
        finally:
            await db.close()
        self.assertEqual(
            [(row["review_reason"], row["gateway_status_code"]) for row in rows],
            [("provider said no", "-9"), ("provider said no", "gateway_http_error")],
        )

    async def test_order_creation_uses_server_price_and_rejects_client_tampering(self) -> None:
        # Unauthenticated POST is 401
        unauth = await asyncio.to_thread(
            _wsgi_call, self.app, "POST", "/api/v1/me/payments", body={"plan_code": PLAN_6_CODE}
        )
        self.assertEqual(unauth.code, 401)

        # Missing CSRF on cookie-authenticated POST is 403
        no_csrf = await asyncio.to_thread(
            _wsgi_call,
            self.app,
            "POST",
            "/api/v1/me/payments",
            body={"plan_code": PLAN_6_CODE},
            cookies=self.alice_cookies,
        )
        self.assertEqual(no_csrf.code, 403)
        self.assertEqual(no_csrf.json["error"], "csrf")

        # Client attempting to supply custom price / amount / credits is rejected (400)
        for tampered_field in ("price", "amount", "amount_toman", "amount_rial", "seconds", "hours", "credits"):
            tampered = await self._post_auth(
                "/api/v1/me/payments",
                {"plan_code": PLAN_6_CODE, tampered_field: 100},
                cookies=self.alice_cookies,
                csrf=self.alice_csrf,
            )
            self.assertEqual(tampered.code, 400)
            self.assertEqual(tampered.json["error"], "client_price_forbidden")

        # Unknown or free plan is rejected
        bad_plan = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": "nonexistent_plan"},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        self.assertEqual(bad_plan.code, 400)
        self.assertEqual(bad_plan.json["error"], "invalid_plan")

        # Valid order uses authoritative server plan catalog (1,000 credits = 99,000 Toman = 990,000 Rial = 6,000s)
        created = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_6_CODE, "idempotency_key": "idem-alice-1"},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        self.assertEqual(created.code, 201)
        payment = created.json["payment"]
        self.assertEqual(payment["amount_toman"], 99_000)
        self.assertEqual(payment["purchased_seconds"], 6_000)
        self.assertEqual(payment["purchased_credits"], 1_000)
        self.assertEqual(payment["status"], "processing")
        self.assertEqual(payment["payment_channel"], "gateway")
        self.assertNotIn("callback_token", payment)
        self.assertTrue(created.json["redirect_url"])

        # Re-sending with same idempotency_key replays the exact same order without creating a second row
        replayed = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_6_CODE, "idempotency_key": "idem-alice-1"},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        self.assertEqual(replayed.code, 200)
        self.assertTrue(replayed.json["reused"])
        self.assertEqual(replayed.json["payment"]["payment_id"], payment["payment_id"])
        self.assertEqual(replayed.json["redirect_url"], created.json["redirect_url"])

        # Re-using the same idempotency_key for a DIFFERENT plan is rejected (409)
        conflict = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_10_CODE, "idempotency_key": "idem-alice-1"},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        self.assertEqual(conflict.code, 409)
        self.assertEqual(conflict.json["error"], "idempotency_conflict")

    async def test_successful_callback_grants_ledger_credits_once_and_blocks_replay(self) -> None:
        # Link Alice as invited by Bob so referral reward atomicity is also verified
        db = Database(self.settings.db_path)
        await db.connect()
        bob_code = await db.ensure_referral_code(self.bob_id)
        await db.attribute_referral(self.alice_id, bob_code)
        bob_before_purchase = await db.available_seconds(self.bob_id)
        await db.close()

        created = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_6_CODE},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        self.assertEqual(created.code, 201)
        pid = created.json["payment"]["payment_id"]
        redirect_url = created.json["redirect_url"]
        parsed = urlparse(redirect_url)
        callback_path = f"{parsed.path}?{parsed.query}"

        # Before callback: balance is 0 (browser redirect URL existing proves nothing)
        me_before = await self._get_auth("/api/v1/me", cookies=self.alice_cookies)
        self.assertEqual(me_before.json["credit_seconds"], 0)

        # Simulate browser returning from gateway (top-level GET without cookies even!)
        cb1 = await asyncio.to_thread(_wsgi_call, self.app, "GET", callback_path)
        self.assertEqual(cb1.code, 303)
        location = cb1.header("Location") or ""
        self.assertIn("payment_result=paid", location)
        self.assertIn(f"payment_id={pid}", location)

        # Concurrent/repeated callback replays + explicit POST /verify replay
        cb2, cb3, manual_verify = await asyncio.gather(
            asyncio.to_thread(_wsgi_call, self.app, "GET", callback_path),
            asyncio.to_thread(_wsgi_call, self.app, "GET", callback_path),
            self._post_auth(
                f"/api/v1/me/payments/{pid}/verify",
                {},
                cookies=self.alice_cookies,
                csrf=self.alice_csrf,
            ),
        )
        self.assertEqual(cb2.code, 303)
        self.assertIn("payment_result=already_paid", cb2.header("Location") or "")
        self.assertEqual(cb3.code, 303)
        self.assertEqual(manual_verify.code, 200)
        self.assertEqual(manual_verify.json["result"], "already_paid")
        self.assertFalse(manual_verify.json["credited"])

        # Alice received 1,000 credits (6,000s) ONCE, active plan updated, financial_events shows purchase,
        # and Bob received his purchase referral reward ONCE.
        me_after = await self._get_auth("/api/v1/me", cookies=self.alice_cookies)
        self.assertEqual(me_after.json["credit_seconds"], 6_000)
        self.assertEqual(me_after.json["credits"], 1_000)

        plan_after = await self._get_auth("/api/v1/me/plan", cookies=self.alice_cookies)
        self.assertEqual(plan_after.json["plan"]["code"], PLAN_6_CODE)
        self.assertEqual(plan_after.json["plan"]["credits"], 1_000)
        self.assertEqual(plan_after.json["credits"], 1_000)

        events = await self._get_auth("/api/v1/me/credits/events", cookies=self.alice_cookies)
        purchase_events = [
            e for e in events.json["events"] if e["transaction_type"] == "purchase"
        ]
        self.assertEqual(len(purchase_events), 1)
        self.assertEqual(purchase_events[0]["amount_seconds"], 6_000)
        self.assertEqual(purchase_events[0]["amount_credits"], 1_000)
        self.assertEqual(purchase_events[0]["reference_id"], str(pid))

        bob_me = await self._get_auth("/api/v1/me", cookies=self.bob_cookies)
        self.assertGreater(bob_me.json["credit_seconds"], bob_before_purchase)

    async def test_forged_callbacks_and_authority_swapping_never_grant_credits(self) -> None:
        # Alice opens a 20h expensive order; Bob opens a 3h cheap order
        alice_order = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_20_CODE},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        bob_order = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_3_CODE},
            cookies=self.bob_cookies,
            csrf=self.bob_csrf,
        )
        alice_pid = alice_order.json["payment"]["payment_id"]
        alice_cb = urlparse(alice_order.json["redirect_url"])
        alice_qs = parse_qs(alice_cb.query)
        alice_token = alice_qs["token"][0]
        alice_auth = alice_qs["Authority"][0]

        bob_qs = parse_qs(urlparse(bob_order.json["redirect_url"]).query)
        bob_auth = bob_qs["Authority"][0]

        # Attack 1: Forged token
        r_forged_tok = await asyncio.to_thread(
            _wsgi_call,
            self.app,
            "GET",
            f"/api/v1/payments/callback?token=forged-token&Authority={alice_auth}&Status=OK&format=json",
        )
        self.assertEqual(r_forged_tok.code, 400)

        # Attack 2: Alice swaps Bob's paid Authority onto Alice's callback token
        r_swapped = await asyncio.to_thread(
            _wsgi_call,
            self.app,
            "GET",
            f"/api/v1/payments/callback?token={alice_token}&Authority={bob_auth}&Status=OK&format=json",
        )
        self.assertEqual(r_swapped.code, 400)

        # Attack 3: Browser sends Status=OK, but gateway actually says unpaid/failed!
        self.gateway.set_session_outcome(alice_auth, "failed")
        r_fake_ok = await asyncio.to_thread(
            _wsgi_call,
            self.app,
            "GET",
            f"/api/v1/payments/callback?token={alice_token}&Authority={alice_auth}&Status=OK",
        )
        self.assertEqual(r_fake_ok.code, 303)
        self.assertIn("payment_result=failed", r_fake_ok.header("Location") or "")

        # Verify Alice has 0 credits and order is marked failed
        alice_me = await self._get_auth("/api/v1/me", cookies=self.alice_cookies)
        self.assertEqual(alice_me.json["credit_seconds"], 0)
        alice_pay = await self._get_auth(
            f"/api/v1/me/payments/{alice_pid}", cookies=self.alice_cookies
        )
        self.assertEqual(alice_pay.json["payment"]["status"], "failed")

    async def test_amount_manipulation_at_gateway_is_rejected_without_credit(self) -> None:
        created = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_10_CODE},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        pid = created.json["payment"]["payment_id"]
        parsed = urlparse(created.json["redirect_url"])
        auth = parse_qs(parsed.query)["Authority"][0]
        self.gateway.set_session_outcome(auth, "amount_mismatch")

        cb = await asyncio.to_thread(
            _wsgi_call, self.app, "GET", f"{parsed.path}?{parsed.query}"
        )
        self.assertEqual(cb.code, 303)
        self.assertIn("payment_result=amount_mismatch", cb.header("Location") or "")

        me = await self._get_auth("/api/v1/me", cookies=self.alice_cookies)
        self.assertEqual(me.json["credit_seconds"], 0)
        detail = await self._get_auth(
            f"/api/v1/me/payments/{pid}", cookies=self.alice_cookies
        )
        self.assertEqual(detail.json["payment"]["status"], "failed")

    async def test_cross_user_payment_isolation(self) -> None:
        created = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_6_CODE},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        alice_pid = created.json["payment"]["payment_id"]

        # Bob cannot view, cancel, or verify Alice's payment
        bob_get = await self._get_auth(
            f"/api/v1/me/payments/{alice_pid}", cookies=self.bob_cookies
        )
        self.assertEqual(bob_get.code, 404)

        bob_cancel = await self._post_auth(
            f"/api/v1/me/payments/{alice_pid}/cancel",
            {},
            cookies=self.bob_cookies,
            csrf=self.bob_csrf,
        )
        self.assertEqual(bob_cancel.code, 404)

        bob_verify = await self._post_auth(
            f"/api/v1/me/payments/{alice_pid}/verify",
            {},
            cookies=self.bob_cookies,
            csrf=self.bob_csrf,
        )
        self.assertEqual(bob_verify.code, 404)

        # Bob's payment list does not contain Alice's order
        bob_list = await self._get_auth("/api/v1/me/payments", cookies=self.bob_cookies)
        self.assertEqual(bob_list.json["payments"], [])

    async def test_gateway_timeout_transitions_to_verification_failed_then_recovers(self) -> None:
        created = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_6_CODE},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        pid = created.json["payment"]["payment_id"]
        parsed = urlparse(created.json["redirect_url"])
        auth = parse_qs(parsed.query)["Authority"][0]

        # Simulate gateway timeout during callback verification
        self.gateway.set_session_outcome(auth, "timeout")
        cb = await asyncio.to_thread(
            _wsgi_call, self.app, "GET", f"{parsed.path}?{parsed.query}"
        )
        self.assertEqual(cb.code, 303)
        self.assertIn("payment_result=verification_failed", cb.header("Location") or "")

        # Order is now in verification_failed, 0 credits issued so far
        detail = await self._get_auth(
            f"/api/v1/me/payments/{pid}", cookies=self.alice_cookies
        )
        self.assertEqual(detail.json["payment"]["status"], "verification_failed")
        self.assertEqual(detail.json["credit_seconds"], 0)
        self.assertTrue(detail.json["payment"]["can_verify"])

        # Gateway recovers; user clicks "Verify Status" -> order settles & credits issue!
        self.gateway.set_session_outcome(auth, "paid")
        recovered = await self._post_auth(
            f"/api/v1/me/payments/{pid}/verify",
            {},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        self.assertEqual(recovered.code, 200)
        self.assertEqual(recovered.json["payment"]["status"], "approved")
        self.assertTrue(recovered.json["credited"])
        self.assertEqual(recovered.json["credit_seconds"], 6_000)
        self.assertEqual(recovered.json["credits"], 1_000)

    async def test_cancel_and_expiry_and_sql_state_machine_guards(self) -> None:
        created = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_6_CODE},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        pid = created.json["payment"]["payment_id"]

        # While processing, trying to open a different plan returns 409 open_payment_exists
        other = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_10_CODE},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        self.assertEqual(other.code, 409)
        self.assertEqual(other.json["error"], "open_payment_exists")

        # User cancels the open order
        cancelled = await self._post_auth(
            f"/api/v1/me/payments/{pid}/cancel",
            {},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        self.assertEqual(cancelled.code, 200)
        self.assertEqual(cancelled.json["payment"]["status"], "cancelled")

        # Cancelled order cannot be cancelled again or transitioned back to approved in SQL
        cancel_again = await self._post_auth(
            f"/api/v1/me/payments/{pid}/cancel",
            {},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        self.assertEqual(cancel_again.code, 409)

        db = Database(self.settings.db_path)
        await db.connect()
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                await db.db.execute(
                    "UPDATE payments SET status = 'approved', gateway_ref_id = '999', "
                    "verified_at = '2026-12-06T00:00:00+00:00' WHERE payment_id = ?",
                    (pid,),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                await db.db.execute(
                    "UPDATE payments SET amount_rial = 100 WHERE payment_id = ?",
                    (pid,),
                )
        finally:
            await db.close()

        # After cancellation, user can open a new order; test automatic TTL expiration
        created2 = await self._post_auth(
            "/api/v1/me/payments",
            {"plan_code": PLAN_10_CODE},
            cookies=self.alice_cookies,
            csrf=self.alice_csrf,
        )
        self.assertEqual(created2.code, 201)
        pid2 = created2.json["payment"]["payment_id"]

        # Backdate expires_at in DB to simulate session timeout
        past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        db = Database(self.settings.db_path)
        await db.connect()
        await db._write(
            "UPDATE payments SET expires_at = ? WHERE payment_id = ?", (past, pid2)
        )
        await db.close()

        listed = await self._get_auth("/api/v1/me/payments", cookies=self.alice_cookies)
        by_id = {p["payment_id"]: p for p in listed.json["payments"]}
        self.assertEqual(by_id[pid2]["status"], "expired")


if __name__ == "__main__":
    unittest.main()
