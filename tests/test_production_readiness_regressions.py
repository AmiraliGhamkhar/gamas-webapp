"""Regression tests for findings identified in the PROMPT 12 production readiness audit."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import hmac
import io
import json
import os
import stat
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from gamas_bot import telegram_auth, web_auth, webapp_api
from gamas_bot.config import Settings
from gamas_bot.db import Database
from gamas_bot.db_blog import BlogError, slugify
from gamas_bot.db_jobs import LeaseLostError
from gamas_bot.job_service import JobSubmissionService
from gamas_bot.job_worker import sync_plans_from_settings
from gamas_bot.study_storage import save_private_asset
from tests.support import make_settings as _base_make_settings


class _WsgiResponse:
    def __init__(self, status: str, headers: list[tuple[str, str]], body: bytes) -> None:
        self.status = status
        self.code = int(status.split(" ", 1)[0])
        self.headers = headers
        self.body = body
        self.cookies: dict[str, str] = {}
        for k, v in headers:
            if k.lower() == "set-cookie":
                jar = SimpleCookie()
                jar.load(v)
                for name, morsel in jar.items():
                    self.cookies[name] = morsel.value

    def header(self, name: str) -> str | None:
        target = name.lower()
        for k, v in self.headers:
            if k.lower() == target:
                return v
        return None

    @property
    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


def _wsgi_call(
    app: Any,
    method: str,
    path: str,
    *,
    body: Any = None,
    query: str = "",
    headers: dict[str, str] | None = None,
    cookies: dict[str, str] | None = None,
    raw_path_info: str | None = None,
    remote_addr: str = "127.0.0.1",
) -> _WsgiResponse:
    raw_body = b""
    content_type = ""
    if body is not None:
        raw_body = json.dumps(body).encode("utf-8")
        content_type = "application/json"
    env: dict[str, Any] = {
        "REQUEST_METHOD": method,
        "PATH_INFO": raw_path_info if raw_path_info is not None else path,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": str(len(raw_body)),
        "CONTENT_TYPE": content_type,
        "SERVER_NAME": "example.test",
        "SERVER_PORT": "443",
        "REMOTE_ADDR": remote_addr,
        "wsgi.url_scheme": "https",
        "wsgi.input": io.BytesIO(raw_body),
        "wsgi.errors": io.StringIO(),
    }
    if cookies:
        env["HTTP_COOKIE"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    for k, v in (headers or {}).items():
        env[f"HTTP_{k.upper().replace('-', '_')}"] = v
    captured: dict[str, Any] = {}

    def start_response(status: str, resp_headers: list[tuple[str, str]], _exc: Any = None) -> None:
        captured["status"] = status
        captured["headers"] = list(resp_headers)

    iterable = app(env, start_response)
    try:
        chunks = list(iterable)
    finally:
        close = getattr(iterable, "close", None)
        if callable(close):
            close()
    return _WsgiResponse(captured["status"], captured["headers"], b"".join(chunks))


def _make_settings(
    tmp: Path, *, admin_ids: set[int] | None = None, bot_token: str = ""
) -> Settings:
    return _base_make_settings(
        db_path=tmp / "gamas.db",
        temp_dir=tmp / "tmp",
        admin_ids=admin_ids or set(),
        bot_token=bot_token,
        api_id=0,
        api_hash="",
    )


class _RecordingOtpSender:
    def __init__(self, *, should_fail: bool = False) -> None:
        self.should_fail = should_fail
        self.sent: list[tuple[str, str, str]] = []

    def send(self, *, to_email: str, purpose: str, code: str) -> bool:
        if self.should_fail:
            raise RuntimeError("smtp down")
        self.sent.append((purpose, to_email, code))
        return True


class ProductionReadinessRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.dist = self.root / "dist"
        self.dist.mkdir(parents=True, exist_ok=True)
        (self.dist / "index.html").write_text("<!doctype html><html><body>ok</body></html>", encoding="utf-8")
        self.otp = _RecordingOtpSender()
        self.settings = _make_settings(self.root, admin_ids={999001})
        asyncio.run(self._init_db())
        self.app = webapp_api.make_wsgi_app(
            settings=self.settings,
            miniapp_dist=self.dist,
            root_spa=True,
            otp_sender=self.otp,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    async def _init_db(self) -> None:
        db = Database(self.settings.db_path)
        await db.connect()
        await db.close()

    def _register_and_login(
        self, email: str = "alice@example.com", password: str = "StrongPass!2026", display_name: str = "آلیس"
    ) -> tuple[dict[str, str], str, int]:
        boot = _wsgi_call(self.app, "GET", "/api/v1/auth/session")
        csrf = boot.cookies[web_auth.CSRF_COOKIE]
        reg = _wsgi_call(
            self.app,
            "POST",
            "/api/v1/auth/register",
            body={"email": email, "password": password, "display_name": display_name},
            cookies={web_auth.CSRF_COOKIE: csrf},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(reg.code, 201, reg.body)
        cookies = {
            web_auth.SESSION_COOKIE: reg.cookies[web_auth.SESSION_COOKIE],
            web_auth.CSRF_COOKIE: reg.cookies[web_auth.CSRF_COOKIE],
        }
        return cookies, reg.cookies[web_auth.CSRF_COOKIE], int(reg.json["user"]["user_id"])

    # F-01: Ban enforcement across sessions, login, admin API, packs, rewards
    def test_ban_revokes_session_blocks_login_and_mutating_endpoints(self) -> None:
        cookies, csrf, uid = self._register_and_login("banned@example.com")

        async def _ban() -> None:
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                await db.set_banned(uid, True)
                rows = list(
                    await db.db.execute_fetchall(
                        "SELECT COUNT(*) FROM web_sessions WHERE user_id = ? AND revoked_at IS NULL",
                        (uid,),
                    )
                )
                self.assertEqual(int(rows[0][0]), 0)
            finally:
                await db.close()

        asyncio.run(_ban())

        # Existing session rejected immediately.
        me = _wsgi_call(self.app, "GET", "/api/v1/me", cookies=cookies)
        self.assertEqual(me.code, 401)

        # Password re-login returns 403 user_banned.
        boot = _wsgi_call(self.app, "GET", "/api/v1/auth/session")
        anon_csrf = boot.cookies[web_auth.CSRF_COOKIE]
        login = _wsgi_call(
            self.app,
            "POST",
            "/api/v1/auth/login",
            body={"email": "banned@example.com", "password": "StrongPass!2026"},
            cookies={web_auth.CSRF_COOKIE: anon_csrf},
            headers={"X-CSRF-Token": anon_csrf},
        )
        self.assertEqual(login.code, 403)
        self.assertEqual(login.json["error"], "user_banned")

        # Even via Telegram initData auth, a banned admin is rejected on /api/v1/admin/*.
        bot_token = "123456:ADMIN_BAN_TOKEN"
        admin_uid = 999001
        admin_settings = _make_settings(self.root, admin_ids={admin_uid}, bot_token=bot_token)
        admin_app = webapp_api.make_wsgi_app(
            settings=admin_settings,
            miniapp_dist=self.dist,
            root_spa=True,
            otp_sender=self.otp,
        )

        async def _ban_admin() -> None:
            db = Database(admin_settings.db_path)
            await db.connect()
            try:
                await db.ensure_user(admin_uid, "Admin")
                await db.set_banned(admin_uid, True)
            finally:
                await db.close()

        asyncio.run(_ban_admin())
        pairs = {
            "auth_date": str(int(time.time())),
            "user": json.dumps({"id": admin_uid, "first_name": "Admin"}, separators=(",", ":")),
        }
        dcs = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
        pairs["hash"] = hmac.new(secret, dcs.encode("utf-8"), hashlib.sha256).hexdigest()
        adm_res = _wsgi_call(
            admin_app,
            "GET",
            "/api/v1/admin/overview",
            headers={"X-Telegram-Init-Data": urlencode(pairs)},
        )
        self.assertEqual(adm_res.code, 403)
        self.assertEqual(adm_res.json["error"], "user_banned")

    def test_banned_telegram_initdata_user_blocked_on_packs_and_rewards(self) -> None:
        bot_token = "123456:TEST_BOT_TOKEN_FOR_AUDIT"
        self.settings = _make_settings(self.root, bot_token=bot_token)
        self.app = webapp_api.make_wsgi_app(
            settings=self.settings,
            miniapp_dist=self.dist,
            root_spa=True,
            otp_sender=self.otp,
        )
        uid = 777123

        async def _setup() -> None:
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                await db.ensure_user(uid, "کاربر مسدود")
                await db.set_banned(uid, True)
            finally:
                await db.close()

        asyncio.run(_setup())

        user_json = json.dumps({"id": uid, "first_name": "Test"}, separators=(",", ":"))
        pairs = {"auth_date": str(int(time.time())), "user": user_json}
        dcs = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
        pairs["hash"] = hmac.new(secret, dcs.encode("utf-8"), hashlib.sha256).hexdigest()
        init_data = urlencode(pairs)

        res_pack = _wsgi_call(
            self.app,
            "POST",
            "/api/packs",
            body={"title": "Pack"},
            headers={"X-Telegram-Init-Data": init_data},
        )
        self.assertEqual(res_pack.code, 403)
        self.assertEqual(res_pack.json["error"], "user_banned")

        res_reward = _wsgi_call(
            self.app,
            "POST",
            "/api/v1/rewards/redeem",
            body={"code": "free_10m"},
            headers={"X-Telegram-Init-Data": init_data},
        )
        self.assertEqual(res_reward.code, 403)
        self.assertEqual(res_reward.json["error"], "user_banned")

    # F-02: Display name preserved across /api/v1/me, /referrals, /packs
    def test_display_name_not_wiped_by_me_or_referrals_or_pack_create(self) -> None:
        cookies, csrf, uid = self._register_and_login("name@example.com", display_name="سارا رضایی")
        for _ in range(2):
            me = _wsgi_call(self.app, "GET", "/api/v1/me", cookies=cookies)
            self.assertEqual(me.code, 200)
        ref = _wsgi_call(self.app, "GET", "/api/v1/me/referrals", cookies=cookies)
        self.assertEqual(ref.code, 200)
        created = _wsgi_call(
            self.app,
            "POST",
            "/api/packs",
            body={"title": "فیزیک ۱"},
            cookies=cookies,
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(created.code, 201)
        sess = _wsgi_call(self.app, "GET", "/api/v1/auth/session", cookies=cookies)
        self.assertEqual(sess.json["user"]["display_name"], "سارا رضایی")

        async def _db_name() -> str:
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                ident = await db.user_identity(uid) or {}
                return str(ident.get("first_name") or "")
            finally:
                await db.close()

        self.assertEqual(asyncio.run(_db_name()), "سارا رضایی")

    # F-03 & F-04: Lease-fenced settlement & unlimited billing status CHECK compliance
    def test_lease_fenced_settlement_and_unlimited_billing_status(self) -> None:
        async def _run() -> None:
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                uid = 5001
                await db.ensure_user(uid, "Ali")
                await db.add_credit(uid, 3600, note="audit_grant")
                svc = JobSubmissionService.from_settings(
                    db, self.settings, text_storage_dir=self.root / "job_inputs"
                )
                adm = await svc.submit_text_booklet(
                    user_id=uid,
                    raw_text="این یک متن نمونه برای بررسی اعتبارسنجی اجاره کارگر است. " * 20,
                    title="تست اجاره",
                    output_formats=["pdf"],
                    idempotency_key="lease-test-1",
                )
                claimed = await db.jobs.claim_next(worker_id="w1", lease_seconds=60.0)
                self.assertIsNotNone(claimed)
                assert claimed is not None
                # Active lease passes
                await db.jobs.assert_lease_active(
                    claimed.job_id,
                    worker_id="w1",
                    lease_token=claimed.lease_token or "",
                )
                # Wrong lease token raises LeaseLostError
                with self.assertRaises(LeaseLostError):
                    await db.jobs.assert_lease_active(
                        claimed.job_id,
                        worker_id="w1",
                        lease_token="wrong-token",
                    )
                # Settlement with stale token raises LeaseLostError without charging!
                before_avail = await db.available_seconds(uid)
                with self.assertRaises(LeaseLostError):
                    await db.settle_hold_for_job(
                        int(claimed.submission_id or 0),
                        60,
                        job_id=claimed.job_id,
                        worker_id="w1",
                        lease_token="wrong-token",
                    )
                self.assertEqual(await db.available_seconds(uid), before_avail)
                self.assertEqual(adm.job.job_id, claimed.job_id)

                # F-04: User reserves a hold, then becomes unlimited before settlement.
                # Previously wrote billing_status='unlimited' which violated SQLite CHECK.
                u_unlim = 5002
                await db.ensure_user(u_unlim, "Unlim")
                await db.add_credit(u_unlim, 3600, note="before_unlim")
                adm2 = await svc.submit_text_booklet(
                    user_id=u_unlim,
                    raw_text="متن کاربر نامحدود برای آزمون محدودیت اسکیما. " * 20,
                    title="تست نامحدود",
                    output_formats=["pdf"],
                    idempotency_key="unlim-test-1",
                )
                self.assertEqual(adm2.job.billing_status, "reserved")
                # Simulate user having is_unlimited = 1 while an active hold row
                # is still unreleased (e.g. concurrent upgrade / direct grant).
                await db._write(
                    "UPDATE users SET is_unlimited = 1 WHERE telegram_id = ?",
                    (u_unlim,),
                )
                claimed2 = await db.jobs.claim_next(worker_id="w2", lease_seconds=60.0)
                self.assertIsNotNone(claimed2)
                assert claimed2 is not None
                outcome = await db.settle_hold_for_job(
                    int(claimed2.submission_id or 0),
                    60,
                    job_id=claimed2.job_id,
                    worker_id="w2",
                    lease_token=claimed2.lease_token or "",
                )
                self.assertEqual(outcome, "unlimited")
                refreshed2 = await db.jobs.get(claimed2.job_id)
                assert refreshed2 is not None
                self.assertEqual(refreshed2.billing_status, "released")
                # Credits must remain untouched (hold released, not debited).
                self.assertEqual(await db.available_seconds(u_unlim), 3600)
            finally:
                await db.close()

        asyncio.run(_run())

    # F-07: Logout rotates anonymous CSRF cookie keeping {"ok": True}
    def test_logout_rotates_anon_csrf_cookie_for_immediate_relogin(self) -> None:
        cookies, csrf, _uid = self._register_and_login("relogin@example.com")
        out = _wsgi_call(
            self.app,
            "POST",
            "/api/v1/auth/logout",
            body={},
            cookies=cookies,
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(out.code, 200)
        self.assertEqual(out.json, {"ok": True})
        new_csrf = out.cookies.get(web_auth.CSRF_COOKIE, "")
        self.assertTrue(len(new_csrf) >= 16)
        self.assertNotEqual(new_csrf, csrf)
        # User can immediately log back in without calling /api/v1/auth/session
        relogin = _wsgi_call(
            self.app,
            "POST",
            "/api/v1/auth/login",
            body={"email": "relogin@example.com", "password": "StrongPass!2026"},
            cookies={web_auth.CSRF_COOKIE: new_csrf},
            headers={"X-CSRF-Token": new_csrf},
        )
        self.assertEqual(relogin.code, 200)
        self.assertEqual(relogin.json["user"]["email"], "relogin@example.com")
        self.assertIn(web_auth.SESSION_COOKIE, relogin.cookies)

    # F-08: PEP 3333 latin-1 PATH_INFO Persian blog slug + slugify normalization
    def test_persian_blog_slug_under_wsgi_latin1_and_slugify(self) -> None:
        self.assertEqual(slugify("نکتهٔ تکراری"), "نکته-تکراری")
        self.assertEqual(slugify("Café & Résumé 2026!"), "cafe-resume-2026")

        async def _seed_article() -> str:
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                art = await db.blog.create(
                    {
                        "title": "راهنمای مطالعه پزشکی",
                        "excerpt": "خلاصه کوتاه",
                        "body_text": "متن مقاله",
                        "category": "آموزش",
                        "tags": ["پزشکی"],
                    },
                    actor_id=999001,
                )
                await db.blog.set_status(art["article_id"], "published", actor_id=999001)
                return str(art["slug"])
            finally:
                await db.close()

        slug = asyncio.run(_seed_article())
        # Simulate wsgiref/Passenger PEP 3333 latin-1 decoded PATH_INFO bytes
        utf8_bytes = f"/api/v1/blog/{slug}".encode("utf-8")
        latin1_path = utf8_bytes.decode("latin-1")
        res = _wsgi_call(self.app, "GET", f"/api/v1/blog/{slug}", raw_path_info=latin1_path)
        self.assertEqual(res.code, 200, res.body)
        self.assertEqual(res.json["article"]["slug"], slug)
        self.assertEqual(res.header("Cache-Control"), "public, max-age=60")
        head_res = _wsgi_call(self.app, "HEAD", f"/api/v1/blog/{slug}", raw_path_info=latin1_path)
        self.assertEqual(head_res.code, 200)
        self.assertEqual(head_res.body, b"")

    # F-09: Standalone sync_plans_from_settings
    def test_sync_plans_from_settings_populates_public_plans(self) -> None:
        before = _wsgi_call(self.app, "GET", "/api/v1/plans")
        self.assertEqual(before.code, 200)
        self.assertEqual(before.json["plans"], [])

        async def _sync() -> int:
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                return await sync_plans_from_settings(db, self.settings)
            finally:
                await db.close()

        count = asyncio.run(_sync())
        self.assertGreater(count, 0)
        after = _wsgi_call(self.app, "GET", "/api/v1/plans")
        self.assertEqual(after.code, 200)
        self.assertEqual(len(after.json["plans"]), count)
        head = _wsgi_call(self.app, "HEAD", "/api/v1/plans")
        self.assertEqual(head.code, 200)
        self.assertEqual(head.body, b"")

    # F-10: Undelivered OTP cancelled cleanly
    def test_failed_otp_delivery_cancels_code(self) -> None:
        failing = _RecordingOtpSender(should_fail=True)
        app = webapp_api.make_wsgi_app(
            settings=self.settings,
            miniapp_dist=self.dist,
            root_spa=True,
            otp_sender=failing,
        )
        boot = _wsgi_call(app, "GET", "/api/v1/auth/session")
        csrf = boot.cookies[web_auth.CSRF_COOKIE]
        reg = _wsgi_call(
            app,
            "POST",
            "/api/v1/auth/register",
            body={"email": "otpfail@example.com", "password": "StrongPass!2026"},
            cookies={web_auth.CSRF_COOKIE: csrf},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(reg.code, 201)

        async def _active_otps() -> int:
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                rows = list(
                    await db.db.execute_fetchall(
                        "SELECT COUNT(*) FROM web_otp_codes WHERE identifier = ? AND consumed_at IS NULL",
                        ("otpfail@example.com",),
                    )
                )
                return int(rows[0][0])
            finally:
                await db.close()

        self.assertEqual(asyncio.run(_active_otps()), 0)

    # F-11: Weak password on /password/reset does NOT burn reset token
    def test_password_reset_validates_password_before_consuming_token(self) -> None:
        self._register_and_login("reset@example.com")
        boot = _wsgi_call(self.app, "GET", "/api/v1/auth/session")
        csrf = boot.cookies[web_auth.CSRF_COOKIE]
        rec = _wsgi_call(
            self.app,
            "POST",
            "/api/v1/auth/password/recovery",
            body={"email": "reset@example.com"},
            cookies={web_auth.CSRF_COOKIE: csrf},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(rec.code, 202)
        reset_code = [c for p, i, c in self.otp.sent if p == web_auth.PURPOSE_PASSWORD_RESET and i == "reset@example.com"][-1]
        ver = _wsgi_call(
            self.app,
            "POST",
            "/api/v1/auth/password/recovery/verify",
            body={"email": "reset@example.com", "code": reset_code},
            cookies={web_auth.CSRF_COOKIE: csrf},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(ver.code, 200)
        reset_token = ver.json["reset_token"]
        # Too-short password fails 400
        weak = _wsgi_call(
            self.app,
            "POST",
            "/api/v1/auth/password/reset",
            body={"reset_token": reset_token, "password": "123"},
            cookies={web_auth.CSRF_COOKIE: csrf},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(weak.code, 400)
        # Same token STILL works with a valid password!
        ok = _wsgi_call(
            self.app,
            "POST",
            "/api/v1/auth/password/reset",
            body={"reset_token": reset_token, "password": "NewStrongPass!2026"},
            cookies={web_auth.CSRF_COOKIE: csrf},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(ok.code, 200)

    # F-12: Expired lockout resets failed_attempts counter
    def test_expired_lockout_resets_failed_attempts(self) -> None:
        self._register_and_login("lock@example.com")

        async def _run() -> None:
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
                await db._write(
                    "UPDATE web_accounts SET failed_attempts = 5, locked_until = ? WHERE email = ?",
                    (past, "lock@example.com"),
                )
                with self.assertRaises(web_auth.AuthError) as ctx:
                    await web_auth.authenticate_password(
                        db, email="lock@example.com", password="WrongPassword!1"
                    )
                self.assertEqual(ctx.exception.status, 401)
                rows = list(
                    await db.db.execute_fetchall(
                        "SELECT failed_attempts, locked_until FROM web_accounts WHERE email = ?",
                        ("lock@example.com",),
                    )
                )
                self.assertEqual(int(rows[0][0]), 1)
                self.assertIsNone(rows[0][1])
            finally:
                await db.close()

        asyncio.run(_run())

    # F-14, F-15: Int64 overflow, security headers, telegram_auth ID checks, depleted lot expiry, blog cover //
    def test_security_headers_int64_overflow_telegram_id_and_blog_cover(self) -> None:
        cookies, _csrf, uid = self._register_and_login("sec@example.com")
        huge = "99999999999999999999999999"
        for path in (
            f"/api/v1/me/payments/{huge}",
            f"/api/v1/library/{huge}",
            f"/api/v1/library/{huge}/assets",
            f"/api/v1/library/1/download/{huge}",
            f"/api/packs/{huge}",
            f"/api/assets/{huge}/download",
            f"/api/v1/review/questions/{huge}",
        ):
            r = _wsgi_call(self.app, "GET", path, cookies=cookies)
            self.assertEqual(r.code, 404, (path, r.status, r.body))
            self.assertEqual(r.header("X-Content-Type-Options"), "nosniff")
            self.assertEqual(r.header("Referrer-Policy"), "strict-origin-when-cross-origin")
            self.assertEqual(r.header("Permissions-Policy"), "camera=(), geolocation=()")

        # telegram_auth rejects bool and >= 2**63 IDs
        token = "123:ABC"
        for bad_id in (True, 0, -5, 1 << 63):
            pairs = {
                "auth_date": str(int(time.time())),
                "user": json.dumps({"id": bad_id}),
            }
            dcs = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
            secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
            pairs["hash"] = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
            with self.assertRaises(telegram_auth.InitDataError):
                telegram_auth.validate_init_data(urlencode(pairs), token)

        # Protocol-relative cover URL rejected in db_blog
        async def _bad_cover() -> None:
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                with self.assertRaises(BlogError):
                    await db.blog.create(
                        {
                            "title": "بد کاور",
                            "body_text": "متن",
                            "cover_url": "//evil.example/a.png",
                        },
                        actor_id=999001,
                    )
            finally:
                await db.close()

        asyncio.run(_bad_cover())

        # Depleted credit lot excluded from GET /api/v1/me/plan expires_at
        async def _seed_lots() -> str:
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                await db.add_credit(uid, 60, note="lot_soon", validity_days=2)
                await db.add_credit(uid, 600, note="lot_later", validity_days=30)
                rows = list(
                    await db.db.execute_fetchall(
                        "SELECT id, expires_at FROM ledger WHERE user_id = ? AND kind = 'credit' ORDER BY expires_at ASC",
                        (uid,),
                    )
                )
                soon_id = int(rows[0][0])
                later_exp = str(rows[-1][1])
                await db._write(
                    "INSERT INTO ledger(user_id, kind, seconds, created_at, note) VALUES(?, 'debit', 60, ?, 'drain_soon')",
                    (uid, datetime.now(timezone.utc).isoformat()),
                )
                debit_rows = list(
                    await db.db.execute_fetchall(
                        "SELECT id FROM ledger WHERE user_id = ? AND kind = 'debit' ORDER BY id DESC LIMIT 1",
                        (uid,),
                    )
                )
                await db._write(
                    "INSERT INTO debit_allocations(debit_id, credit_id, seconds) VALUES(?, ?, 60)",
                    (int(debit_rows[0][0]), soon_id),
                )
                return later_exp
            finally:
                await db.close()

        expected_later = asyncio.run(_seed_lots())
        plan_res = _wsgi_call(self.app, "GET", "/api/v1/me/plan", cookies=cookies)
        self.assertEqual(plan_res.code, 200)
        self.assertEqual(plan_res.json["expires_at"], expected_later)

    # F-16: Static Range / 206 / 416, streaming > 256 KiB, precompressed .gz
    def test_static_range_requests_streaming_and_gz_sibling(self) -> None:
        blob = bytes(range(256)) * 1200  # 307,200 bytes (> 256 KiB streaming threshold)
        model = self.dist / "model.wasm"
        model.write_bytes(blob)

        part = _wsgi_call(self.app, "GET", "/model.wasm", headers={"Range": "bytes=100-199"})
        self.assertEqual(part.code, 206)
        self.assertEqual(part.header("Content-Range"), f"bytes 100-199/{len(blob)}")
        self.assertEqual(part.header("Accept-Ranges"), "bytes")
        self.assertEqual(part.body, blob[100:200])
        self.assertEqual(part.header("X-Content-Type-Options"), "nosniff")

        bad = _wsgi_call(self.app, "GET", "/model.wasm", headers={"Range": f"bytes={len(blob)+10}-"})
        self.assertEqual(bad.code, 416)
        self.assertEqual(bad.header("Content-Range"), f"bytes */{len(blob)}")

        full = _wsgi_call(self.app, "GET", "/model.wasm")
        self.assertEqual(full.code, 200)
        self.assertEqual(len(full.body), len(blob))

        js = self.dist / "bundle.js"
        js.write_text("console.log('raw');", encoding="utf-8")
        gz_payload = gzip.compress(b"console.log('precompressed');")
        (self.dist / "bundle.js.gz").write_bytes(gz_payload)
        gz_res = _wsgi_call(self.app, "GET", "/bundle.js", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(gz_res.code, 200)
        self.assertEqual(gz_res.header("Content-Encoding"), "gzip")
        self.assertEqual(gz_res.body, gz_payload)

    # F-19 & F-20: Private asset directory 0o700 and worker systemd unit exists
    def test_private_asset_dir_permissions_and_worker_unit(self) -> None:
        assets_root = self.root / "assets"
        rel, size, _digest = save_private_asset(
            assets_root, user_id=42, pack_id=7, filename="booklet.pdf", data=b"%PDF-1.4\n"
        )
        self.assertEqual(size, 9)
        full = assets_root / rel
        self.assertTrue(full.is_file())
        if os.name == "posix":
            dir_mode = stat.S_IMODE(full.parent.stat().st_mode)
            self.assertEqual(dir_mode, 0o700)
        unit = Path(__file__).resolve().parent.parent / "deploy" / "gamas-job-worker.service"
        self.assertTrue(unit.is_file())
        text = unit.read_text(encoding="utf-8")
        self.assertIn("gamas_bot.job_worker --sync-plans", text)


if __name__ == "__main__":
    unittest.main()
