"""Root SPA deployment must not expose files or turn API misses into HTML."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from gamas_bot.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_capacity_improvements import _call_full


class RootWebAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        dist = root / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<html>shell</html>", encoding="utf-8")
        (dist / "assets" / "index-DEADBEEF.js").write_text("console.log(1)", encoding="utf-8")
        (dist / "assets" / "plain.js").write_text("plain", encoding="utf-8")
        (dist / "manifest.webmanifest").write_text("{}", encoding="utf-8")
        (dist / "sw.js").write_text("// worker", encoding="utf-8")
        (dist / ".env").write_text("secret", encoding="utf-8")
        (dist / "records.db").write_text("private", encoding="utf-8")
        (dist / "receipt.txt").write_text("private", encoding="utf-8")
        (root / "secret.js").write_text("private", encoding="utf-8")
        (dist / "assets" / "link.js").symlink_to(root / "secret.js")
        self.app = make_wsgi_app(
            make_settings(db_path=root / "g.db", temp_dir=root / "tmp"),
            miniapp_dist=dist, root_spa=True,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_root_and_history_fallback(self) -> None:
        for path in ("/", "/login", "/dashboard", "/nested/route"):
            status, headers, body = _call_full(self.app, "GET", path)
            self.assertEqual(status, "200 OK")
            self.assertEqual(body, b"<html>shell</html>")
            self.assertEqual(headers["Cache-Control"], "no-store")
        status, headers, body = _call_full(self.app, "HEAD", "/login")
        self.assertEqual(status, "200 OK")
        self.assertEqual(body, b"")
        self.assertEqual(int(headers["Content-Length"]), len(b"<html>shell</html>"))

    def test_static_content_types_and_cache(self) -> None:
        status, headers, _ = _call_full(self.app, "GET", "/assets/index-DEADBEEF.js")
        self.assertEqual(status, "200 OK")
        self.assertIn("javascript", headers["Content-Type"])
        self.assertIn("immutable", headers["Cache-Control"])
        _, headers, _ = _call_full(self.app, "GET", "/assets/plain.js")
        self.assertNotIn("immutable", headers["Cache-Control"])
        _, headers, _ = _call_full(self.app, "GET", "/manifest.webmanifest")
        self.assertEqual(headers["Content-Type"], "application/manifest+json")
        self.assertEqual(headers["Cache-Control"], "no-store")
        _, headers, _ = _call_full(self.app, "GET", "/sw.js")
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_api_and_private_paths_do_not_fall_back(self) -> None:
        status, headers, body = _call_full(self.app, "GET", "/api/health")
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("Set-Cookie", headers)
        self.assertIn(b'"status": "ok"', body)
        status, headers, _ = _call_full(self.app, "GET", "/api/v1/me")
        self.assertEqual(status, "401 Unauthorized")
        self.assertEqual(headers["Cache-Control"], "no-store")
        for path in ("/api", "/api/unknown", "/.env", "/records.db", "/receipt.txt",
                     "/assets/link.js", "/../secret.js", "/assets/missing.js"):
            status, _, _ = _call_full(self.app, "GET", path)
            self.assertEqual(status, "404 Not Found", path)
        status, _, _ = _call_full(self.app, "POST", "/login")
        self.assertEqual(status, "404 Not Found")
