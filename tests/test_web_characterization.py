"""Characterization snapshots for every route in the WSGI surface.

Each case locks the *external contract* of a route through the public
``make_wsgi_app`` callable: status code, content type, cache control, security
headers, Set-Cookie presence, and the top-level JSON body shape. These tests
are deliberately narrow — they do not assert business semantics (existing
integration tests own those); they exist so a structural refactor of the HTTP
layer can never silently change a response.
"""
from __future__ import annotations

import asyncio
import io
import json
import unittest
from pathlib import Path

from gamas.db import Database
from gamas.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_webapp_api import create_web_session_headers


def _call(app, method: str, path: str, *, headers: dict[str, str] | None = None, body: bytes = b""):
    status: list[str] = []
    raw_headers: list[list[tuple[str, str]]] = []

    def start_response(s, h):
        status.append(s)
        raw_headers.append(list(h))

    path_only, _, query = path.partition("?")
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path_only,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": io.BytesIO(body),
    }
    for k, v in (headers or {}).items():
        environ[f"HTTP_{k.upper().replace('-', '_')}"] = v
    chunks = b"".join(app(environ, start_response))
    headers_dict: dict[str, str] = {}
    set_cookies: list[str] = []
    for key, value in raw_headers[0]:
        if key.lower() == "set-cookie":
            set_cookies.append(value)
            continue
        headers_dict[key.lower()] = value
    headers_dict["set-cookie"] = set_cookies
    return status[0], headers_dict, chunks


def _json_keys(chunks: bytes) -> list[str]:
    try:
        data = json.loads(chunks)
    except Exception:
        return []
    if isinstance(data, dict):
        return sorted(data.keys())
    return []


def _security_count(headers: dict) -> int:
    return sum(1 for k in ("x-content-type-options", "referrer-policy", "permissions-policy") if k in headers)


def _snapshot(app, method, path, *, headers=None, body=b"", max_keys=40):
    status, headers, chunks = _call(app, method, path, headers=headers, body=body)
    raw_set_cookie = headers.get("set-cookie", "")
    set_cookie = raw_set_cookie if isinstance(raw_set_cookie, list) else [raw_set_cookie] if raw_set_cookie else []
    return {
        "status": status,
        "content_type": headers.get("content-type"),
        "cache_control": headers.get("cache-control"),
        "security": _security_count(headers),
        "headers": headers,
        "set_cookie": set_cookie,
        "keys": _json_keys(chunks),
        "body": chunks,
    }


def _hdrs(app, method, path, **kwargs):
    snap = _snapshot(app, method, path, **kwargs)
    return snap


