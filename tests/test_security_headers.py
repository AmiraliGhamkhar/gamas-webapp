"""Every response from ``make_wsgi_app`` carries the baseline security headers.

The headers are applied by one middleware (``with_security_headers``), so API
JSON, the admin dispatcher, the SPA shell, static assets, redirects and errors
all get them. HSTS is HTTPS-only; the enforced CSP is on HTML documents and
scripts (which is what governs a worker).
"""

from __future__ import annotations

import base64
import hashlib
import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamas.webapp_api import (
    HSTS_VALUE,
    SPA_CONTENT_SECURITY_POLICY,
    apply_security_headers,
)
from gamas.web.security_headers import spa_content_security_policy
from gamas.webapp_api import make_wsgi_app
from tests._route_contract_harness import ContractApp

ROOT = Path(__file__).resolve().parents[1]
CSP = "Content-Security-Policy"
REPORT_ONLY = "Content-Security-Policy-Report-Only"

# Written out literally: any change to the shipped policy must be reviewed here.
EXPECTED_POLICY = {
    "default-src": "'self'",
    "script-src": "'self' 'wasm-unsafe-eval'",
    "style-src": "'self' 'sha256-HASH'",
    "img-src": "'self' data:",
    "font-src": "'self'",
    "connect-src": "'self'",
    "media-src": "'self' blob:",
    "worker-src": "'self' blob:",
    "manifest-src": "'self'",
    "frame-src": "'none'",
    "object-src": "'none'",
    "base-uri": "'self'",
    "form-action": "'self'",
    "frame-ancestors": "'none'",
}


def _directives(policy: str) -> dict[str, str]:
    pairs = [part.strip().split(" ", 1) for part in policy.split(";")]
    assert len(pairs) == len({name for name, _ in pairs}), "duplicate directive"
    return dict(pairs)


def _offline_page() -> str:
    return (ROOT / "web" / "public" / "offline.html").read_text(encoding="utf-8")

BASELINE = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Frame-Options": "DENY",
}


def _names(raw: list[tuple[str, str]]) -> list[str]:
    return [name.lower() for name, _value in raw]


class SecurityHeadersOnEveryResponseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.contract = ContractApp()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.contract.close()

    def _headers(self, method: str, path: str, **kwargs) -> tuple[int, dict[str, str]]:
        status, _shape, headers = self.contract.call(method, path, **kwargs)
        return status, headers

    def _assert_baseline(self, headers: dict[str, str]) -> None:
        for name, value in BASELINE.items():
            self.assertEqual(headers.get(name), value, name)

    def test_api_json_responses(self) -> None:
        for method, path, kwargs in (
            ("GET", "/api/health", {}),
            ("GET", "/api/v1/plans", {}),
            ("GET", "/api/v1/me", {}),  # 401
            ("GET", "/api/v1/nope", {}),  # 404
            ("GET", "/api/v1/me", {"headers": self.contract.member}),
            ("GET", "/api/v1/admin/overview", {"headers": self.contract.admin}),
            ("POST", "/api/v1/auth/login", {"body": {}}),  # 403 csrf
        ):
            with self.subTest(path=path, method=method):
                _status, headers = self._headers(method, path, **kwargs)
                self._assert_baseline(headers)
                self.assertNotIn(CSP, headers)
                self.assertNotIn(REPORT_ONLY, headers)

    def test_redirect_response(self) -> None:
        status, headers = self._headers("GET", "/api/v1/payments/callback")
        self.assertEqual(status, 303)
        self.assertIn("Location", headers)
        self._assert_baseline(headers)

    def test_spa_html_gets_the_enforced_csp(self) -> None:
        for path, root in (("/app", False), ("/app/dashboard", False), ("/", True), ("/login", True)):
            with self.subTest(path=path, root=root):
                status, headers = self._headers("GET", path, root=root)
                self.assertEqual(status, 200)
                self.assertTrue(headers["Content-Type"].startswith("text/html"))
                self._assert_baseline(headers)
                self.assertEqual(headers[CSP], SPA_CONTENT_SECURITY_POLICY)
                self.assertNotIn(REPORT_ONLY, headers)

    def test_scripts_carry_the_policy_that_governs_workers(self) -> None:
        for path in ("/app/assets/index-DEADBEEF.js", "/app/sw.js"):
            with self.subTest(path=path):
                status, headers = self._headers("GET", path)
                self.assertEqual(status, 200)
                self._assert_baseline(headers)
                self.assertEqual(headers[CSP], SPA_CONTENT_SECURITY_POLICY)

    def test_other_static_assets_get_headers_but_no_csp(self) -> None:
        status, headers = self._headers("GET", "/app/manifest.webmanifest")
        self.assertEqual(status, 200)
        self._assert_baseline(headers)
        self.assertNotIn(CSP, headers)

    def test_range_and_head_responses(self) -> None:
        status, headers = self._headers(
            "GET", "/app/assets/index-DEADBEEF.js", headers={"Range": "bytes=0-3"}
        )
        self.assertEqual(status, 206)
        self._assert_baseline(headers)
        status, headers = self._headers(
            "GET", "/app/assets/index-DEADBEEF.js", headers={"Range": "bytes=999-"}
        )
        self.assertEqual(status, 416)
        self._assert_baseline(headers)
        status, headers = self._headers("HEAD", "/app")
        self.assertEqual(status, 200)
        self._assert_baseline(headers)
        self.assertEqual(headers[CSP], SPA_CONTENT_SECURITY_POLICY)

    def test_hsts_only_on_https(self) -> None:
        _status, headers = self._headers("GET", "/api/health")
        self.assertNotIn("Strict-Transport-Security", headers)
        _status, headers = self._headers("GET", "/api/health", https=True)
        self.assertEqual(headers["Strict-Transport-Security"], HSTS_VALUE)
        _status, headers = self._headers(
            "GET", "/app", headers={"X-Forwarded-Proto": "https"}
        )
        self.assertEqual(headers["Strict-Transport-Security"], HSTS_VALUE)
        _status, headers = self._headers(
            "GET", "/app", headers={"X-Forwarded-Proto": "http"}
        )
        self.assertNotIn("Strict-Transport-Security", headers)

    def test_no_header_is_duplicated(self) -> None:
        captured: list[list[tuple[str, str]]] = []

        def start_response(_status, response_headers, _exc=None):
            captured.append(list(response_headers))

        environ = {
            "REQUEST_METHOD": "GET",
            "PATH_INFO": "/api/health",
            "QUERY_STRING": "",
            "wsgi.input": io.BytesIO(b""),
            "wsgi.url_scheme": "https",
        }
        b"".join(self.contract.app(environ, start_response))
        names = _names(captured[0])
        self.assertEqual(len(names), len(set(names)), names)


