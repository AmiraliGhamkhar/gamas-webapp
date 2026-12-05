"""The API-only entry point must not start the bot or bypass authentication."""

import io
import json
import unittest
from unittest.mock import patch

import web_wsgi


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
    def test_health_does_not_start_bot(self):
        with patch("gamas_bot.launcher.ensure_running", side_effect=AssertionError("bot started")):
            status, body = request("/api/health")
        self.assertEqual(status, "200 OK")
        self.assertEqual(body, {"status": "ok"})

    def test_private_route_still_requires_authentication(self):
        status, _ = request("/api/v1/me")
        self.assertEqual(status, "401 Unauthorized")
