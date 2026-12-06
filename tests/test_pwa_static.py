"""The PWA artifact set must be servable by the root SPA deployment.

Mirrors docs/PWA.md: the manifest, the service worker, the offline fallback
and the icons all live in miniapp/dist; the WSGI layer must publish them
without weakening the API/static split asserted in tests/test_root_webapp.py.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from gamas_bot.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_capacity_improvements import _call_full

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c626001000000ffff030000060005"
    "57bfabd40000000049454e44ae426082"
)


class PwaStaticServingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        dist = root / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "icons").mkdir()
        (dist / "index.html").write_text("<html>shell</html>", encoding="utf-8")
        (dist / "offline.html").write_text("<html>offline</html>", encoding="utf-8")
        (dist / "sw.js").write_text('const SW_VERSION = "0123456789abcdef";\n', encoding="utf-8")
        (dist / "manifest.webmanifest").write_text(
            json.dumps({
                "name": "gamas",
                "short_name": "gamas",
                "start_url": "/",
                "scope": "/",
                "display": "standalone",
                "theme_color": "#FBF8F1",
                "background_color": "#FBF8F1",
                "icons": [
                    {"src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                    {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
                ],
            }),
            encoding="utf-8",
        )
        for name in ("icon-192.png", "icon-512.png", "icon-maskable-512.png", "favicon-32.png"):
            (dist / "icons" / name).write_bytes(PNG_1PX)
        (dist / "apple-touch-icon.png").write_bytes(PNG_1PX)
        (dist / "assets" / "index-DEADBEEF.js").write_text("console.log(1)", encoding="utf-8")
        self.app = make_wsgi_app(
            make_settings(db_path=root / "g.db", temp_dir=root / "tmp"),
            miniapp_dist=dist,
            root_spa=True,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_manifest_is_served_as_installable_metadata(self) -> None:
        status, headers, body = _call_full(self.app, "GET", "/manifest.webmanifest")
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Content-Type"], "application/manifest+json")
        self.assertEqual(headers["Cache-Control"], "no-store")
        parsed = json.loads(body)
        self.assertEqual(parsed["display"], "standalone")
        self.assertEqual(parsed["scope"], "/")

    def test_service_worker_is_served_no_store_and_javascript(self) -> None:
        status, headers, _ = _call_full(self.app, "GET", "/sw.js")
        self.assertEqual(status, "200 OK")
        self.assertIn("javascript", headers["Content-Type"])
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_offline_fallback_and_icons_are_published(self) -> None:
        for path, ctype in (
            ("/offline.html", "text/html"),
            ("/icons/icon-192.png", "image/png"),
            ("/icons/icon-512.png", "image/png"),
            ("/icons/icon-maskable-512.png", "image/png"),
            ("/icons/favicon-32.png", "image/png"),
            ("/apple-touch-icon.png", "image/png"),
        ):
            status, headers, _ = _call_full(self.app, "GET", path)
            self.assertEqual(status, "200 OK", path)
            self.assertIn(ctype, headers["Content-Type"], path)

    def test_tinyasr_artifacts_are_not_swallowed_by_the_spa(self) -> None:
        # Absent model files must 404 with JSON, never the SPA shell.
        for path in (
            "/tinyasr/models/tinyasr-fa.tzf.gz",
            "/tinyasr/wasm/tinyasr.wasm",
        ):
            status, _, body = _call_full(self.app, "GET", path)
            self.assertEqual(status, "404 Not Found", path)
            self.assertNotIn(b"shell", body)

    def test_tinyasr_artifacts_are_served_when_deployed(self) -> None:
        # fetch_tinyasr_assets.py writes miniapp/public/tinyasr/, which Vite
        # copies into dist — the WSGI layer must publish those public GPL
        # binaries (never by falling back to HTML).
        root = Path(self.tmp.name)
        dist = root / "dist2"
        (dist / "assets").mkdir(parents=True)
        (dist / "tinyasr" / "models").mkdir(parents=True)
        (dist / "tinyasr" / "wasm").mkdir(parents=True)
        (dist / "index.html").write_text("<html>shell</html>", encoding="utf-8")
        (dist / "offline.html").write_text("<html>offline</html>", encoding="utf-8")
        (dist / "manifest.webmanifest").write_text("{}", encoding="utf-8")
        (dist / "sw.js").write_text("// worker", encoding="utf-8")
        (dist / "tinyasr" / "models" / "tinyasr-fa.tzf.gz").write_bytes(b"model-bytes")
        (dist / "tinyasr" / "wasm" / "tinyasr.wasm").write_bytes(b"wasm-bytes")

        app = make_wsgi_app(
            make_settings(db_path=root / "g2.db", temp_dir=root / "tmp2"),
            miniapp_dist=dist,
            root_spa=True,
        )
        status, _, body = _call_full(app, "GET", "/tinyasr/models/tinyasr-fa.tzf.gz")
        self.assertEqual(status, "200 OK")
        self.assertNotIn(b"shell", body)
        self.assertEqual(body, b"model-bytes")
        status, headers, body = _call_full(app, "GET", "/tinyasr/wasm/tinyasr.wasm")
        self.assertEqual(status, "200 OK")
        self.assertIn("wasm", headers["Content-Type"])
        self.assertEqual(body, b"wasm-bytes")

    def test_hashed_assets_are_immutable(self) -> None:
        _, headers, _ = _call_full(self.app, "GET", "/assets/index-DEADBEEF.js")
        self.assertIn("immutable", headers["Cache-Control"])


if __name__ == "__main__":
    unittest.main()
