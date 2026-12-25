"""Role-based authorization for every administrative web endpoint.

The matrix exercised here is the promise in docs/PERMISSIONS.md: anonymous
callers are unauthenticated, ordinary accounts are refused on every
``/api/v1/admin/*`` path (known or unknown), admins reach day-to-day
management, and super-admin-only surfaces (role changes, credit grants,
article deletion) refuse plain admins — server-side, regardless of what any
UI hides. Sensitive actions must leave attributable audit rows.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from gamas.db import Database
from gamas.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_web_auth import Browser, RecordingSender, call


def _utc(days: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(
        timespec="seconds"
    )


class AdminHarness(unittest.TestCase):
    """Registered root (config super admin) plus an ordinary account."""

    ROOT_BODY = {
        "email": "root@example.com",
        "password": "root-pass-99x",
        "display_name": "Root",
    }
    ALICE_BODY = {
        "email": "alice@example.com",
        "password": "alice-pass-77x",
        "display_name": "Alice",
    }

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.settings = make_settings(
            db_path=root / "admin.db", temp_dir=root / "tmp", admin_ids=frozenset()
        )
        self.sender = RecordingSender()
        bootstrap_app = make_wsgi_app(self.settings, otp_sender=self.sender)
        bootstrap = Browser(bootstrap_app)
        bootstrap.get("/api/v1/auth/session")
        created = bootstrap.post("/api/v1/auth/register", self.ROOT_BODY)
        self.assertIn(created.code, (200, 201))
        self.root_id = int(created.json["user"]["user_id"])

        # The root account is a super admin through ADMIN_IDS, exactly like a
        # production deployment that lists its operator there.
        self.settings = replace(self.settings, admin_ids=frozenset({self.root_id}))
        self.app = make_wsgi_app(self.settings, otp_sender=self.sender)
        self.root = Browser(self.app)
        self.root.cookies = dict(bootstrap.cookies)
        self.root.csrf = bootstrap.csrf

        self.alice = Browser(self.app)
        self.alice.get("/api/v1/auth/session")
        registered = self.alice.post("/api/v1/auth/register", self.ALICE_BODY)
        self.assertIn(registered.code, (200, 201))
        self.alice_id = int(registered.json["user"]["user_id"])

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # ------------------------------------------------------------- helpers
    def call(
        self,
        browser: Browser,
        method: str,
        path: str,
        body: dict | None = None,
    ):
        headers = {"X-CSRF-Token": browser.csrf} if browser.csrf else {}
        return call(
            self.app, method, path, body=body, cookies=browser.cookies,
            headers=headers,
        )

    def db(self) -> Database:
        database = Database(self.settings.db_path)
        return database

    async def _audit_rows(self) -> list[dict]:
        database = Database(self.settings.db_path)
        await database.connect()
        try:
            rows = await database.db.execute_fetchall(
                "SELECT admin_id, action, detail, subject_user FROM audit "
                "ORDER BY id DESC"
            )
            return [dict(row) for row in rows]
        finally:
            await database.close()

    def audit_actions(self) -> list[str]:
        import asyncio

        rows = asyncio.run(self._audit_rows())
        return [str(row["action"]) for row in rows]


class AuthorizationMatrixTests(AdminHarness):
    ADMIN_GETS = (
        "/api/v1/admin/overview",
        "/api/v1/admin/users",
        "/api/v1/admin/jobs",
        "/api/v1/admin/payments",
        "/api/v1/admin/credit-events",
        "/api/v1/admin/blog",
        "/api/v1/admin/blog/categories",
        "/api/v1/admin/reports",
        "/api/v1/admin/status",
        "/api/v1/admin/audit",
        "/api/v1/admin/explore/pending",
    )
    ADMIN_POSTS = (
        ("/api/v1/admin/blog", {"title": "x", "body_text": "y"}),
        ("/api/v1/admin/credits/grant", {"user_id": 1, "seconds": 1, "note": "n"}),
        ("/api/v1/admin/explore/moderate", {"question_id": 1, "action": "approve"}),
        ("/api/v1/admin/users/1/role", {"role": "admin"}),
    )

    def test_anonymous_admin_requests_are_unauthenticated(self) -> None:
        for path in self.ADMIN_GETS:
            with self.subTest(path=path):
                response = call(self.app, "GET", path)
                self.assertEqual(response.code, 401)
        response = call(
            self.app, "POST", "/api/v1/admin/blog",
            body={"title": "x", "body_text": "y"},
        )
        self.assertEqual(response.code, 401)

    def test_ordinary_account_is_forbidden_on_every_admin_surface(self) -> None:
        for path in self.ADMIN_GETS:
            with self.subTest(path=path):
                response = self.call(self.alice, "GET", path)
                self.assertEqual(response.code, 403)
                self.assertEqual(response.json["error"], "forbidden")
        for path, body in self.ADMIN_POSTS:
            with self.subTest(path=path):
                response = self.call(self.alice, "POST", path, body)
                self.assertEqual(response.code, 403)

    def test_unknown_admin_path_is_403_for_users_and_404_for_admins(self) -> None:
        user_probe = self.call(self.alice, "GET", "/api/v1/admin/no-such-thing")
        self.assertEqual(user_probe.code, 403)
        admin_probe = self.call(self.root, "GET", "/api/v1/admin/no-such-thing")
        self.assertEqual(admin_probe.code, 404)

    def test_admin_mutation_without_csrf_pair_is_refused(self) -> None:
        response = call(
            self.app, "POST", "/api/v1/admin/credits/grant",
            body={"user_id": self.alice_id, "seconds": 60, "note": "n"},
            cookies=self.root.cookies,
        )
        self.assertEqual(response.code, 403)
        self.assertEqual(response.json["error"], "csrf")

    def test_session_payload_carries_the_resolved_role(self) -> None:
        session = self.root.get("/api/v1/auth/session")
        self.assertEqual(session.json["user"]["role"], "super_admin")
        self.assertTrue(session.json["user"]["admin"])
        alice_session = self.alice.get("/api/v1/auth/session")
        self.assertEqual(alice_session.json["user"]["role"], "user")
        self.assertFalse(alice_session.json["user"]["admin"])


class RoleManagementTests(AdminHarness):
    def test_admin_can_read_but_cannot_change_roles(self) -> None:
        granted = self.call(
            self.root, "POST", f"/api/v1/admin/users/{self.alice_id}/role",
            {"role": "admin"},
        )
        self.assertEqual(granted.code, 200)
        self.assertEqual(granted.json["role"], "admin")

        # Now Alice is an admin — and role changes stay super-admin only.
        before = self.audit_actions().count("role_change")
        attempted = self.call(
            self.alice, "POST", f"/api/v1/admin/users/{self.root_id}/role",
            {"role": "user"},
        )
        self.assertEqual(attempted.code, 403)
        self.assertEqual(attempted.json["error"], "forbidden")
        # The earlier grant is audited; the refused attempt adds nothing.
        self.assertEqual(self.audit_actions().count("role_change"), before)

    def test_role_grant_is_audited_and_visible_in_the_session(self) -> None:
        self.call(
            self.root, "POST", f"/api/v1/admin/users/{self.alice_id}/role",
            {"role": "admin"},
        )
        self.assertIn("role_change", self.audit_actions())
        session = self.alice.get("/api/v1/auth/session")
        self.assertEqual(session.json["user"]["role"], "admin")
        self.assertTrue(session.json["user"]["admin"])

    def test_nobody_can_change_their_own_role(self) -> None:
        response = self.call(
            self.root, "POST", f"/api/v1/admin/users/{self.root_id}/role",
            {"role": "user"},
        )
        self.assertEqual(response.code, 403)
        self.assertEqual(response.json["error"], "self_role_change")

    def test_invalid_role_names_are_rejected(self) -> None:
        response = self.call(
            self.root, "POST", f"/api/v1/admin/users/{self.alice_id}/role",
            {"role": "root"},
        )
        self.assertEqual(response.code, 400)
        self.assertEqual(response.json["error"], "invalid_role")

    def test_configuration_managed_super_admin_cannot_be_demoted(self) -> None:
        # Root is super via ADMIN_IDS; promote Alice, then let her try to
        # demote the configuration-managed operator.
        self.call(
            self.root, "POST", f"/api/v1/admin/users/{self.alice_id}/role",
            {"role": "super_admin"},
        )
        attempted = self.call(
            self.alice, "POST", f"/api/v1/admin/users/{self.root_id}/role",
            {"role": "user"},
        )
        self.assertEqual(attempted.code, 403)
        self.assertEqual(attempted.json["error"], "config_managed_role")


class UserModerationTests(AdminHarness):
    def _seed_user(self, user_id: int, name: str) -> None:
        import asyncio

        async def seed() -> None:
            database = Database(self.settings.db_path)
            await database.connect()
            try:
                await database.ensure_user(user_id, name)
            finally:
                await database.close()

        asyncio.run(seed())

    def test_admin_can_ban_and_unban_with_an_audit_row(self) -> None:
        self.call(
            self.root, "POST", f"/api/v1/admin/users/{self.alice_id}/role",
            {"role": "admin"},
        )
        self._seed_user(4242, "Target")
        banned = self.call(
            self.alice, "POST", "/api/v1/admin/users/4242/ban", {"banned": True}
        )
        self.assertEqual(banned.code, 200)
        self.assertTrue(banned.json["banned"])
        self.assertIn("user_banned", self.audit_actions())
        unbanned = self.call(
            self.alice, "POST", "/api/v1/admin/users/4242/ban", {"banned": False}
        )
        self.assertEqual(unbanned.code, 200)
        self.assertIn("user_unbanned", self.audit_actions())

    def test_admin_cannot_ban_equal_or_higher_roles_or_self(self) -> None:
        # Alice is a plain admin (root granted it) for this scenario.
        self.call(
            self.root, "POST", f"/api/v1/admin/users/{self.alice_id}/role",
            {"role": "admin"},
        )
        by_self = self.call(
            self.alice, "POST", f"/api/v1/admin/users/{self.alice_id}/ban",
            {"banned": True},
        )
        self.assertEqual(by_self.code, 403)
        self.assertEqual(by_self.json["error"], "self_ban")
        at_root = self.call(
            self.alice, "POST", f"/api/v1/admin/users/{self.root_id}/ban",
            {"banned": True},
        )
        self.assertEqual(at_root.code, 403)
        self.assertEqual(at_root.json["error"], "forbidden")

    def test_unknown_user_is_404_and_missing_flag_is_400(self) -> None:
        missing = self.call(
            self.root, "POST", "/api/v1/admin/users/999999/ban", {"banned": True}
        )
        self.assertEqual(missing.code, 404)
        malformed = self.call(
            self.root, "POST", f"/api/v1/admin/users/{self.alice_id}/ban", {}
        )
        self.assertEqual(malformed.code, 400)

    def test_user_search_matches_email_and_reports_role(self) -> None:
        found = self.root.get("/api/v1/admin/users?q=alice@example.com")
        self.assertEqual(found.code, 200)
        matches = found.json["users"]
        self.assertEqual([row["user_id"] for row in matches], [self.alice_id])
        self.assertEqual(matches[0]["email"], "alice@example.com")
        self.assertEqual(matches[0]["role"], "user")


class CreditAndPaymentTests(AdminHarness):
    def test_credit_grant_requires_super_admin_and_is_audited(self) -> None:
        denied = self.call(
            self.alice, "POST", "/api/v1/admin/credits/grant",
            {"user_id": self.alice_id, "seconds": 3600, "note": "nope"},
        )
        self.assertEqual(denied.code, 403)

        granted = self.call(
            self.root, "POST", "/api/v1/admin/credits/grant",
            {"user_id": self.alice_id, "credits": 600, "note": "support top-up"},
        )
        self.assertEqual(granted.code, 200)
        self.assertEqual(granted.json["credits"], 600)
        self.assertEqual(granted.json["seconds"], 3600)
        self.assertGreaterEqual(granted.json["available_credits"], 600)
        self.assertGreaterEqual(granted.json["available_seconds"], 3600)
        self.assertIn("grant_credit", self.audit_actions())

        events = self.root.get(
            f"/api/v1/admin/credit-events?user_id={self.alice_id}"
        )
        self.assertEqual(events.code, 200)
        self.assertTrue(
            any(int(row["amount_seconds"]) == 3600 for row in events.json["events"])
        )
        self.assertTrue(
            any(int(row["amount_credits"]) == 600 for row in events.json["events"])
        )

    def test_credit_grant_validates_whole_credits(self) -> None:
        for body in (
            {"credits": 0},
            {"credits": "x"},
            {"seconds": 7},  # deprecated field: only whole credits are accepted
        ):
            with self.subTest(body=body):
                refused = self.call(
                    self.root, "POST", "/api/v1/admin/credits/grant",
                    {"user_id": self.alice_id, "note": "n", **body},
                )
                self.assertEqual(refused.code, 400)
                self.assertEqual(refused.json["error"], "invalid_credits")
        legacy = self.call(
            self.root, "POST", "/api/v1/admin/credits/grant",
            {"user_id": self.alice_id, "seconds": 60, "note": "old client"},
        )
        self.assertEqual(legacy.code, 200)
        self.assertEqual(legacy.json["credits"], 10)

    def test_credit_grant_validates_input(self) -> None:
        for body in (
            {"user_id": self.alice_id, "seconds": 0, "note": "x"},
            {"user_id": self.alice_id, "seconds": 3600, "note": ""},
            {"user_id": 999999, "seconds": 3600, "note": "x"},
        ):
            with self.subTest(body=body):
                response = self.call(
                    self.root, "POST", "/api/v1/admin/credits/grant", body
                )
                self.assertIn(response.code, (400, 404))

    def _seed_pending_payment(self) -> int:
        import asyncio

        async def seed() -> int:
            database = Database(self.settings.db_path)
            await database.connect()
            try:
                await database.sync_plans(
                    [
                        {
                            "code": "paid_5h_30d",
                            "hours": 5,
                            "price": 90000,
                            "validity_days": 30,
                        },
                    ]
                )
                cursor = await database.db.execute(
                    "INSERT INTO payments(user_id, plan_code, status, receipt_path, "
                    "created_at, purchased_seconds, purchased_price, "
                    "purchased_validity_days) VALUES (?, 'paid_5h_30d', "
                    "'pending_review', 'r.jpg', ?, 18000, 90000, 30)",
                    (self.alice_id, _utc()),
                )
                await database.db.commit()
                return int(cursor.lastrowid)
            finally:
                await database.close()

        return asyncio.run(seed())

    def test_payment_review_is_admin_only_and_audited(self) -> None:
        payment_id = self._seed_pending_payment()
        denied = self.call(
            self.alice, "POST",
            f"/api/v1/admin/payments/{payment_id}/review",
            {"approved": True},
        )
        self.assertEqual(denied.code, 403)

        approved = self.call(
            self.root, "POST",
            f"/api/v1/admin/payments/{payment_id}/review",
            {"approved": True},
        )
        self.assertEqual(approved.code, 200)
        self.assertEqual(approved.json["status"], "approved")
        self.assertIn("payment_approved", self.audit_actions())

        # A reviewed payment can never be reviewed again (state machine).
        again = self.call(
            self.root, "POST",
            f"/api/v1/admin/payments/{payment_id}/review",
            {"approved": False, "reason": "changed mind"},
        )
        self.assertEqual(again.code, 409)

    def test_payment_rejection_requires_a_reason(self) -> None:
        payment_id = self._seed_pending_payment()
        response = self.call(
            self.root, "POST",
            f"/api/v1/admin/payments/{payment_id}/review",
            {"approved": False},
        )
        self.assertEqual(response.code, 400)
        self.assertEqual(response.json["error"], "invalid_reason")

    def test_payment_listing_never_exposes_receipt_paths(self) -> None:
        self._seed_pending_payment()
        response = self.root.get("/api/v1/admin/payments")
        self.assertEqual(response.code, 200)
        payload = json.dumps(response.json)
        self.assertNotIn("receipt_path", payload)
        self.assertNotIn("callback_token", payload)
        self.assertGreaterEqual(response.json["total"], 1)


class OperationalEndpointsTests(AdminHarness):
    def test_overview_reports_real_counts(self) -> None:
        response = self.root.get("/api/v1/admin/overview")
        self.assertEqual(response.code, 200)
        payload = response.json
        self.assertIn("users", payload)
        self.assertIn("queue", payload)
        self.assertIn("blog", payload)
        self.assertGreaterEqual(payload["users"]["total"], 2)
        self.assertIn("by_status", payload["processing"])

    def test_jobs_status_reports_and_audit_streams(self) -> None:
        jobs = self.root.get("/api/v1/admin/jobs")
        self.assertEqual(jobs.code, 200)
        self.assertIn("queue", jobs.json)
        status = self.root.get("/api/v1/admin/status")
        self.assertEqual(status.code, 200)
        self.assertIn("health", status.json)
        self.assertIn("schema_version", status.json)
        providers = status.json["providers"]
        self.assertEqual(providers["llm"]["mode"], "policy")
        self.assertEqual(
            {row["slug"] for row in providers["llm"]["providers"]},
            {"gemini", "avalai", "openrouter", "openai_compatible"},
        )
        self.assertEqual(
            [row["name"] for row in providers["asr"]["providers"]],
            ["tinyasr", "deepgram", "speechmatics"],
        )
        self.assertNotIn("api_key", json.dumps(providers))
        reports = self.root.get("/api/v1/admin/reports?period=7d")
        self.assertEqual(reports.code, 200)
        self.assertIn("report", reports.json)
        audit = self.root.get("/api/v1/admin/audit")
        self.assertEqual(audit.code, 200)
        self.assertIn("entries", audit.json)

    def test_explore_moderation_requires_admin_and_writes_audit(self) -> None:
        import asyncio

        async def seed() -> None:
            database = Database(self.settings.db_path)
            await database.connect()
            try:
                await database.db.execute(
                    "INSERT INTO explore_questions(topic, difficulty, question_text, "
                    "options_json, correct_index, explanation, status, created_at) "
                    "VALUES ('شیمی', 'medium', 'آب؟', '[\"H2O\",\"O2\"]', 0, '', "
                    "'pending', ?)",
                    (_utc(),),
                )
                await database.db.commit()
            finally:
                await database.close()

        asyncio.run(seed())

        denied = self.call(
            self.alice, "POST", "/api/v1/admin/explore/moderate",
            {"question_id": 1, "action": "approve"},
        )
        # Alice is a plain user here, but the row may exist from other seeds;
        # either way a non-admin never moderates.
        self.assertEqual(denied.code, 403)

        pending = self.root.get("/api/v1/admin/explore/pending")
        self.assertEqual(pending.code, 200)
        question_id = pending.json["items"][0]["question_id"]
        approved = self.call(
            self.root, "POST", "/api/v1/admin/explore/moderate",
            {"question_id": question_id, "action": "approve"},
        )
        self.assertEqual(approved.code, 200)
        self.assertEqual(approved.json["status"], "approved")
        self.assertIn("explore_moderate", self.audit_actions())


class PureRuleTests(unittest.TestCase):
    """The escalation rules in isolation, without HTTP."""

    def test_role_change_rules(self) -> None:
        from gamas.web_rbac import role_change_error

        self.assertEqual(
            role_change_error(
                actor_id=1, actor_role="admin", target_id=2,
                target_current="user", target_new="admin",
            ),
            "forbidden",
        )
        self.assertEqual(
            role_change_error(
                actor_id=1, actor_role="super_admin", target_id=1,
                target_current="super_admin", target_new="user",
            ),
            "self_role_change",
        )
        self.assertEqual(
            role_change_error(
                actor_id=1, actor_role="super_admin", target_id=2,
                target_current="user", target_new="wizard",
            ),
            "invalid_role",
        )
        self.assertIsNone(
            role_change_error(
                actor_id=1, actor_role="super_admin", target_id=2,
                target_current="user", target_new="admin",
            )
        )

    def test_permission_map_covers_every_documented_capability(self) -> None:
        from gamas.web_rbac import PERMISSIONS, ROLE_ADMIN, ROLE_SUPER, has_role

        self.assertEqual(PERMISSIONS["admin.users.role"], ROLE_SUPER)
        self.assertEqual(PERMISSIONS["admin.credits.grant"], ROLE_SUPER)
        self.assertEqual(PERMISSIONS["admin.blog.delete"], ROLE_SUPER)
        self.assertTrue(has_role(ROLE_ADMIN, PERMISSIONS["admin.blog.write"]))
        self.assertFalse(has_role(ROLE_ADMIN, PERMISSIONS["admin.users.role"]))


if __name__ == "__main__":
    unittest.main()