class ApplySecurityHeadersUnitTests(unittest.TestCase):
    def test_existing_values_are_kept(self) -> None:
        out = apply_security_headers(
            {"wsgi.url_scheme": "http"},
            [("Content-Type", "text/plain"), ("X-Frame-Options", "SAMEORIGIN")],
        )
        self.assertEqual(dict(out)["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(_names(out).count("x-frame-options"), 1)

    def test_attachment_html_download_keeps_its_own_policy(self) -> None:
        # Learning/review HTML artifacts are downloaded as attachments and
        # carry their own meta CSP; the SPA policy must not be layered on.
        out = dict(
            apply_security_headers(
                {},
                [
                    ("Content-Type", "text/html; charset=utf-8"),
                    ("Content-Disposition", 'attachment; filename="review.html"'),
                ],
            )
        )
        self.assertNotIn(CSP, out)
        self.assertEqual(out["X-Content-Type-Options"], "nosniff")

    def test_handler_supplied_csp_is_not_overridden(self) -> None:
        out = apply_security_headers(
            {},
            [
                ("Content-Type", "text/html"),
                ("Content-Security-Policy", "default-src 'none'"),
            ],
        )
        self.assertEqual(_names(out).count("content-security-policy"), 1)
        self.assertEqual(dict(out)["Content-Security-Policy"], "default-src 'none'")

    def test_inline_html_gets_the_enforced_policy(self) -> None:
        out = dict(apply_security_headers({}, [("Content-Type", "text/html; charset=utf-8")]))
        self.assertEqual(out[CSP], SPA_CONTENT_SECURITY_POLICY)
        self.assertNotIn(REPORT_ONLY, out)


class PolicyTests(unittest.TestCase):
    def test_exact_policy(self) -> None:
        directives = _directives(SPA_CONTENT_SECURITY_POLICY)
        directives["style-src"] = re.sub(r"sha256-[^']+", "sha256-HASH", directives["style-src"])
        self.assertEqual(directives, EXPECTED_POLICY)

    def test_no_unsafe_or_wildcard_sources(self) -> None:
        for name, value in _directives(SPA_CONTENT_SECURITY_POLICY).items():
            tokens = value.split()
            with self.subTest(directive=name):
                for banned in ("'unsafe-inline'", "'unsafe-eval'", "'unsafe-hashes'", "*", "https:", "http:"):
                    self.assertNotIn(banned, tokens)
        self.assertNotIn("blob:", _directives(SPA_CONTENT_SECURITY_POLICY)["script-src"])
        self.assertNotIn("data:", _directives(SPA_CONTENT_SECURITY_POLICY)["script-src"])

    def test_offline_page_style_matches_the_hash(self) -> None:
        styles = re.findall(r"<style>(.*?)</style>", _offline_page(), re.S)
        self.assertEqual(len(styles), 1)
        digest = base64.b64encode(hashlib.sha256(styles[0].encode()).digest()).decode()
        self.assertIn(f"'sha256-{digest}'", _directives(SPA_CONTENT_SECURITY_POLICY)["style-src"])

    def test_shipped_html_needs_no_inline_script_or_style_attribute(self) -> None:
        index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        for page in (index, _offline_page()):
            self.assertIsNone(re.search(r"<[^>]*\s(?:on[a-z]+|style)\s*=", page, re.I))
            self.assertNotIn("javascript:", page.lower())
            for tag, body in re.findall(r"<script([^>]*)>(.*?)</script>", page, re.S):
                self.assertIn("src=", tag)
                self.assertEqual(body.strip(), "")

    def test_operator_origins_are_added_only_where_configured(self) -> None:
        directives = _directives(spa_content_security_policy(
            connect_src="https://models.example.com/, https://cdn.example.com:8443",
            img_src="https://images.example.com",
        ))
        self.assertEqual(
            directives["connect-src"],
            "'self' https://models.example.com https://cdn.example.com:8443",
        )
        self.assertEqual(directives["img-src"], "'self' data: https://images.example.com")
        self.assertEqual(directives["script-src"], "'self' 'wasm-unsafe-eval'")

    def test_invalid_operator_origins_cannot_weaken_the_policy(self) -> None:
        hostile = (
            "* https: http://a.example https://*.example.com 'unsafe-inline' "
            "https://a.example/path https://a.example;script-src data: blob:"
        )
        with self.assertLogs("gamas.web.security_headers", "WARNING"):
            policy = spa_content_security_policy(connect_src=hostile, img_src=hostile)
        self.assertEqual(policy, SPA_CONTENT_SECURITY_POLICY)

    def test_the_app_reads_operator_origins_from_the_environment(self) -> None:
        with tempfile.TemporaryDirectory() as dist:
            (Path(dist) / "index.html").write_text("<!doctype html>", encoding="utf-8")
            with mock.patch.dict("os.environ", {"GAMAS_CSP_IMG_SRC": "https://images.example.com"}):
                app = make_wsgi_app(root_spa=True, web_dist=Path(dist))
            captured: dict[str, str] = {}
            environ = {"REQUEST_METHOD": "GET", "PATH_INFO": "/", "wsgi.input": io.BytesIO(b"")}
            b"".join(app(environ, lambda _s, h, _e=None: captured.update(h)))
        self.assertIn("img-src 'self' data: https://images.example.com", captured[CSP])


if __name__ == "__main__":
    unittest.main()