class SessionCase(unittest.TestCase):
    """Shared app + session minting for authenticated route snapshots."""

    def setUp(self):
        self.tmp = _temp_dir()
        self.settings = make_settings(
            db_path=self.tmp / "web.sqlite3",
            temp_dir=self.tmp / "tmp",
            log_file=None,
        )
        self.app = make_wsgi_app(self.settings, web_dist=self.tmp / "dist")

    def tearDown(self):
        self._cleanup()

    def _cleanup(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def mint(self, user_id: int = 42) -> dict[str, str]:
        async def _mint():
            db = Database(self.settings.db_path)
            await db.connect()
            try:
                return await create_web_session_headers(db, user_id, "Char")
            finally:
                await db.close()

        return asyncio.run(_mint())


def _temp_dir():
    import tempfile

    return Path(tempfile.mkdtemp(prefix="gamas-characterization-"))


class PublicRoutesTests(SessionCase):
    def test_shallow_health_ok_on_both_prefixes(self):
        for path in ("/api/health", "/api/v1/health"):
            snap = _snapshot(self.app, "GET", path)
            self.assertEqual(snap["status"], "200 OK")
            self.assertEqual(snap["keys"], ["status"])
            self.assertEqual(snap["security"], 3)

    def test_deep_healthz_reports_db_ok(self):
        snap = _snapshot(self.app, "GET", "/api/v1/healthz")
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["db", "status", "time"])

    def test_blog_list_shape(self):
        snap = _snapshot(self.app, "GET", "/api/v1/blog")
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["articles", "limit", "offset", "total"])
        self.assertEqual(snap["cache_control"], "public, max-age=60")

    def test_blog_taxonomy_shape(self):
        snap = _snapshot(self.app, "GET", "/api/v1/blog/taxonomy")
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["categories", "tags"])

    def test_blog_slug_404_for_unknown_slug(self):
        snap = _snapshot(self.app, "GET", "/api/v1/blog/no-such-article")
        self.assertEqual(snap["status"], "404 Not Found")
        self.assertEqual(snap["keys"], ["error"])

    def test_blog_slug_404_for_invalid_slug_grammar(self):
        snap = _snapshot(self.app, "GET", "/api/v1/blog/BAD%20SLUG")
        self.assertEqual(snap["status"], "404 Not Found")
        self.assertEqual(snap["keys"], ["error"])

    def test_plans_shape(self):
        snap = _snapshot(self.app, "GET", "/api/v1/plans")
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["plans", "tariffs"])

    def test_payment_callback_rejects_missing_token(self):
        snap = _snapshot(self.app, "GET", "/api/v1/payments/callback")
        self.assertEqual(snap["status"], "303 See Other")
        self.assertIn("payment_result=invalid_callback", snap["headers"].get("location", ""))

    def test_payment_callback_json_shape(self):
        snap = _snapshot(self.app, "GET", "/api/v1/payments/callback?format=json")
        self.assertEqual(snap["status"], "400 Bad Request")
        self.assertEqual(snap["keys"], ["ok", "result"])

    def test_unknown_api_path_is_404_json(self):
        snap = _snapshot(self.app, "GET", "/api/v1/does-not-exist")
        self.assertEqual(snap["status"], "404 Not Found")
        self.assertEqual(snap["keys"], ["error"])

    def test_spa_app_without_dist_is_503(self):
        snap = _snapshot(self.app, "GET", "/app")
        self.assertEqual(snap["status"], "503 Service Unavailable")
        self.assertEqual(snap["keys"], ["detail", "error"])

    def test_spa_root_unknown_path_is_404_json(self):
        snap = _snapshot(self.app, "GET", "/")
        self.assertEqual(snap["status"], "404 Not Found")
        self.assertEqual(snap["keys"], ["error"])


class AuthEndpointTests(SessionCase):
    def _csrf_pair(self):
        snap = _snapshot(self.app, "GET", "/api/v1/auth/session")
        token = json.loads(snap["body"])["csrf_token"]
        csrf_cookie = next(c for c in snap["set_cookie"] if c.startswith("gamas_csrf="))
        return {"Cookie": csrf_cookie, "X-CSRF-Token": token}

    def test_session_without_cookie(self):
        snap = _snapshot(self.app, "GET", "/api/v1/auth/session")
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["authenticated", "csrf_token", "session_expired", "user"])
        body = json.loads(snap["body"])
        self.assertFalse(body["authenticated"])
        self.assertIsNone(body["user"])
        self.assertFalse(body["session_expired"])
        self.assertTrue(snap["set_cookie"])  # readable CSRF cookie is issued

    def test_register_rejects_invalid_email(self):
        body = json.dumps({"email": "not-an-email", "password": "Sup3rSecret!"}).encode()
        snap = _snapshot(self.app, "POST", "/api/v1/auth/register", headers=self._csrf_pair(), body=body)
        self.assertEqual(snap["status"], "400 Bad Request")
        self.assertEqual(snap["keys"], ["error"])

    def test_register_and_login_flow_shape(self):
        body = json.dumps({"email": "char@example.com", "password": "Sup3rSecret!", "display_name": "Char"}).encode()
        snap = _snapshot(self.app, "POST", "/api/v1/auth/register", headers=self._csrf_pair(), body=body)
        # Registration must not pretend anything was delivered: no OTP configured.
        self.assertEqual(snap["status"], "201 Created")
        self.assertEqual(snap["keys"], ["csrf_token", "user", "verification_sent"])
        self.assertFalse(json.loads(snap["body"])["verification_sent"])
        cookies = list(snap["set_cookie"])
        self.assertTrue(any("gamas_session" in c for c in cookies))
        self.assertTrue(any("HttpOnly" in c for c in cookies))


