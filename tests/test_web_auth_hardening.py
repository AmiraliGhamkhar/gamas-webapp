"""Security hardening for the web authentication layer.

Where ``test_web_auth.py`` proves the happy paths and the basic contract, this
suite attacks the same surface: OTP replay and brute force, resend abuse,
concurrent verification races, session fixation, session revocation after
recovery, unauthenticated access, per-IP budgets, and the promise that a code
never appears in an API response or in plaintext storage. The WSGI harness
(``Browser``/``call``) is shared with ``test_web_auth`` so both suites drive
the exact same application.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from gamas_bot import web_auth
from gamas_bot.db import Database
from gamas_bot.webapp_api import (
    AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE,
    AUTH_OTP_POSTS_PER_IP_PER_MINUTE,
    make_wsgi_app,
)
from tests.support import make_settings
from tests.test_web_auth import (
    CSRF_COOKIE,
    REG_BODY,
    SESSION_COOKIE,
    Browser,
    RecordingSender,
    call,
)

RECOVERY = "password_reset"
VERIFY = "email_verification"


class _AuthHarness(unittest.TestCase):
    """A fresh app, database and delivery recorder per test."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.settings = make_settings(db_path=root / "web.db", temp_dir=root / "tmp")
        self.sender = RecordingSender()
        self.app = make_wsgi_app(self.settings, otp_sender=self.sender)
        self.browser = Browser(self.app)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _bootstrap(self, browser: Browser | None = None) -> None:
        browser = browser or self.browser
        response = browser.get("/api/v1/auth/session")
        self.assertEqual(response.code, 200)

    def _register(self) -> None:
        self._bootstrap()
        created = self.browser.post("/api/v1/auth/register", REG_BODY)
        self.assertEqual(created.code, 201)

    def _request_recovery(self) -> str:
        self._bootstrap()
        asked = self.browser.post(
            "/api/v1/auth/password/recovery", {"email": REG_BODY["email"]}
        )
        self.assertEqual(asked.code, 202)
        return self.sender.code_for(RECOVERY, "sara@example.com")

    def _db_rows(self, sql: str, params: tuple = ()) -> list:
        db = Database(self.settings.db_path)

        async def _read() -> list:
            await db.connect()
            try:
                rows = await db.db.execute_fetchall(sql, params)
                return list(rows)
            finally:
                await db.close()

        return asyncio.run(_read())


