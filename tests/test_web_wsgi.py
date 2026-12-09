"""The API-only entry point must not start the bot or bypass authentication."""

import io
import json
import unittest
import web_wsgi
from gamas.db import Database


def request(path: str) -> tuple[str, dict]:
    status = []
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "CONTENT_LENGTH": "0",
        "wsgi.input": io.BytesIO(),
    }
    body = b"".join(web_wsgi.application(environ, lambda s, h: status.append(s)))
    return status[0], json.loads(body)


class WebEntryTests(unittest.TestCase):
    def test_health_works_without_any_transport_startup(self):
        status, body = request("/api/health")
        self.assertEqual(status, "200 OK")
        self.assertEqual(body, {"status": "ok"})

    def test_private_route_still_requires_authentication(self):
        status, _ = request("/api/v1/me")
        self.assertEqual(status, "401 Unauthorized")

    def test_retired_transport_adapters_are_not_exposed_by_database(self):
        for name in (
            "canonical_user_for_telegram",
            "legacy_user_for_canonical",
            "save_pending_gate_action",
            "take_pending_gate_action",
            "users_for_membership_sweep",
            "broadcast_create_run",
            "broadcast_checkpoint",
        ):
            with self.subTest(name=name):
                self.assertFalse(hasattr(Database, name))
