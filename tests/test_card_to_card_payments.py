"""Web card-to-card (کارت به کارت) checkout with receipt upload and admin review.

Covers the order (server price, destination card details, idempotent replay),
the multipart receipt upload (signature check, canonical re-encode, private
storage, bounded size, optional payer metadata), owner/CSRF/rate-limit gates,
cancel-before-receipt, admin review (approve credits exactly once, reject with
a reason the payer sees, resubmission as a new linked order) and the
admin-only receipt viewer. The gateway flow must keep working beside it.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from PIL import Image

from gamas.db import Database
from gamas.http.multipart import MultipartError, parse_multipart
from gamas.payment_gateway import SandboxMockPaymentGateway
from gamas.receipt_files import read_receipt_for_review, store_receipt_upload
from gamas.settings.payments import normalize_sheba, parse_payment_methods
from gamas.web.limiters import SharedSlidingWindowLimiter, SlidingWindowLimiter
from gamas.web.routes.card_payments import parse_receipt_fields
from gamas.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_web_auth import Browser, RecordingSender, _Response, call

PLAN_A = "card_test_5h"
PLAN_B = "card_test_10h"
BOUNDARY = "----GamasTestBoundary7MA4YWxkTrZu0gW"


def _png_bytes(color: tuple[int, int, int] = (20, 80, 160), size: int = 32) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (size, size), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _webp_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (24, 24), (200, 10, 10)).save(buffer, format="WEBP")
    return buffer.getvalue()


def _multipart(
    file_bytes: bytes | None,
    *,
    mime: str = "image/png",
    filename: str = "receipt.png",
    fields: dict[str, str] | None = None,
) -> bytes:
    chunks: list[bytes] = []
    for name, value in (fields or {}).items():
        chunks.append(
            f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    if file_bytes is not None:
        chunks.append(
            (
                f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="receipt"; filename="{filename}"\r\n'
                f"Content-Type: {mime}\r\n\r\n"
            ).encode()
            + file_bytes
            + b"\r\n"
        )
    chunks.append(f"--{BOUNDARY}--\r\n".encode())
    return b"".join(chunks)


def _raw_call(
    app,
    method: str,
    path: str,
    body: bytes,
    *,
    content_type: str,
    cookies: dict[str, str],
    csrf: str | None,
) -> _Response:
    status_holder: list[str] = []
    header_holder: list[list[tuple[str, str]]] = []

    def start_response(status, headers, exc_info=None):
        status_holder.append(status)
        header_holder.append(list(headers))

    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "CONTENT_TYPE": content_type,
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": io.BytesIO(body),
        "wsgi.url_scheme": "http",
        "HTTP_COOKIE": "; ".join(f"{k}={v}" for k, v in cookies.items()),
    }
    if csrf:
        environ["HTTP_X_CSRF_TOKEN"] = csrf
    payload = b"".join(app(environ, start_response))
    return _Response(status_holder[0], header_holder[0], payload)


class CardToCardHarness(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.receipt_dir = root / "private" / "receipts"
        base = make_settings(
            db_path=root / "card.db",
            temp_dir=root / "tmp",
            admin_ids=frozenset(),
            receipt_dir=self.receipt_dir,
            max_payment_receipt_bytes=200_000,
            payment_sheba="IR820540102680020817909002",
        )
        sender = RecordingSender()
        bootstrap_app = make_wsgi_app(base, otp_sender=sender)
        self.root = self._register(bootstrap_app, "root@example.com", "Root")
        self.settings = replace(base, admin_ids=frozenset({self.root_id}))
        self.app = self._build_app(self.settings)
        self.root.app = self.app
        self.alice = self._register(self.app, "alice@example.com", "Alice")
        self.alice_id = self._last_id
        self.bob = self._register(self.app, "bob@example.com", "Bob")
        self._seed_plans()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _build_app(self, settings, gateway=None):
        return make_wsgi_app(settings, otp_sender=RecordingSender(), gateway=gateway)

    def _register(self, app, email: str, name: str) -> Browser:
        browser = Browser(app)
        browser.get("/api/v1/auth/session")
        created = browser.post(
            "/api/v1/auth/register",
            {"email": email, "password": f"{name.lower()}-pass-99x", "display_name": name},
        )
        self.assertIn(created.code, (200, 201), created.json)
        self._last_id = int(created.json["user"]["user_id"])
        if email.startswith("root"):
            self.root_id = self._last_id
        return browser

    def _db(self, fn):
        async def run():
            database = Database(self.settings.db_path)
            await database.connect()
            try:
                return await fn(database)
            finally:
                await database.close()

        return asyncio.run(run())

    def _seed_plans(self) -> None:
        async def seed(db):
            await db.sync_plans(
                [
                    {"code": PLAN_A, "hours": 5, "price": 90_000, "validity_days": 30},
                    {"code": PLAN_B, "hours": 10, "price": 160_000, "validity_days": 60},
                ]
            )

        self._db(seed)

    def post(self, browser: Browser, path: str, body: dict | None = None, *, csrf: bool = True):
        headers = {"X-CSRF-Token": browser.csrf} if csrf and browser.csrf else {}
        return call(self.app, "POST", path, body=body or {}, cookies=browser.cookies, headers=headers)

    def get(self, browser: Browser, path: str):
        return call(self.app, "GET", path, cookies=browser.cookies)

    def open_card_order(self, browser: Browser, plan: str = PLAN_A, **extra) -> dict:
        response = self.post(browser, "/api/v1/me/payments", {"plan_code": plan, "method": "card", **extra})
        self.assertIn(response.code, (200, 201), response.json)
        return response.json

    def upload(self, browser: Browser, payment_id: int, body: bytes, *, csrf: bool = True,
               content_type: str | None = None):
        return _raw_call(
            self.app,
            "POST",
            f"/api/v1/me/payments/{payment_id}/receipt",
            body,
            content_type=content_type or f"multipart/form-data; boundary={BOUNDARY}",
            cookies=browser.cookies,
            csrf=browser.csrf if csrf else None,
        )

    def review(self, payment_id: int, approved: bool, reason: str = ""):
        return self.post(self.root, f"/api/v1/admin/payments/{payment_id}/review",
                         {"approved": approved, "reason": reason})

    def credit_rows(self, payment_id: int) -> int:
        async def count(db):
            rows = await db.db.execute_fetchall(
                "SELECT COUNT(*) FROM ledger WHERE payment_id = ? AND kind = 'credit'", (payment_id,)
            )
            return int(rows[0][0])

        return self._db(count)

    def stored_receipt_path(self, payment_id: int) -> str | None:
        async def read(db):
            row = await db.payment(payment_id)
            return row.get("receipt_path") if row else None

        return self._db(read)


class CardOrderTests(CardToCardHarness):
    def test_list_advertises_card_details_from_settings_only(self) -> None:
        response = self.get(self.alice, "/api/v1/me/payments")
        self.assertEqual(response.code, 200)
        self.assertTrue(response.json["card_enabled"])
        self.assertIn("card", response.json["methods"])
        transfer = response.json["card_transfer"]
        self.assertEqual(transfer["card_number"], "5022291332906625")
        self.assertEqual(transfer["card_holder"], "تستر")
        self.assertEqual(transfer["bank_name"], "بانک تست")
        self.assertEqual(transfer["sheba"], "IR820540102680020817909002")
        self.assertEqual(response.json["receipt_max_bytes"], 200_000)

    def test_card_order_uses_server_price_and_exact_rial_amount(self) -> None:
        created = self.open_card_order(self.alice)
        payment = created["payment"]
        self.assertEqual(payment["status"], "awaiting_payment")
        self.assertEqual(payment["payment_channel"], "manual")
        self.assertEqual(payment["amount_toman"], 90_000)
        self.assertEqual(payment["amount_rial"], 900_000)
        self.assertTrue(payment["can_upload_receipt"])
        self.assertTrue(payment["can_cancel"])
        self.assertIsNone(created["redirect_url"])
        self.assertEqual(created["card_transfer"]["card_number"], "5022291332906625")

    def test_client_price_is_refused(self) -> None:
        response = self.post(self.alice, "/api/v1/me/payments",
                             {"plan_code": PLAN_A, "method": "card", "amount_toman": 1})
        self.assertEqual(response.code, 400)
        self.assertEqual(response.json["error"], "client_price_forbidden")

    def test_unknown_method_is_refused(self) -> None:
        response = self.post(self.alice, "/api/v1/me/payments", {"plan_code": PLAN_A, "method": "crypto"})
        self.assertEqual(response.code, 400)
        self.assertEqual(response.json["error"], "invalid_method")

    def test_order_is_idempotent_and_blocks_a_second_open_order(self) -> None:
        first = self.open_card_order(self.alice, idempotency_key="k-1")
        replay = self.post(self.alice, "/api/v1/me/payments",
                           {"plan_code": PLAN_A, "method": "card", "idempotency_key": "k-1"})
        self.assertEqual(replay.code, 200)
        self.assertTrue(replay.json["reused"])
        self.assertEqual(replay.json["payment"]["payment_id"], first["payment"]["payment_id"])
        same_plan = self.post(self.alice, "/api/v1/me/payments", {"plan_code": PLAN_A, "method": "card"})
        self.assertEqual(same_plan.json["payment"]["payment_id"], first["payment"]["payment_id"])
        other = self.post(self.alice, "/api/v1/me/payments", {"plan_code": PLAN_B, "method": "card"})
        self.assertEqual(other.code, 409)
        self.assertEqual(other.json["error"], "open_payment_exists")

    def test_card_method_disabled_by_configuration(self) -> None:
        settings = replace(self.settings, payment_methods=("gateway",))
        self.app = self._build_app(settings, gateway=SandboxMockPaymentGateway())
        listing = self.get(self.alice, "/api/v1/me/payments")
        self.assertEqual(listing.json["methods"], ["gateway"])
        self.assertFalse(listing.json["card_enabled"])
        self.assertIsNone(listing.json["card_transfer"])
        refused = self.post(self.alice, "/api/v1/me/payments", {"plan_code": PLAN_A, "method": "card"})
        self.assertEqual(refused.code, 503)
        self.assertEqual(refused.json["error"], "card_payment_unavailable")

    def test_gateway_method_disabled_by_configuration_keeps_card(self) -> None:
        settings = replace(self.settings, payment_methods=("card",))
        self.app = self._build_app(settings, gateway=SandboxMockPaymentGateway())
        listing = self.get(self.alice, "/api/v1/me/payments")
        self.assertEqual(listing.json["methods"], ["card"])
        self.assertFalse(listing.json["gateway_enabled"])
        refused = self.post(self.alice, "/api/v1/me/payments", {"plan_code": PLAN_A})
        self.assertEqual(refused.code, 503)
        self.assertEqual(refused.json["error"], "payment_gateway_unavailable")
        self.open_card_order(self.alice)

    def test_both_methods_keep_the_gateway_flow_intact(self) -> None:
        self.app = self._build_app(self.settings, gateway=SandboxMockPaymentGateway())
        listing = self.get(self.alice, "/api/v1/me/payments")
        self.assertEqual(listing.json["methods"], ["gateway", "card"])
        gateway_order = self.post(self.alice, "/api/v1/me/payments", {"plan_code": PLAN_A})
        self.assertIn(gateway_order.code, (200, 201), gateway_order.json)
        self.assertEqual(gateway_order.json["payment"]["payment_channel"], "gateway")
        self.assertTrue(gateway_order.json["redirect_url"])
        # The open gateway order blocks a parallel card order.
        blocked = self.post(self.alice, "/api/v1/me/payments", {"plan_code": PLAN_A, "method": "card"})
        self.assertEqual(blocked.code, 409)

    def test_owner_cancels_before_receipt_only(self) -> None:
        order = self.open_card_order(self.alice)["payment"]
        pid = order["payment_id"]
        foreign = self.post(self.bob, f"/api/v1/me/payments/{pid}/cancel")
        self.assertEqual(foreign.code, 404)
        cancelled = self.post(self.alice, f"/api/v1/me/payments/{pid}/cancel")
        self.assertEqual(cancelled.code, 200)
        self.assertEqual(cancelled.json["payment"]["status"], "cancelled")

        second = self.open_card_order(self.alice)["payment"]
        self.assertEqual(self.upload(self.alice, second["payment_id"], _multipart(_png_bytes())).code, 200)
        late = self.post(self.alice, f"/api/v1/me/payments/{second['payment_id']}/cancel")
        self.assertEqual(late.code, 409)
        self.assertEqual(late.json["error"], "payment_not_cancellable")


class ReceiptUploadTests(CardToCardHarness):
    def test_receipt_is_reencoded_privately_and_moves_order_to_review(self) -> None:
        pid = self.open_card_order(self.alice)["payment"]["payment_id"]
        paid_at = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
        response = self.upload(
            self.alice,
            pid,
            _multipart(_png_bytes(), fields={"reference": "۱۲۳۴۵۶۷۸", "card_last4": "۶۶۲۵", "paid_at": paid_at}),
        )
        self.assertEqual(response.code, 200, response.json)
        payment = response.json["payment"]
        self.assertEqual(payment["status"], "pending_review")
        self.assertTrue(payment["has_receipt"])
        self.assertFalse(payment["can_cancel"])
        self.assertFalse(payment["can_upload_receipt"])
        self.assertEqual(payment["receipt_reference"], "12345678")
        self.assertEqual(payment["receipt_card_last4"], "6625")
        self.assertEqual(payment["receipt_paid_at"], paid_at)
        self.assertNotIn("receipt_path", json.dumps(response.json))
        self.assertNotIn("receipt_hash", json.dumps(response.json))

        stored = Path(str(self.stored_receipt_path(pid)))
        self.assertTrue(stored.is_file())
        self.assertEqual(stored.parent.resolve(), self.receipt_dir.resolve())
        self.assertTrue(stored.name.startswith(f"receipt-{pid}-") and stored.suffix == ".jpg")
        self.assertEqual(stored.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.receipt_dir.stat().st_mode & 0o777, 0o700)
        with Image.open(stored) as image:
            self.assertEqual(image.format, "JPEG")

        actions = self._db(lambda db: db.db.execute_fetchall("SELECT action FROM audit"))
        self.assertIn("payment_receipt_submitted", [row[0] for row in actions])

    def test_webp_receipt_is_accepted(self) -> None:
        pid = self.open_card_order(self.alice)["payment"]["payment_id"]
        response = self.upload(self.alice, pid, _multipart(_webp_bytes(), mime="image/webp", filename="r.webp"))
        self.assertEqual(response.code, 200, response.json)

    def test_forged_image_is_refused_and_leaves_no_file(self) -> None:
        pid = self.open_card_order(self.alice)["payment"]["payment_id"]
        forged = b"\x89PNG\r\n\x1a\n" + b"<script>alert(1)</script>" * 10
        response = self.upload(self.alice, pid, _multipart(forged))
        self.assertEqual(response.code, 400)
        self.assertEqual(response.json["error"], "invalid_receipt_image")
        self.assertEqual(list(self.receipt_dir.glob("*")), [])
        detail = self.get(self.alice, f"/api/v1/me/payments/{pid}")
        self.assertEqual(detail.json["payment"]["status"], "awaiting_payment")

    def test_type_size_and_shape_limits(self) -> None:
        pid = self.open_card_order(self.alice)["payment"]["payment_id"]
        cases = (
            (_multipart(_png_bytes(), mime="image/gif"), None, 415, "unsupported_receipt_type"),
            (_multipart(_png_bytes(), mime="application/pdf"), None, 415, "unsupported_receipt_type"),
            (_multipart(None, fields={"reference": "1234"}), None, 400, "receipt_required"),
            (b"{}", "application/json", 415, "unsupported_media_type"),
            (b"--nope", f"multipart/form-data; boundary={BOUNDARY}", 400, "invalid_upload"),
            (_multipart(os.urandom(300_000)), None, 413, "receipt_too_large"),
        )
        for body, ctype, status, code in cases:
            with self.subTest(code=code, ctype=ctype):
                response = self.upload(self.alice, pid, body, content_type=ctype)
                self.assertEqual(response.code, status, response.json)
                self.assertEqual(response.json["error"], code)

    def test_optional_metadata_is_validated(self) -> None:
        pid = self.open_card_order(self.alice)["payment"]["payment_id"]
        future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        for fields, code in (
            ({"card_last4": "12a4"}, "invalid_card_last4"),
            ({"card_last4": "123"}, "invalid_card_last4"),
            ({"reference": "<b>"}, "invalid_reference"),
            ({"paid_at": future}, "invalid_paid_at"),
            ({"paid_at": "2026-01-01T10:00:00"}, "invalid_paid_at"),
            ({"paid_at": "yesterday"}, "invalid_paid_at"),
        ):
            with self.subTest(fields=fields):
                response = self.upload(self.alice, pid, _multipart(_png_bytes(), fields=fields))
                self.assertEqual(response.code, 400)
                self.assertEqual(response.json["error"], code)

    def test_owner_csrf_and_state_gates(self) -> None:
        pid = self.open_card_order(self.alice)["payment"]["payment_id"]
        foreign = self.upload(self.bob, pid, _multipart(_png_bytes()))
        self.assertEqual(foreign.code, 404)
        no_csrf = self.upload(self.alice, pid, _multipart(_png_bytes()), csrf=False)
        self.assertEqual(no_csrf.code, 403)
        self.assertEqual(self.upload(self.alice, pid, _multipart(_png_bytes())).code, 200)
        again = self.upload(self.alice, pid, _multipart(_png_bytes((1, 2, 3))))
        self.assertEqual(again.code, 409)
        self.assertEqual(again.json["error"], "receipt_not_accepted")

    def test_receipt_upload_is_not_accepted_for_gateway_orders(self) -> None:
        self.app = self._build_app(self.settings, gateway=SandboxMockPaymentGateway())
        order = self.post(self.alice, "/api/v1/me/payments", {"plan_code": PLAN_A})
        pid = order.json["payment"]["payment_id"]
        response = self.upload(self.alice, pid, _multipart(_png_bytes()))
        self.assertEqual(response.code, 409)
        self.assertEqual(response.json["error"], "not_card_payment")

    def test_receipt_upload_is_rate_limited(self) -> None:
        pid = self.open_card_order(self.alice)["payment"]["payment_id"]
        with mock.patch.object(SlidingWindowLimiter, "allow", return_value=False), \
                mock.patch.object(SharedSlidingWindowLimiter, "allow", return_value=False):
            response = self.upload(self.alice, pid, _multipart(_png_bytes()))
        self.assertEqual(response.code, 429)
        self.assertEqual(response.json["error"], "rate_limited")


class ReviewTests(CardToCardHarness):
    def _submitted(self, color=(20, 80, 160), plan: str = PLAN_A, **extra) -> int:
        pid = int(self.open_card_order(self.alice, plan, **extra)["payment"]["payment_id"])
        response = self.upload(self.alice, pid, _multipart(_png_bytes(color)))
        self.assertEqual(response.code, 200, response.json)
        return pid

    def test_approval_credits_once_and_replays_idempotently(self) -> None:
        pid = self._submitted()
        approved = self.review(pid, True)
        self.assertEqual(approved.code, 200)
        self.assertEqual(approved.json["status"], "approved")
        self.assertEqual(self.credit_rows(pid), 1)
        replay = self.review(pid, True)
        self.assertEqual(replay.code, 200)
        self.assertTrue(replay.json["replayed"])
        self.assertEqual(self.credit_rows(pid), 1)
        flip = self.review(pid, False, "too late")
        self.assertEqual(flip.code, 409)
        me = self.get(self.alice, "/api/v1/me")
        self.assertGreaterEqual(int(me.json["credit_seconds"]), 5 * 3600)

    def test_rejection_reason_is_visible_and_resubmission_is_a_new_order(self) -> None:
        pid = self._submitted()
        rejected = self.review(pid, False, "مبلغ واریزی با سفارش مطابقت ندارد")
        self.assertEqual(rejected.code, 200)
        self.assertEqual(self.credit_rows(pid), 0)
        detail = self.get(self.alice, f"/api/v1/me/payments/{pid}").json["payment"]
        self.assertEqual(detail["status"], "rejected")
        self.assertEqual(detail["review_reason"], "مبلغ واریزی با سفارش مطابقت ندارد")
        self.assertTrue(detail["can_resubmit"])

        # The identical image cannot back a second order.
        new = self.open_card_order(self.alice, PLAN_A, resubmit_of=pid)["payment"]
        self.assertEqual(new["resubmission_of"], pid)
        duplicate = self.upload(self.alice, new["payment_id"], _multipart(_png_bytes()))
        self.assertEqual(duplicate.code, 409)
        self.assertEqual(duplicate.json["error"], "duplicate_receipt")
        self.assertEqual(list(self.receipt_dir.glob(f"receipt-{new['payment_id']}-*")), [])
        fresh = self.upload(self.alice, new["payment_id"], _multipart(_png_bytes((90, 10, 10))))
        self.assertEqual(fresh.code, 200)
        self.assertEqual(self.review(new["payment_id"], True).code, 200)
        self.assertEqual(self.credit_rows(new["payment_id"]), 1)

    def test_resubmission_must_follow_the_owners_rejected_order(self) -> None:
        pid = self._submitted()
        not_rejected = self.post(self.alice, "/api/v1/me/payments",
                                 {"plan_code": PLAN_B, "method": "card", "resubmit_of": pid})
        self.assertEqual(not_rejected.code, 409)
        self.review(pid, False, "unclear")
        foreign = self.post(self.bob, "/api/v1/me/payments",
                            {"plan_code": PLAN_A, "method": "card", "resubmit_of": pid})
        self.assertEqual(foreign.code, 409)
        self.assertEqual(foreign.json["error"], "invalid_resubmission")
        bad = self.post(self.alice, "/api/v1/me/payments",
                        {"plan_code": PLAN_A, "method": "card", "resubmit_of": "x"})
        self.assertEqual(bad.code, 400)

    def test_admin_listing_carries_receipt_metadata_but_no_path(self) -> None:
        pid = int(self.open_card_order(self.alice)["payment"]["payment_id"])
        self.upload(self.alice, pid, _multipart(_png_bytes(), fields={"card_last4": "1234", "reference": "REF-77"}))
        listing = self.get(self.root, "/api/v1/admin/payments?status=pending_review")
        self.assertEqual(listing.code, 200)
        row = next(item for item in listing.json["payments"] if item["payment_id"] == pid)
        self.assertTrue(row["has_receipt"])
        self.assertEqual(row["receipt_card_last4"], "1234")
        self.assertEqual(row["receipt_reference"], "REF-77")
        self.assertEqual(row["amount_rial"], 900_000)
        self.assertNotIn("receipt_path", json.dumps(listing.json))

    def test_receipt_viewer_is_admin_only_and_inert(self) -> None:
        pid = self._submitted()
        path = f"/api/v1/admin/payments/{pid}/receipt"
        member = self.get(self.alice, path)
        self.assertEqual(member.code, 403)
        anon = call(self.app, "GET", path)
        self.assertEqual(anon.code, 401)
        admin = self.get(self.root, path)
        self.assertEqual(admin.code, 200)
        headers = {name.lower(): value for name, value in admin.headers}
        self.assertEqual(headers["content-type"], "image/jpeg")
        self.assertEqual(headers["cache-control"], "private, no-store")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertIn("sandbox", headers["content-security-policy"])
        self.assertTrue(admin.body.startswith(b"\xff\xd8\xff"))
        self.assertEqual(self.get(self.root, "/api/v1/admin/payments/99999/receipt").code, 404)

    def test_receipt_viewer_refuses_paths_outside_the_private_root(self) -> None:
        pid = self._submitted()
        outside = Path(self.tmp.name) / "outside.jpg"
        outside.write_bytes(Path(str(self.stored_receipt_path(pid))).read_bytes())

        async def tamper(db):
            await db.db.execute("UPDATE payments SET receipt_path = ? WHERE payment_id = ?", (str(outside), pid))
            await db.db.commit()

        self._db(tamper)
        response = self.get(self.root, f"/api/v1/admin/payments/{pid}/receipt")
        self.assertEqual(response.code, 404)
        self.assertEqual(response.json["error"], "receipt_not_found")


class HelperTests(unittest.TestCase):
    def test_payment_methods_parsing(self) -> None:
        self.assertEqual(parse_payment_methods(""), ("gateway", "card"))
        self.assertEqual(parse_payment_methods("card"), ("card",))
        self.assertEqual(parse_payment_methods(" Card , GATEWAY "), ("gateway", "card"))
        self.assertEqual(parse_payment_methods("gateway"), ("gateway",))
        self.assertEqual(parse_payment_methods("bogus"), ("gateway", "card"))
        self.assertEqual(parse_payment_methods("none"), ())

    def test_sheba_normalization(self) -> None:
        self.assertEqual(normalize_sheba("IR82 0540 1026 8002 0817 9090 02"), "IR820540102680020817909002")
        self.assertEqual(normalize_sheba("820540102680020817909002"), "IR820540102680020817909002")
        self.assertEqual(normalize_sheba("IR12"), "")
        self.assertEqual(normalize_sheba(""), "")

    def test_card_bank_and_sheba_env(self) -> None:
        from gamas.config import from_env

        env = {"PAYMENT_CARD_BANK": "ملت", "PAYMENT_BANK_NAME": "old", "PAYMENT_SHEBA": "IR820540102680020817909002",
               "PAYMENT_METHODS": "card"}
        with mock.patch.dict(os.environ, env, clear=True):
            settings = from_env(env_file="/nonexistent")
        self.assertEqual(settings.payment_bank_name, "ملت")
        self.assertEqual(settings.payment_sheba, "IR820540102680020817909002")
        self.assertEqual(settings.payment_methods, ("card",))
        with mock.patch.dict(os.environ, {"PAYMENT_BANK_NAME": "old"}, clear=True):
            self.assertEqual(from_env(env_file="/nonexistent").payment_bank_name, "old")

    def test_receipt_fields(self) -> None:
        now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
        values, error = parse_receipt_fields(
            {"reference": " ۱۲۳ ۴۵۶ ", "card_last4": "٠١٢٣", "paid_at": "2026-12-24T14:30:00+03:30"}, now
        )
        self.assertIsNone(error)
        self.assertEqual(values, {"reference": "123456", "card_last4": "0123", "paid_at": "2026-12-24T11:00:00+00:00"})
        self.assertEqual(parse_receipt_fields({}, now), ({"reference": None, "card_last4": None, "paid_at": None}, None))
        self.assertEqual(parse_receipt_fields({"paid_at": "2026-10-01T00:00:00Z"}, now)[1], "invalid_paid_at")

    def test_multipart_rejects_repeated_fields(self) -> None:
        body = (
            f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="a"\r\n\r\n1\r\n'
            f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="a"\r\n\r\n2\r\n--{BOUNDARY}--\r\n'
        ).encode()
        with self.assertRaises(MultipartError):
            parse_multipart(f"multipart/form-data; boundary={BOUNDARY}", body)
        with self.assertRaises(MultipartError):
            parse_multipart("text/plain", b"x")

    def test_multipart_keeps_binary_payloads_byte_exact(self) -> None:
        data = os.urandom(50_000) + b"\r\n--" + os.urandom(100)
        form = parse_multipart(f"multipart/form-data; boundary={BOUNDARY}", _multipart(data))
        self.assertEqual(form.files["receipt"][2], data)

    def test_store_and_read_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "receipts"
            stored = store_receipt_upload(root, 7, _png_bytes(), max_bytes=100_000)
            self.assertIsNotNone(stored)
            assert stored is not None
            path, digest = stored
            self.assertEqual(len(digest), 64)
            self.assertTrue(read_receipt_for_review(root, str(path), max_bytes=100_000))
            self.assertIsNone(read_receipt_for_review(root, str(Path(directory) / "x.jpg"), max_bytes=100_000))
            self.assertIsNone(read_receipt_for_review(root, None, max_bytes=100_000))
            self.assertIsNone(store_receipt_upload(root, 8, b"not an image", max_bytes=100_000))
            self.assertEqual(len(list(root.glob("*"))), 1)


if __name__ == "__main__":
    unittest.main()
