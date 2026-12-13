"""Every response from ``make_wsgi_app`` carries the baseline security headers.

The headers are applied by one middleware (``with_security_headers``), so API
JSON, the admin dispatcher, the SPA shell, static assets, redirects and errors
all get them. HSTS is HTTPS-only; the report-only CSP is only on HTML documents.
"""

from __future__ import annotations

import io
import unittest

from gamas.webapp_api import (
    HSTS_VALUE,
    SPA_CONTENT_SECURITY_POLICY,
    apply_security_headers,
)
from tests._route_contract_harness import ContractApp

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
                self.assertNotIn("Content-Security-Policy-Report-Only", headers)

    def test_redirect_response(self) -> None:
        status, headers = self._headers("GET", "/api/v1/payments/callback")
        self.assertEqual(status, 303)
        self.assertIn("Location", headers)
        self._assert_baseline(headers)

    def test_spa_html_gets_report_only_csp(self) -> None:
        for path, root in (("/app", False), ("/app/dashboard", False), ("/", True), ("/login", True)):
            with self.subTest(path=path, root=root):
                status, headers = self._headers("GET", path, root=root)
                self.assertEqual(status, 200)
                self.assertTrue(headers["Content-Type"].startswith("text/html"))
                self._assert_baseline(headers)
                self.assertEqual(
                    headers["Content-Security-Policy-Report-Only"], SPA_CONTENT_SECURITY_POLICY
                )
                # Report-only for now: the enforcing header is not sent.
                self.assertNotIn("Content-Security-Policy", headers)

    def test_csp_directives(self) -> None:
        directives = dict(
            part.strip().split(" ", 1) for part in SPA_CONTENT_SECURITY_POLICY.split(";")
        )
        self.assertEqual(directives["default-src"], "'self'")
        self.assertEqual(directives["frame-ancestors"], "'none'")
        self.assertEqual(directives["object-src"], "'none'")
        self.assertEqual(directives["base-uri"], "'self'")
        self.assertEqual(directives["img-src"], "'self' data: blob:")
        self.assertIn("'wasm-unsafe-eval'", directives["script-src"])
        self.assertNotIn("'unsafe-eval'", directives["script-src"])
        self.assertNotIn("'unsafe-inline'", directives["script-src"])
        self.assertEqual(directives["worker-src"], "'self' blob:")

    def test_static_assets_get_headers_but_no_csp(self) -> None:
        for path in ("/app/assets/index-DEADBEEF.js", "/app/sw.js", "/app/manifest.webmanifest"):
            with self.subTest(path=path):
                status, headers = self._headers("GET", path)
                self.assertEqual(status, 200)
                self._assert_baseline(headers)
                self.assertNotIn("Content-Security-Policy-Report-Only", headers)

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
        self.assertIn("Content-Security-Policy-Report-Only", headers)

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
        self.assertNotIn("Content-Security-Policy-Report-Only", out)
        self.assertEqual(out["X-Content-Type-Options"], "nosniff")

    def test_handler_supplied_csp_is_not_overridden(self) -> None:
        out = apply_security_headers(
            {},
            [
                ("Content-Type", "text/html"),
                ("Content-Security-Policy", "default-src 'none'"),
            ],
        )
        self.assertNotIn("content-security-policy-report-only", _names(out))
        self.assertEqual(dict(out)["Content-Security-Policy"], "default-src 'none'")

    def test_inline_html_gets_report_only_policy(self) -> None:
        out = dict(apply_security_headers({}, [("Content-Type", "text/html; charset=utf-8")]))
        self.assertEqual(out["Content-Security-Policy-Report-Only"], SPA_CONTENT_SECURITY_POLICY)


if __name__ == "__main__":
    unittest.main()
