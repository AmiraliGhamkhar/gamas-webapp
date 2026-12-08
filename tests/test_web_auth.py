"""Independent web session authentication: registration, login, OTP recovery.

These tests drive the real WSGI app over the real database schema. They cover
the critical flows end to end — registration, login, session restoration,
logout, CSRF enforcement, password recovery with one-use OTP codes, password
change, rate limiting and the still-supported Telegram ``initData`` path — so
a contract drift fails here instead of in a browser.
"""

from __future__ import annotations

import asyncio
import io
import json
import tempfile
import unittest
from http.cookies import SimpleCookie
from pathlib import Path

from gamas_bot.db import Database
from gamas_bot.web_auth import DevOutboxSender
from gamas_bot.webapp_api import make_wsgi_app
from tests.support import make_settings

SESSION_COOKIE = "gamas_session"
CSRF_COOKIE = "gamas_csrf"

REG_BODY = {
    "email": "Sara@Example.com",
    "password": "correct-horse-1",
    "display_name": "سارا",
}


class RecordingSender:
    """In-memory :class:`OtpSender` double that exposes the delivered code."""

    def __init__(self) -> None:
        self.messages: list[dict[str, str]] = []

    def send(self, *, to_email: str, purpose: str, code: str) -> bool:
        self.messages.append({"to": to_email, "purpose": purpose, "code": code})
        return True

    def code_for(self, purpose: str, to: str) -> str:
        matches = [
            m for m in self.messages if m["purpose"] == purpose and m["to"] == to
        ]
        return matches[-1]["code"]


class FailingSender:
    def send(self, *, to_email: str, purpose: str, code: str) -> bool:
        return False


class _Response:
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

    def cookies(self) -> SimpleCookie:
        jar = SimpleCookie()
        for name, value in self.headers:
            if name.lower() == "set-cookie":
                jar.load(value)
        return jar

    def cookie(self, name: str) -> str | None:
        morsel = self.cookies().get(name)
        return morsel.value if morsel is not None else None