class OtpLifecycleHardeningTests(_AuthHarness):
    def test_reused_code_cannot_verify_again(self) -> None:
        self._register()
        code = self.sender.code_for(VERIFY, "sara@example.com")
        first = self.browser.post(
            "/api/v1/auth/verify/email", {"email": REG_BODY["email"], "code": code}
        )
        self.assertEqual(first.code, 200)
        replay = self.browser.post(
            "/api/v1/auth/verify/email", {"email": REG_BODY["email"], "code": code}
        )
        self.assertEqual(replay.code, 400)
        self.assertEqual(replay.json["error"], "invalid_code")
        # The account is still verified; the replay changed nothing.
        restore = self.browser.get("/api/v1/auth/session")
        self.assertTrue(restore.json["user"]["email_verified"])

    def test_brute_force_burns_the_code(self) -> None:
        self._register()
        self.browser.post("/api/v1/auth/logout", {})
        self._bootstrap()
        code = self._request_recovery()
        wrong = {"email": REG_BODY["email"], "code": "000000"}
        for _ in range(web_auth.OTP_MAX_ATTEMPTS):
            attempt = self.browser.post("/api/v1/auth/password/recovery/verify", wrong)
            self.assertEqual(attempt.code, 400)
        # The correct code is worthless once the attempt budget is spent.
        burned = self.browser.post(
            "/api/v1/auth/password/recovery/verify",
            {"email": REG_BODY["email"], "code": code},
        )
        self.assertEqual(burned.code, 400)
        self.assertEqual(burned.json["error"], "invalid_code")

    def test_resend_cooldown_suppresses_extra_codes(self) -> None:
        self._register()
        self.assertEqual(
            len([m for m in self.sender.messages if m["purpose"] == VERIFY]), 1
        )
        resend = self.browser.post(
            "/api/v1/auth/verify/email/resend", {"email": REG_BODY["email"]}
        )
        self.assertEqual(resend.code, 202)
        # Accepted (no enumeration signal) but no second code left the system.
        self.assertEqual(
            len([m for m in self.sender.messages if m["purpose"] == VERIFY]), 1
        )
        # An unknown email answers identically and sends nothing at all.
        ghost = self.browser.post(
            "/api/v1/auth/verify/email/resend", {"email": "ghost@example.com"}
        )
        self.assertEqual(ghost.code, resend.code)
        self.assertEqual(ghost.json, resend.json)

    def test_account_issue_budget_caps_code_floods(self) -> None:
        self._register()
        # Bypass only the resend cooldown, as a determined abuser would by
        # spacing requests; the hourly budget must still hold.
        async def _flood() -> tuple[int, int]:
            db = Database(self.settings.db_path)
            await db.connect()
            created = 0
            try:
                for _ in range(web_auth.OTP_MAX_ISSUES_PER_HOUR + 3):
                    outcome = await web_auth.issue_otp(
                        db,
                        purpose=RECOVERY,
                        identifier="sara@example.com",
                        sender=self.sender,
                        cooldown=False,
                    )
                    created += int(outcome.created)
            finally:
                await db.close()
            return created, web_auth.OTP_MAX_ISSUES_PER_HOUR

        created, budget = asyncio.run(_flood())
        self.assertEqual(created, budget)

    def test_concurrent_verification_consumes_the_code_once(self) -> None:
        self._register()
        code = self.sender.code_for(VERIFY, "sara@example.com")
        # Real per-request connections so the read/claim interleaving is
        # possible; single use must hold regardless.
        with mock.patch.dict(os.environ, {"GAMAS_DB_REUSE": "0"}):
            cookies = dict(self.browser.cookies)
            headers = {"X-CSRF-Token": self.browser.csrf}
            results: list[int] = []
            lock = threading.Lock()
            barrier = threading.Barrier(4)

            def _verify() -> None:
                barrier.wait()
                response = call(
                    self.app,
                    "POST",
                    "/api/v1/auth/verify/email",
                    body={"email": REG_BODY["email"], "code": code},
                    cookies=cookies,
                    headers=headers,
                )
                with lock:
                    results.append(response.code)

            threads = [threading.Thread(target=_verify) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
        self.assertEqual(sorted(results), [200, 400, 400, 400])

    def test_otp_code_never_appears_in_responses_or_plaintext_storage(self) -> None:
        captured: list[bytes] = []

        def _capture(response) -> object:
            captured.append(response.body)
            return response

        self._bootstrap()
        _capture(self.browser.post("/api/v1/auth/register", REG_BODY))
        code = self.sender.code_for(VERIFY, "sara@example.com")
        self.browser.post("/api/v1/auth/logout", {})
        self._bootstrap()
        _capture(
            self.browser.post("/api/v1/auth/password/recovery", {"email": REG_BODY["email"]})
        )
        reset_code = self.sender.code_for(RECOVERY, "sara@example.com")
        _capture(
            self.browser.post(
                "/api/v1/auth/password/recovery/verify",
                {"email": REG_BODY["email"], "code": reset_code},
            )
        )
        for response_body in captured:
            text = response_body.decode("utf-8", "replace")
            self.assertNotIn(code, text)
            self.assertNotIn(reset_code, text)
        # Storage holds scrypt digests only — never the code itself.
        rows = self._db_rows("SELECT * FROM web_otp_codes")
        self.assertTrue(rows)
        for row in rows:
            for value in dict(row).values():
                if isinstance(value, str):
                    self.assertNotIn(code, value)
                    self.assertNotIn(reset_code, value)
        self.assertTrue(self._db_rows("SELECT 1 FROM web_otp_codes WHERE code_hash = ?", (code,)) == [])


class SessionHardeningTests(_AuthHarness):
    def test_login_rotates_the_session_and_revokes_the_presented_one(self) -> None:
        self._register()
        presented_token = self.browser.cookies[SESSION_COOKIE]
        self.assertNotEqual(presented_token, "")
        # Log in again while the old session is still live: the request
        # presents it, and authentication must rotate it out of existence.
        logged_in = self.browser.post(
            "/api/v1/auth/login",
            {"email": REG_BODY["email"], "password": REG_BODY["password"]},
        )
        self.assertEqual(logged_in.code, 200)
        rotated = self.browser.cookies[SESSION_COOKIE]
        self.assertNotEqual(rotated, presented_token)
        # The pre-authentication (planted) session is dead: fixation fails.
        dead = call(
            self.app,
            "GET",
            "/api/v1/auth/session",
            cookies={SESSION_COOKIE: presented_token},
        )
        self.assertFalse(dead.json["authenticated"])
        self.assertTrue(dead.json["session_expired"])
        # The rotated session works.
        alive = call(
            self.app,
            "GET",
            "/api/v1/auth/session",
            cookies={SESSION_COOKIE: rotated},
        )
        self.assertTrue(alive.json["authenticated"])

    def test_password_reset_revokes_every_session(self) -> None:
        self._register()
        session_a = self.browser.cookies[SESSION_COOKIE]
        second = Browser(self.app)
        self._bootstrap(second)
        login_b = second.post(
            "/api/v1/auth/login",
            {"email": REG_BODY["email"], "password": REG_BODY["password"]},
        )
        self.assertEqual(login_b.code, 200)
        session_b = second.cookies[SESSION_COOKIE]

        recovery = Browser(self.app)
        self._bootstrap(recovery)
        recovery.post("/api/v1/auth/password/recovery", {"email": REG_BODY["email"]})
        code = self.sender.code_for(RECOVERY, "sara@example.com")
        verified = recovery.post(
            "/api/v1/auth/password/recovery/verify",
            {"email": REG_BODY["email"], "code": code},
        )
        reset_token = verified.json["reset_token"]
        reset = recovery.post(
            "/api/v1/auth/password/reset",
            {"reset_token": reset_token, "password": "recovered-pass-9"},
        )
        self.assertEqual(reset.code, 200)

        for token in (session_a, session_b):
            response = call(
                self.app,
                "GET",
                "/api/v1/auth/session",
                cookies={SESSION_COOKIE: token},
            )
            self.assertFalse(response.json["authenticated"])
            self.assertTrue(response.json["session_expired"])
            me = call(
                self.app,
                "GET",
                "/api/v1/me",
                cookies={SESSION_COOKIE: token},
            )
            self.assertEqual(me.code, 401)

    def test_unauthenticated_access_is_refused(self) -> None:
        self._bootstrap()
        for path in ("/api/v1/me", "/api/v1/me/credits", "/api/v1/jobs"):
            response = call(self.app, "GET", path, cookies={CSRF_COOKIE: self.browser.csrf})
            self.assertEqual(response.code, 401, path)
            self.assertEqual(response.json["error"], "authentication_required")

    def test_logout_is_idempotent_and_terminates_the_session(self) -> None:
        self._register()
        token = self.browser.cookies[SESSION_COOKIE]
        first = self.browser.post("/api/v1/auth/logout", {})
        self.assertEqual(first.code, 200)
        gone = call(
            self.app, "GET", "/api/v1/auth/session", cookies={SESSION_COOKIE: token}
        )
        self.assertFalse(gone.json["authenticated"])
        # Repeating the call with a fresh CSRF pair is harmless (idempotent).
        self._bootstrap()
        second = self.browser.post("/api/v1/auth/logout", {})
        self.assertEqual(second.code, 200)
        self.assertEqual(second.json, {"ok": True})


class PerIpRateLimitTests(_AuthHarness):
    def test_otp_endpoint_budget_trips_for_one_ip_only(self) -> None:
        self._bootstrap()
        cookies = {CSRF_COOKIE: self.browser.csrf}
        headers = {"X-CSRF-Token": self.browser.csrf}
        body = {"email": "ghost@example.com"}
        codes: list[int] = []
        for _ in range(AUTH_OTP_POSTS_PER_IP_PER_MINUTE):
            response = call(
                self.app,
                "POST",
                "/api/v1/auth/password/recovery",
                body=body,
                cookies=cookies,
                headers=headers,
                remote_addr="203.0.113.7",
            )
            codes.append(response.code)
        blocked = call(
            self.app,
            "POST",
            "/api/v1/auth/password/recovery",
            body=body,
            cookies=cookies,
            headers=headers,
            remote_addr="203.0.113.7",
        )
        self.assertEqual(set(codes), {202})
        self.assertEqual(blocked.code, 429)
        self.assertEqual(blocked.json["error"], "rate_limited")
        # A different client is unaffected.
        other = call(
            self.app,
            "POST",
            "/api/v1/auth/password/recovery",
            body=body,
            cookies=cookies,
            headers=headers,
            remote_addr="203.0.113.8",
        )
        self.assertEqual(other.code, 202)

    def test_credential_endpoint_budget_trips(self) -> None:
        self._bootstrap()
        cookies = {CSRF_COOKIE: self.browser.csrf}
        headers = {"X-CSRF-Token": self.browser.csrf}
        codes: list[int] = []
        for _ in range(AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE):
            response = call(
                self.app,
                "POST",
                "/api/v1/auth/logout",
                body={},
                cookies=cookies,
                headers=headers,
                remote_addr="198.51.100.4",
            )
            codes.append(response.code)
        blocked = call(
            self.app,
            "POST",
            "/api/v1/auth/logout",
            body={},
            cookies=cookies,
            headers=headers,
            remote_addr="198.51.100.4",
        )
        self.assertEqual(set(codes), {200})
        self.assertEqual(blocked.code, 429)

    def test_session_restoration_is_never_rate_limited(self) -> None:
        self._bootstrap()
        for _ in range(AUTH_OTP_POSTS_PER_IP_PER_MINUTE * 2):
            response = call(
                self.app,
                "GET",
                "/api/v1/auth/session",
                remote_addr="192.0.2.55",
            )
            self.assertEqual(response.code, 200)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
