"""Shared harness for :mod:`tests.test_api_route_contract`.

Builds one deterministic, offline app instance (temporary SQLite file, fake
SPA dist, in-memory OTP sender, sandbox payment gateway) and calls it like a
WSGI server would, returning ``(status_code, top_level_shape)``.

The shape of a JSON object is its sorted top-level key list; any other body is
described by its media type so redirects, the SPA shell and HEAD responses are
characterized too.
"""

from __future__ import annotations

import io
import itertools
import json
import tempfile
from pathlib import Path
from typing import Any

from gamas import web_auth
from gamas.payment_gateway import SandboxMockPaymentGateway
from gamas.webapp_api import make_wsgi_app
from tests.support import make_settings
from tests.test_webapp_api import create_web_session_headers_sync

ADMIN_USER_ID = 1
MEMBER_USER_ID = 2

_ip_counter = itertools.count(1)


class _NullSender:
    """OTP double: accepts every message, delivers nothing."""

    def send(self, *, to_email: str, purpose: str, code: str) -> bool:
        return True


class ContractApp:
    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        dist = root / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<!doctype html><html>shell</html>", encoding="utf-8")
        (dist / "assets" / "index-DEADBEEF.js").write_text("console.log(1)", encoding="utf-8")
        (dist / "manifest.webmanifest").write_text("{}", encoding="utf-8")
        (dist / "sw.js").write_text("// worker", encoding="utf-8")
        settings = make_settings(
            db_path=root / "contract.sqlite3",
            temp_dir=root / "tmp",
            admin_ids=frozenset({ADMIN_USER_ID}),
        )
        common: dict[str, Any] = {
            "web_dist": dist,
            "private_assets_dir": root / "private",
            "otp_sender": _NullSender(),
            "gateway": SandboxMockPaymentGateway(),
        }
        self.app = make_wsgi_app(settings, **common)
        self.root_app = make_wsgi_app(settings, root_spa=True, **common)
        self.member = create_web_session_headers_sync(settings.db_path, MEMBER_USER_ID, "Member")
        self.admin = create_web_session_headers_sync(settings.db_path, ADMIN_USER_ID, "Admin")
        # A CSRF pair with no session: what an anonymous browser that loaded
        # /auth/session sends to the public auth POST endpoints.
        token = web_auth.new_token()
        self.anon_csrf = {
            "Cookie": f"{web_auth.CSRF_COOKIE}={token}",
            web_auth.CSRF_HEADER: token,
        }

    def close(self) -> None:
        self.tmp.cleanup()

    def call(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
        root: bool = False,
        https: bool = False,
    ) -> tuple[int, Any, dict[str, str]]:
        raw = b"" if body is None else json.dumps(body).encode("utf-8")
        captured: list[tuple[str, list[tuple[str, str]]]] = []

        def start_response(status, response_headers, _exc=None):
            captured.append((status, list(response_headers)))

        path_only, _, query = path.partition("?")
        n = next(_ip_counter)
        environ: dict[str, Any] = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path_only,
            "QUERY_STRING": query,
            "CONTENT_LENGTH": str(len(raw)),
            "CONTENT_TYPE": "application/json",
            "wsgi.input": io.BytesIO(raw),
            "wsgi.url_scheme": "https" if https else "http",
            # A unique client address per call keeps the per-IP auth budgets
            # from turning a later row into a 429.
            "REMOTE_ADDR": f"10.{(n >> 16) & 255}.{(n >> 8) & 255}.{n & 255}",
            "HTTP_HOST": "testserver",
        }
        for key, value in (headers or {}).items():
            environ[f"HTTP_{key.upper().replace('-', '_')}"] = value
        target = self.root_app if root else self.app
        result = target(environ, start_response)
        data = b"".join(result)
        if hasattr(result, "close"):
            result.close()
        status, response_headers = captured[0]
        header_map = dict(response_headers)
        return int(status.split(" ", 1)[0]), shape_of(header_map, data, method), header_map


def shape_of(headers: dict[str, str], data: bytes, method: str) -> Any:
    ctype = headers.get("Content-Type", "")
    if method == "HEAD" or not data:
        return f"empty:{ctype.split(';', 1)[0]}"
    if ctype.startswith("application/json"):
        payload = json.loads(data.decode("utf-8"))
        if isinstance(payload, dict):
            return sorted(payload)
        return type(payload).__name__
    media = ctype.split(";", 1)[0]
    # ``mimetypes`` answers application/javascript on Python 3.11 and
    # text/javascript on 3.12+; both are the same contract.
    return "javascript" if media.endswith("/javascript") else media