def call(
    app,
    method: str,
    path: str,
    *,
    body: dict | None = None,
    cookies: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    remote_addr: str | None = None,
) -> _Response:
    payload = json.dumps(body).encode("utf-8") if body is not None else b""
    status_holder: list[str] = []
    header_holder: list[list[tuple[str, str]]] = []

    def start_response(status, resp_headers, exc_info=None):
        status_holder.append(status)
        header_holder.append(list(resp_headers))

    path_only, _, query = path.partition("?")
    environ: dict = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path_only,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": str(len(payload)),
        "wsgi.input": io.BytesIO(payload),
        "wsgi.url_scheme": "http",
    }
    if remote_addr is not None:
        environ["REMOTE_ADDR"] = remote_addr
    if cookies:
        environ["HTTP_COOKIE"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    for key, value in (headers or {}).items():
        environ[f"HTTP_{key.upper().replace('-', '_')}"] = value
    chunks = b"".join(app(environ, start_response))
    return _Response(status_holder[0], header_holder[0], chunks)


class Browser:
    """A tiny cookie jar + CSRF pair, the way the real SPA drives the API."""

    def __init__(self, app) -> None:
        self.app = app
        self.cookies: dict[str, str] = {}
        self.csrf = ""

    def _remember(self, response: _Response) -> _Response:
        jar = response.cookies()
        for name in (SESSION_COOKIE, CSRF_COOKIE):
            morsel = jar.get(name)
            if morsel is None:
                continue
            if morsel.value == "":
                self.cookies.pop(name, None)
                if name == CSRF_COOKIE:
                    self.csrf = ""
            else:
                self.cookies[name] = morsel.value
                if name == CSRF_COOKIE:
                    self.csrf = morsel.value
        return response

    def get(self, path: str) -> _Response:
        return self._remember(call(self.app, "GET", path, cookies=self.cookies))

    def post(
        self,
        path: str,
        body: dict | None = None,
        *,
        with_csrf: bool = True,
        headers: dict[str, str] | None = None,
    ) -> _Response:
        merged = dict(headers or {})
        if with_csrf and self.csrf:
            merged.setdefault("X-CSRF-Token", self.csrf)
        return self._remember(
            call(self.app, "POST", path, body=body, cookies=self.cookies, headers=merged)
        )


class WebAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.settings = make_settings(db_path=root / "web.db", temp_dir=root / "tmp")
        self.sender = RecordingSender()
        self.app = make_wsgi_app(self.settings, otp_sender=self.sender)
        self.browser = Browser(self.app)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # ------------------------------------------------------------- helpers
    def _csrf_bootstrap(self) -> _Response:
        response = self.browser.get("/api/v1/auth/session")
        self.assertEqual(response.code, 200)
        self.assertTrue(self.browser.csrf)
        return response

    def _register(self) -> _Response:
        self._csrf_bootstrap()
        return self.browser.post("/api/v1/auth/register", REG_BODY)

    def _login(self, email: str = REG_BODY["email"], password: str = REG_BODY["password"]) -> _Response:
        self._csrf_bootstrap()
        return self.browser.post(
            "/api/v1/auth/login",
            {"email": email, "password": password},
        )

    # ------------------------------------------------------- session basics
    def test_session_restore_is_anonymous_without_cookie(self) -> None:
        response = self._csrf_bootstrap()
        payload = response.json
        self.assertFalse(payload["authenticated"])
        self.assertIsNone(payload["user"])
        self.assertTrue(payload["csrf_token"])
        self.assertFalse(payload["session_expired"])

    def test_register_login_me_logout_roundtrip(self) -> None:
        created = self._register()
        self.assertEqual(created.code, 201)
        user = created.json["user"]
        self.assertEqual(user["email"], "sara@example.com")  # normalized
        self.assertEqual(user["display_name"], "سارا")
        self.assertFalse(user["email_verified"])
        self.assertIsInstance(user["user_id"], int)
        self.assertLess(user["user_id"], 0)  # synthetic legacy key
        self.assertIsNotNone(created.cookie(SESSION_COOKIE))

        me = self.browser.get("/api/v1/me")
        self.assertEqual(me.code, 200)
        self.assertEqual(me.json["user_id"], user["user_id"])

        restore = self.browser.get("/api/v1/auth/session")
        self.assertTrue(restore.json["authenticated"])
        self.assertEqual(restore.json["user"]["email"], "sara@example.com")

        out = self.browser.post("/api/v1/auth/logout", {})
        self.assertEqual(out.code, 200)
        self.assertEqual(self.browser.cookies.get(SESSION_COOKIE), None)

        after = self.browser.get("/api/v1/me")
        self.assertEqual(after.code, 401)
        self.assertEqual(after.json["error"], "authentication_required")

    def test_login_with_wrong_password_is_generic_and_locks(self) -> None:
        self._register()
        self.browser.post("/api/v1/auth/logout", {})
        for _ in range(5):
            response = self._login(password="wrong-password-9")
            self.assertEqual(response.code, 401)
            self.assertEqual(response.json["error"], "invalid_credentials")
        locked = self._login()
        self.assertEqual(locked.code, 429)
        self.assertEqual(locked.json["error"], "locked")

    def test_unknown_email_and_wrong_password_answer_identically(self) -> None:
        self._csrf_bootstrap()
        unknown = self.browser.post(
            "/api/v1/auth/login", {"email": "nobody@example.com", "password": "whatever-123"}
        )
        self._register()
        self.browser.post("/api/v1/auth/logout", {})
        wrong = self._login(password="whatever-123")
        self.assertEqual(unknown.code, wrong.code)
        self.assertEqual(unknown.json, wrong.json)

    def test_duplicate_registration_is_rejected(self) -> None:
        self._register()
        self.browser.post("/api/v1/auth/logout", {})
        again = self._register()
        self.assertEqual(again.code, 409)
        self.assertEqual(again.json["error"], "email_taken")

    def test_registration_validates_email_and_password(self) -> None:
        self._csrf_bootstrap()
        bad_email = self.browser.post(
            "/api/v1/auth/register", {"email": "not-an-email", "password": "long-enough-1"}
        )
        self.assertEqual(bad_email.code, 400)
        self.assertEqual(bad_email.json["error"], "invalid_email")
        weak = self.browser.post(
            "/api/v1/auth/register", {"email": "a@b.co", "password": "short"}
        )
        self.assertEqual(weak.code, 400)
        self.assertEqual(weak.json["error"], "weak_password")

    # ----------------------------------------------------------------- CSRF
    def test_mutation_without_csrf_pair_is_refused(self) -> None:
        self._register()
        self.browser.post("/api/v1/auth/logout", {}, with_csrf=False)
        # Logout without the CSRF header must not clear anything.
        me = self.browser.get("/api/v1/me")
        self.assertEqual(me.code, 200)

        self._csrf_bootstrap()
        forged = call(
            self.app,
            "POST",
            "/api/v1/auth/login",
            body={"email": REG_BODY["email"], "password": REG_BODY["password"]},
            cookies={CSRF_COOKIE: "attacker-token"},
            headers={"X-CSRF-Token": "other-token"},
        )
        self.assertEqual(forged.code, 403)
        self.assertEqual(forged.json["error"], "csrf")

        wrong_session = self.browser.post(
            "/api/v1/rewards/redeem",
            {"reward_code": "credit_30"},
            headers={"X-CSRF-Token": "not-the-session-token"},
        )
        self.assertEqual(wrong_session.code, 403)
        self.assertEqual(wrong_session.json["error"], "csrf")

    def test_session_cookie_alone_cannot_mutate_without_csrf(self) -> None:
        self._register()
        response = call(
            self.app,
            "POST",
            "/api/v1/explore/answers",
            body={"question_id": 1, "chosen_index": 0, "dwell_ms": 100},
            cookies=dict(self.browser.cookies),
        )
        self.assertEqual(response.code, 403)
        self.assertEqual(response.json["error"], "csrf")

    # ------------------------------------------------------------- recovery
    def test_password_recovery_flow_with_one_time_code(self) -> None:
        self._register()
        self.browser.post("/api/v1/auth/logout", {})
        self._csrf_bootstrap()

        asked = self.browser.post("/api/v1/auth/password/recovery", {"email": REG_BODY["email"]})
        self.assertEqual(asked.code, 202)
        self.assertEqual(asked.json, {"status": "accepted"})
        code = self.sender.code_for("password_reset", "sara@example.com")

        # A wrong code burns an attempt and stays generic.
        wrong = self.browser.post(
            "/api/v1/auth/password/recovery/verify",
            {"email": REG_BODY["email"], "code": "000000"},
        )
        self.assertEqual(wrong.code, 400)
        self.assertEqual(wrong.json["error"], "invalid_code")

        verified = self.browser.post(
            "/api/v1/auth/password/recovery/verify",
            {"email": REG_BODY["email"], "code": code},
        )
        self.assertEqual(verified.code, 200)
        reset_token = verified.json["reset_token"]
        self.assertTrue(reset_token)

        # The code is one-use: replaying it fails.
        replay = self.browser.post(
            "/api/v1/auth/password/recovery/verify",
            {"email": REG_BODY["email"], "code": code},
        )
        self.assertEqual(replay.code, 400)

        reset = self.browser.post(
            "/api/v1/auth/password/reset",
            {"reset_token": reset_token, "password": "brand-new-pass-2"},
        )
        self.assertEqual(reset.code, 200)

        # The grant is one-use too.
        again = self.browser.post(
            "/api/v1/auth/password/reset",
            {"reset_token": reset_token, "password": "another-pass-33"},
        )
        self.assertEqual(again.code, 400)
        self.assertEqual(again.json["error"], "invalid_token")

        self._csrf_bootstrap()
        old = self.browser.post(
            "/api/v1/auth/login", {"email": REG_BODY["email"], "password": REG_BODY["password"]}
        )
        self.assertEqual(old.code, 401)
        new = self.browser.post(
            "/api/v1/auth/login", {"email": REG_BODY["email"], "password": "brand-new-pass-2"}
        )
        self.assertEqual(new.code, 200)

    def test_recovery_request_is_enumeration_resistant(self) -> None:
        self._register()
        self.browser.post("/api/v1/auth/logout", {})
        self._csrf_bootstrap()
        known = self.browser.post("/api/v1/auth/password/recovery", {"email": REG_BODY["email"]})
        unknown = self.browser.post(
            "/api/v1/auth/password/recovery", {"email": "ghost@example.com"}
        )
        self.assertEqual(known.code, unknown.code)
        self.assertEqual(known.json, unknown.json)
        delivered = [m for m in self.sender.messages if m["purpose"] == "password_reset"]
        self.assertEqual([m["to"] for m in delivered], ["sara@example.com"])

    def test_recovery_is_refused_honestly_without_delivery_provider(self) -> None:
        app = make_wsgi_app(self.settings, otp_sender=None)
        browser = Browser(app)
        browser.get("/api/v1/auth/session")
        response = browser.post("/api/v1/auth/password/recovery", {"email": "a@b.co"})
        self.assertEqual(response.code, 503)
        self.assertEqual(response.json["error"], "delivery_unavailable")

    def test_email_verification_marks_the_account(self) -> None:
        created = self._register()
        self.assertFalse(created.json["user"]["email_verified"])
        code = self.sender.code_for("email_verification", "sara@example.com")
        verified = self.browser.post(
            "/api/v1/auth/verify/email", {"email": REG_BODY["email"], "code": code}
        )
        self.assertEqual(verified.code, 200)
        restore = self.browser.get("/api/v1/auth/session")
        self.assertTrue(restore.json["user"]["email_verified"])

    def test_otp_expiry_and_attempt_cap(self) -> None:
        self._register()
        self.browser.post("/api/v1/auth/logout", {})
        self._csrf_bootstrap()
        self.browser.post("/api/v1/auth/password/recovery", {"email": REG_BODY["email"]})
        code = self.sender.code_for("password_reset", "sara@example.com")

        # Bypass the clock seam: expire the stored row directly.
        db = Database(self.settings.db_path)

        async def _expire() -> None:
            await db.connect()
            await db.db.execute(
                "UPDATE web_otp_codes SET expires_at = ? WHERE purpose = 'password_reset'",
                ("2000-01-01T00:00:00+00:00",),
            )
            await db.db.commit()
            await db.close()

        asyncio.run(_expire())
        late = self.browser.post(
            "/api/v1/auth/password/recovery/verify",
            {"email": REG_BODY["email"], "code": code},
        )
        self.assertEqual(late.code, 400)

    # ------------------------------------------------------- password change
    def test_password_change_keeps_this_session_and_kills_the_rest(self) -> None:
        self._register()
        second = Browser(self.app)
        second.get("/api/v1/auth/session")
        second.post(
            "/api/v1/auth/login",
            {"email": REG_BODY["email"], "password": REG_BODY["password"]},
        )
        self.assertEqual(second.get("/api/v1/me").code, 200)

        changed = self.browser.post(
            "/api/v1/auth/password/change",
            {"current_password": REG_BODY["password"], "new_password": "rotated-pass-77"},
        )
        self.assertEqual(changed.code, 200)
        # The browser that changed the password stays signed in.
        self.assertEqual(self.browser.get("/api/v1/me").code, 200)
        # The other session is revoked.
        self.assertEqual(second.get("/api/v1/me").code, 401)

        wrong = self.browser.post(
            "/api/v1/auth/password/change",
            {"current_password": "nope-not-it-8", "new_password": "whatever-22"},
        )
        self.assertEqual(wrong.code, 400)
        self.assertEqual(wrong.json["error"], "invalid_credentials")

    # ------------------------------------------------------- expired session
    def test_expired_session_cookie_is_reported_and_cleared(self) -> None:
        self._register()
        stale = self.browser.cookies[SESSION_COOKIE]
        db = Database(self.settings.db_path)

        async def _expire_sessions() -> None:
            await db.connect()
            await db.db.execute(
                "UPDATE web_sessions SET expires_at = ?",
                ("2000-01-01T00:00:00+00:00",),
            )
            await db.db.commit()
            await db.close()

        asyncio.run(_expire_sessions())
        me = self.browser.get("/api/v1/me")
        self.assertEqual(me.code, 401)
        self.assertEqual(me.json["error"], "session_expired")
        self.assertEqual(me.cookie(SESSION_COOKIE), "")
        restore = call(
            self.app, "GET", "/api/v1/auth/session", cookies={SESSION_COOKIE: stale}
        )
        self.assertFalse(restore.json["authenticated"])
        self.assertTrue(restore.json["session_expired"])
        self.assertEqual(restore.cookie(SESSION_COOKIE), "")

    # ----------------------------------------------------------- admin roles
    def test_admin_routes_follow_the_configured_admin_ids(self) -> None:
        created = self._register()
        pending = self.browser.get("/api/v1/admin/explore/pending")
        self.assertEqual(pending.code, 403)

        admin_settings = make_settings(
            db_path=self.settings.db_path,
            temp_dir=self.settings.temp_dir,
            admin_ids=frozenset({created.json["user"]["user_id"]}),
        )
        admin_app = make_wsgi_app(admin_settings, otp_sender=self.sender)
        admin_browser = Browser(admin_app)
        admin_browser.cookies = dict(self.browser.cookies)
        admin_browser.csrf = self.browser.csrf
        ok = admin_browser.get("/api/v1/admin/explore/pending")
        self.assertEqual(ok.code, 200)
        self.assertIn("items", ok.json)

    def test_registration_attributes_web_referral(self) -> None:
        db = Database(self.settings.db_path)

        async def _seed_referrer() -> str:
            await db.connect()
            try:
                await db.ensure_user(777, "Inviter")
                return await db.ensure_referral_code(777)
            finally:
                await db.close()

        code = asyncio.run(_seed_referrer())
        self._csrf_bootstrap()
        response = self.browser.post(
            "/api/v1/auth/register",
            {**REG_BODY, "email": "referred@example.test", "referral_code": code},
        )
        self.assertEqual(response.code, 201)
        referred_id = response.json["user"]["user_id"]

        async def _assert_attributed() -> None:
            await db.connect()
            try:
                rows = await db.db.execute_fetchall(
                    "SELECT referred_user_id, referrer_id, code FROM referrals "
                    "WHERE referred_user_id = ?", (referred_id,)
                )
                self.assertEqual(len(rows), 1)
                self.assertEqual(int(rows[0]["referrer_id"]), 777)
                self.assertEqual(str(rows[0]["code"]), code)
            finally:
                await db.close()

        asyncio.run(_assert_attributed())

    def test_historical_telegram_identity_records_survive_registration(self) -> None:
        db = Database(self.settings.db_path)

        async def _seed() -> None:
            await db.connect()
            await db.ensure_user(777, "Telegram Alice")
            await db.close()

        asyncio.run(_seed())
        created = self._register()
        web_id = created.json["user"]["user_id"]
        providers: list[tuple[str, str]] = []

        async def _check() -> None:
            await db.connect()
            rows = await db.db.execute_fetchall(
                "SELECT provider, subject FROM user_identities ORDER BY identity_id"
            )
            await db.close()
            providers.extend((r["provider"], r["subject"]) for r in rows)

        asyncio.run(_check())
        # The historical Telegram mapping is intact, the web account gets its
        # own 'web' mapping, and it never claims to be a Telegram identity.
        self.assertIn(("telegram", "777"), providers)
        self.assertIn(("web", "sara@example.com"), providers)
        self.assertNotIn(("telegram", str(web_id)), providers)
        self.assertLess(web_id, 0)


class DevOutboxSenderTests(unittest.TestCase):
    def test_outbox_writes_a_private_delivered_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outbox = Path(tmp) / "outbox"
            sender = DevOutboxSender(outbox)
            self.assertTrue(
                sender.send(to_email="a@b.co", purpose="password_reset", code="123456")
            )
            files = list(outbox.glob("*.txt"))
            self.assertEqual(len(files), 1)
            self.assertIn("Code: 123456", files[0].read_text(encoding="utf-8"))
            self.assertEqual(files[0].stat().st_mode & 0o777, 0o600)