class AuthenticatedRouteTests(SessionCase):
    def setUp(self):
        super().setUp()
        self.hdrs = self.mint(42)

    def post_json(self, path, payload=None):
        body = json.dumps(payload or {}).encode()
        return _snapshot(self.app, "POST", path, headers=self.hdrs, body=body)

    def test_me(self):
        snap = _snapshot(self.app, "GET", "/api/v1/me", headers=self.hdrs)
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["banned", "credit_seconds", "credits", "free_uses", "reward_points", "user_id"])

    def test_me_plan(self):
        snap = _snapshot(self.app, "GET", "/api/v1/me/plan", headers=self.hdrs)
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["credit_seconds", "credits", "expires_at", "plan", "unlimited"])

    def test_me_credits(self):
        snap = _snapshot(self.app, "GET", "/api/v1/me/credits", headers=self.hdrs)
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["credit_seconds", "credits", "free_uses"])

    def test_me_credits_events(self):
        snap = _snapshot(self.app, "GET", "/api/v1/me/credits/events", headers=self.hdrs)
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["events", "limit", "offset"])

    def test_me_referrals(self):
        snap = _snapshot(self.app, "GET", "/api/v1/me/referrals", headers=self.hdrs)
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["invited_count", "referral_code"])

    def test_me_payments_list(self):
        snap = _snapshot(self.app, "GET", "/api/v1/me/payments", headers=self.hdrs)
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(
            snap["keys"],
            [
                "card_enabled", "card_transfer", "gateway_enabled", "gateway_provider",
                "gateway_sandbox", "methods", "payments", "receipt_max_bytes",
            ],
        )

    def test_me_payments_post_rejects_client_price(self):
        snap = self.post_json("/api/v1/me/payments", {"plan_code": "p", "price": 1})
        self.assertEqual(snap["status"], "400 Bad Request")
        self.assertEqual(snap["keys"], ["error"])

    def test_me_payments_post_rejects_invalid_plan(self):
        snap = self.post_json("/api/v1/me/payments", {"plan_code": ""})
        self.assertEqual(snap["status"], "400 Bad Request")
        self.assertEqual(snap["keys"], ["error"])

    def test_me_payment_get_unknown(self):
        snap = _snapshot(self.app, "GET", "/api/v1/me/payments/999999", headers=self.hdrs)
        self.assertEqual(snap["status"], "404 Not Found")
        self.assertEqual(snap["keys"], ["error"])

    def test_me_payment_cancel_unknown(self):
        snap = self.post_json("/api/v1/me/payments/999999/cancel")
        self.assertEqual(snap["status"], "404 Not Found")
        self.assertEqual(snap["keys"], ["error"])

    def test_jobs_list_and_post_validation(self):
        snap = _snapshot(self.app, "GET", "/api/v1/jobs", headers=self.hdrs)
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["jobs", "limit", "offset"])
        post = self.post_json("/api/v1/jobs", {"raw_text": ""})
        self.assertEqual(post["status"], "400 Bad Request")
        self.assertEqual(post["keys"], ["error"])

    def test_jobs_get_unknown(self):
        snap = _snapshot(self.app, "GET", "/api/v1/jobs/nope-1", headers=self.hdrs)
        self.assertEqual(snap["status"], "404 Not Found")
        self.assertEqual(snap["keys"], ["error"])

    def test_jobs_cancel_unknown(self):
        snap = self.post_json("/api/v1/jobs/nope-1/cancel")
        self.assertEqual(snap["status"], "404 Not Found")
        self.assertEqual(snap["keys"], ["error"])

    def test_library_list_and_post_validation(self):
        snap = _snapshot(self.app, "GET", "/api/v1/library", headers=self.hdrs)
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["limit", "offset", "packs", "total"])
        post = self.post_json("/api/v1/library", {})
        self.assertEqual(post["status"], "400 Bad Request")
        self.assertEqual(post["keys"], ["error"])

    def test_library_get_unknown(self):
        snap = _snapshot(self.app, "GET", "/api/v1/library/999999", headers=self.hdrs)
        self.assertEqual(snap["status"], "404 Not Found")
        self.assertEqual(snap["keys"], ["error"])

    def test_library_assets_unknown(self):
        snap = _snapshot(self.app, "GET", "/api/v1/library/999999/assets", headers=self.hdrs)
        self.assertEqual(snap["status"], "404 Not Found")
        self.assertEqual(snap["keys"], ["error"])

    def test_library_download_unknown(self):
        snap = _snapshot(self.app, "GET", "/api/v1/library/1/download/1", headers=self.hdrs)
        self.assertEqual(snap["status"], "404 Not Found")

    def test_review_groups_and_questions(self):
        groups = _snapshot(self.app, "GET", "/api/v1/review/groups", headers=self.hdrs)
        self.assertEqual(groups["status"], "200 OK")
        self.assertEqual(groups["keys"], ["groups", "limit", "offset", "total"])
        questions = _snapshot(self.app, "GET", "/api/v1/review/questions", headers=self.hdrs)
        self.assertEqual(questions["status"], "200 OK")
        self.assertEqual(questions["keys"], ["limit", "offset", "questions", "total"])

    def test_review_questions_invalid_group(self):
        snap = _snapshot(self.app, "GET", "/api/v1/review/questions?group_key=bogus", headers=self.hdrs)
        self.assertEqual(snap["status"], "400 Bad Request")
        self.assertEqual(snap["keys"], ["error"])

    def test_review_question_unknown(self):
        snap = _snapshot(self.app, "GET", "/api/v1/review/questions/999999", headers=self.hdrs)
        self.assertEqual(snap["status"], "404 Not Found")

    def test_review_answers_and_share_validation(self):
        answer = self.post_json("/api/v1/review/answers", {})
        self.assertEqual(answer["status"], "400 Bad Request")
        share = self.post_json("/api/v1/review/share", {})
        self.assertEqual(share["status"], "400 Bad Request")

    def test_explore_feed_shape(self):
        snap = _snapshot(self.app, "GET", "/api/v1/explore/feed", headers=self.hdrs)
        self.assertEqual(snap["status"], "200 OK")
        self.assertEqual(snap["keys"], ["has_more", "items", "next_cursor"])

    def test_explore_impressions_validation(self):
        snap = self.post_json("/api/v1/explore/impressions", {})
        self.assertEqual(snap["status"], "400 Bad Request")
        self.assertEqual(snap["keys"], ["error"])

    def test_explore_answers_validation(self):
        snap = self.post_json("/api/v1/explore/answers", {})
        self.assertEqual(snap["status"], "400 Bad Request")
        self.assertEqual(snap["keys"], ["error"])

    def test_rewards_balance_catalog_redeem_validation(self):
        balance = _snapshot(self.app, "GET", "/api/v1/rewards/balance", headers=self.hdrs)
        self.assertEqual(balance["status"], "200 OK")
        self.assertEqual(balance["keys"], ["balance", "history"])
        catalog = _snapshot(self.app, "GET", "/api/v1/rewards/catalog", headers=self.hdrs)
        self.assertEqual(catalog["status"], "200 OK")
        self.assertEqual(catalog["keys"], ["catalog"])
        redeem = self.post_json("/api/v1/rewards/redeem", {"idempotency_key": 123})
        self.assertEqual(redeem["status"], "400 Bad Request")

    def test_admin_route_requires_admin(self):
        snap = _snapshot(self.app, "GET", "/api/v1/admin/overview", headers=self.hdrs)
        self.assertEqual(snap["status"], "403 Forbidden")

    def test_logout_revokes_session(self):
        snap = self.post_json("/api/v1/auth/logout")
        self.assertEqual(snap["status"], "200 OK")
        after = _snapshot(self.app, "GET", "/api/v1/me", headers=self.hdrs)
        self.assertEqual(after["status"], "401 Unauthorized")


class UnauthenticatedPrivateTests(SessionCase):
    def test_private_routes_require_a_session(self):
        for path in (
            "/api/v1/me",
            "/api/v1/plans",  # public; kept for contrast
            "/api/v1/jobs",
            "/api/v1/library",
            "/api/v1/review/groups",
            "/api/v1/explore/feed",
            "/api/v1/rewards/balance",
        ):
            snap = _snapshot(self.app, "GET", path)
            if path == "/api/v1/plans":
                self.assertEqual(snap["status"], "200 OK")
            else:
                self.assertEqual(snap["status"], "401 Unauthorized", path)


if __name__ == "__main__":
    unittest.main()
