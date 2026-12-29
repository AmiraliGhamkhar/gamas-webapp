"""Regression tests for cPanel (2 GB RAM / 3 vCPU) concurrency, admin loop, scrypt pool & SPA SEO."""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from unittest import mock

import pytest

from gamas import web_admin, web_auth
from gamas.db_broker import DatabaseBroker
from gamas.web.app import build_app
from gamas.web.deps import AppContext
from gamas.web.spa import _inject_seo_meta


def test_db_broker_read_does_not_block_behind_write_guard(tmp_path: Path) -> None:
    db_path = tmp_path / "wal_read_test.sqlite3"
    broker = DatabaseBroker()
    write_entered = threading.Event()
    release_write = threading.Event()
    read_finished_during_write = False

    async def _slow_write(db):
        write_entered.set()
        while not release_write.is_set():
            await asyncio.sleep(0.01)
        return "write_done"

    async def _fast_read(db):
        cur = await db.read_db.execute("SELECT 1")
        row = await cur.fetchone()
        return int(row[0])

    try:
        # Warm up DB schema first
        assert broker.run_sync(db_path, _fast_read) == 1

        writer = threading.Thread(target=lambda: broker.run_sync(db_path, _slow_write))
        writer.start()
        assert write_entered.wait(timeout=3.0)

        t0 = time.monotonic()
        val = broker.run_read_sync(db_path, _fast_read)
        elapsed = time.monotonic() - t0
        read_finished_during_write = val == 1 and not release_write.is_set()

        release_write.set()
        writer.join(timeout=5.0)
        assert read_finished_during_write, f"Read was blocked behind write guard ({elapsed:.2f}s)"
    finally:
        broker.close()


def test_scrypt_workers_bounded_for_cpanel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GAMAS_SCRYPT_THREADS", raising=False)
    assert web_auth._scrypt_workers() == 2

    monkeypatch.setenv("GAMAS_SCRYPT_THREADS", "1")
    assert web_auth._scrypt_workers() == 1

    monkeypatch.setenv("GAMAS_SCRYPT_THREADS", "99")
    assert web_auth._scrypt_workers() == 4

    monkeypatch.setenv("GAMAS_SCRYPT_THREADS", "invalid")
    assert web_auth._scrypt_workers() == 2


def test_web_admin_handle_uses_run_db_without_asyncio_run() -> None:
    called_via_run_db = False

    def fake_run_db(fn):
        nonlocal called_via_run_db
        called_via_run_db = True
        return ("403 Forbidden", {"error": "forbidden"})

    captured: list[tuple[str, list[tuple[str, str]]]] = []

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        captured.append((status, headers))

    with mock.patch("gamas.web_admin.asyncio.run", side_effect=AssertionError("must not call asyncio.run")):
        body = web_admin.handle(
            {"REQUEST_METHOD": "GET", "PATH_INFO": "/api/v1/admin/overview", "QUERY_STRING": ""},
            start_response,
            cfg=mock.MagicMock(admin_ids=set()),
            method="GET",
            path="/api/v1/admin/overview",
            user_id=1,
            run_db=fake_run_db,
        )

    assert called_via_run_db
    assert body is not None
    assert captured[0][0] == "403 Forbidden"


def test_spa_seo_meta_injection_escapes_html_and_replaces_tags(tmp_path: Path) -> None:
    raw = (
        '<!doctype html><html><head>'
        '<meta property="og:type" content="website" />'
        '<meta property="og:title" content="گاماس" />'
        '<meta property="og:description" content="desc" />'
        '<meta name="description" content="desc" />'
        '<title>گاماس</title>'
        '</head><body><div id="root"></div></body></html>'
    ).encode("utf-8")

    out = _inject_seo_meta(
        raw,
        title='جزوه <script>alert("x")</script> — وبلاگ گاماس',
        description='توضیح "آزمایشی" مقاله',
        og_type="article",
    ).decode("utf-8")

    assert "<script>" not in out
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in out
    assert 'property="og:type" content="article"' in out
    assert 'name="description" content="توضیح &quot;آزمایشی&quot; مقاله"' in out


def test_spa_serves_static_route_seo_meta_on_features(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(
        '<!doctype html><html><head>'
        '<meta property="og:type" content="website" />'
        '<meta property="og:title" content="گاماس" />'
        '<meta property="og:description" content="old" />'
        '<meta name="description" content="old" />'
        '<title>گاماس</title>'
        '</head><body><div id="root"></div></body></html>',
        encoding="utf-8",
    )
    settings = mock.MagicMock(db_path=tmp_path / "app.sqlite3")
    deps = AppContext(
        settings=settings,
        web_dist=dist,
        private_assets_dir=None,
        root_spa=True,
        otp_delivery=None,
        pay_gateway=None,
    )
    app = build_app(deps)
    captured: list[str] = []

    def start_response(status: str, _headers: list[tuple[str, str]]) -> None:
        captured.append(status)

    chunks = app(
        {"REQUEST_METHOD": "GET", "PATH_INFO": "/features", "QUERY_STRING": ""},
        start_response,
    )
    html_out = b"".join(chunks).decode("utf-8")
    assert captured[0] == "200 OK"
    assert "امکانات گاماس" in html_out
