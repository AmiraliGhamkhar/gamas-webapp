"""AUD-008: request budgets shared across processes, and proxy addresses."""

from __future__ import annotations

import io
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest import mock

import pytest

from gamas.payment_gateway import SandboxMockPaymentGateway
from gamas.web.client_ip import parse_trusted_proxies, resolve_client_ip
from gamas.web.limiters import (
    SharedSlidingWindowLimiter,
    SharedWindowStore,
    SlidingWindowLimiter,
    build_limiters,
)
from gamas.webapp_api import make_wsgi_app
from tests.support import make_settings

ROOT = Path(__file__).resolve().parent.parent


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def _clean_env():
    names = [
        n
        for n in os.environ
        if n.startswith("GAMAS_RATE_LIMIT_") or n == "GAMAS_TRUSTED_PROXIES"
    ]
    with mock.patch.dict(os.environ):
        for name in names:
            del os.environ[name]
        yield


@pytest.fixture
def tmp():
    with tempfile.TemporaryDirectory() as directory:
        yield Path(directory)


def _shared(path: Path, limit: int = 3, bucket: str = "b", **store_kwargs):
    return SharedSlidingWindowLimiter(
        SharedWindowStore(path, **store_kwargs), bucket, limit, 60
    )


def _rows(path: Path) -> int:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT COUNT(*) FROM hits").fetchone()[0]
    finally:
        conn.close()


# -- single process ----------------------------------------------------------


def test_memory_window_slides_and_ignores_rejections() -> None:
    clock = Clock()
    limiter = SlidingWindowLimiter(2, 60, clock=clock)
    assert [limiter.allow("a") for _ in range(4)] == [True, True, False, False]
    assert limiter.allow("b")
    clock.now += 60
    assert [limiter.allow("a") for _ in range(3)] == [True, True, False]


def test_memory_keys_are_bounded() -> None:
    limiter = SlidingWindowLimiter(2, 60, max_keys=10, clock=Clock())
    for number in range(500):
        assert limiter.allow(str(number))
    assert len(limiter._hits) == 10
    assert limiter.has_room("never-seen") and len(limiter._hits) == 10


# -- shared storage ----------------------------------------------------------


def test_instances_sharing_a_file_share_the_budget(tmp: Path) -> None:
    first, second = _shared(tmp / "r.db"), _shared(tmp / "r.db")
    assert first.allow("ip") and second.allow("ip") and first.allow("ip")
    assert not second.allow("ip")
    assert not first.allow("ip")
    assert second.allow("other-ip")
    assert _shared(tmp / "r.db", bucket="otp").allow("ip")


def test_concurrent_requests_never_exceed_the_budget(tmp: Path) -> None:
    limiters = [_shared(tmp / "r.db", limit=25, busy_timeout=30) for _ in range(4)]
    results: list[bool] = []
    barrier = threading.Barrier(16)

    def worker(index: int) -> None:
        barrier.wait()
        for _ in range(8):
            results.append(limiters[index % 4].allow("ip"))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 128
    assert sum(results) == 25


def test_separate_processes_cannot_each_spend_the_budget(tmp: Path) -> None:
    script = (
        "import sys\n"
        "from gamas.web.limiters import SharedWindowStore\n"
        "store = SharedWindowStore(sys.argv[1], busy_timeout=30)\n"
        "sys.stdin.readline()\n"
        "print(sum(store.hit('b', 'ip', 30, 60) for _ in range(40)))\n"
    )
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(tmp / "r.db")],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(4)
    ]
    for process in processes:
        process.stdin.write("go\n")
        process.stdin.flush()
    admitted = [int(p.communicate(timeout=90)[0]) for p in processes]
    assert all(p.returncode == 0 for p in processes)
    assert sum(admitted) == 30


def test_setup_is_retried_while_another_process_holds_the_file(tmp: Path) -> None:
    """The WAL switch can fail at once when processes create the store together."""
    real_connect = sqlite3.connect
    refusals = [3]

    class Refusing(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql == "PRAGMA journal_mode=WAL" and refusals[0]:
                refusals[0] -= 1
                raise sqlite3.OperationalError("database is locked")
            return super().execute(sql, *args)

    def connect(*args, **kwargs):
        return real_connect(*args, factory=Refusing, **kwargs)

    with mock.patch("gamas.persistence.sync.sqlite3.connect", side_effect=connect):
        assert SharedWindowStore(tmp / "r.db").hit("b", "ip", 1, 60)
    assert refusals == [0]


def test_expired_rows_are_deleted_and_the_budget_returns(tmp: Path) -> None:
    clock = Clock()
    limiter = _shared(tmp / "r.db", clock=clock)
    limiter._local = SlidingWindowLimiter(3, 60, clock=clock)
    for number in range(50):
        assert limiter.allow(f"ip-{number}")
    assert _rows(tmp / "r.db") == 50
    clock.now += 60
    assert limiter.allow("ip-0")
    assert _rows(tmp / "r.db") == 1


def test_rejected_requests_add_no_rows(tmp: Path) -> None:
    store = SharedWindowStore(tmp / "r.db")
    assert [store.hit("b", "ip", 2, 60) for _ in range(20)].count(True) == 2
    assert _rows(tmp / "r.db") == 2


def test_clock_stepping_back_does_not_lock_clients_out(tmp: Path) -> None:
    clock = Clock()
    store = SharedWindowStore(tmp / "r.db", clock=clock)
    assert store.hit("b", "ip", 1, 60)
    clock.now -= 3600
    assert store.hit("b", "ip", 1, 60)
    assert not store.hit("b", "ip", 1, 60)


def test_store_file_is_size_capped_and_private(tmp: Path) -> None:
    limiter = _shared(tmp / "r.db", max_pages=8)
    with mock.patch("gamas.web.limiters.logger"):
        assert all(limiter.allow(f"{n:0>60}") for n in range(2000))
    assert (tmp / "r.db").stat().st_size <= 8 * 4096
    assert (tmp / "r.db").stat().st_mode & 0o777 == 0o600


# -- database failure --------------------------------------------------------


@pytest.mark.parametrize("content", [None, b"this is not a database" * 100])
def test_unusable_store_still_limits_per_process(tmp: Path, content) -> None:
    path = tmp / "r.db"
    if content is None:
        path.mkdir()  # cannot be opened at all
    else:
        path.write_bytes(content)
    with mock.patch("gamas.web.limiters.logger") as logger:
        limiter = _shared(path)
        assert [limiter.allow("ip") for _ in range(5)] == [True] * 3 + [False] * 2
    assert logger.warning.call_count == 1  # throttled


def test_locked_store_falls_back_keeping_earlier_hits(tmp: Path) -> None:
    limiter = _shared(tmp / "r.db", busy_timeout=0.05)
    assert limiter.allow("ip") and limiter.allow("ip")
    blocker = sqlite3.connect(tmp / "r.db", isolation_level=None)
    try:
        blocker.execute("BEGIN IMMEDIATE")
        with mock.patch("gamas.web.limiters.logger"):
            assert limiter.allow("ip")  # available during the outage
            assert not limiter.allow("ip")  # and the two earlier hits counted
        blocker.execute("ROLLBACK")
    finally:
        blocker.close()
    assert not limiter.allow("ip")


def test_deleted_store_is_recreated(tmp: Path) -> None:
    store = SharedWindowStore(tmp / "r.db")
    assert store.hit("b", "ip", 1, 60)
    for leftover in tmp.iterdir():
        leftover.unlink()
    assert store.hit("b", "ip", 1, 60)
    assert not store.hit("b", "ip", 1, 60)


# -- configuration -----------------------------------------------------------


def test_defaults_keep_the_established_limits_and_share_a_file(tmp: Path) -> None:
    limiters = build_limiters(tmp / "g.db")
    assert [item._limit for item in limiters] == [30, 20, 20]
    assert all(isinstance(item, SharedSlidingWindowLimiter) for item in limiters)
    assert limiters[0]._store.path == tmp / "g.db.ratelimit.sqlite3"


def test_configuration_overrides_and_rejects_bad_values(tmp: Path) -> None:
    os.environ.update(
        GAMAS_RATE_LIMIT_STORE="memory",
        GAMAS_RATE_LIMIT_CREDENTIAL_PER_MINUTE="100",
        GAMAS_RATE_LIMIT_OTP_PER_MINUTE="0",
        GAMAS_RATE_LIMIT_PAYMENT_PER_MINUTE="lots",
    )
    with mock.patch("gamas.web.limiters.logger"):
        limiters = build_limiters(tmp / "g.db")
    assert [item._limit for item in limiters] == [100, 20, 20]
    assert all(type(item) is SlidingWindowLimiter for item in limiters)


# -- proxy addresses ---------------------------------------------------------


def _resolve(peer: str, forwarded: str | None, trusted: str) -> str:
    environ = {"REMOTE_ADDR": peer, "HTTP_FORWARDED": "for=9.9.9.9"}
    environ["HTTP_X_REAL_IP"] = "9.9.9.9"
    if forwarded is not None:
        environ["HTTP_X_FORWARDED_FOR"] = forwarded
    return resolve_client_ip(environ, parse_trusted_proxies(trusted))


@pytest.mark.parametrize(
    ("peer", "forwarded", "trusted", "expected"),
    [
        # Nothing trusted, or the peer is not a trusted proxy: headers ignored.
        ("203.0.113.9", "1.1.1.1", "", "203.0.113.9"),
        ("203.0.113.9", "1.1.1.1", "10.0.0.0/8", "203.0.113.9"),
        # The proxy's appended entry wins over whatever the client prepended.
        ("10.0.0.1", "198.51.100.7", "10.0.0.0/8", "198.51.100.7"),
        ("10.0.0.1", "1.1.1.1, 198.51.100.7", "10.0.0.0/8", "198.51.100.7"),
        ("10.0.0.1", "1.1.1.1, 198.51.100.7, 10.0.0.2", "10.0.0.0/8", "198.51.100.7"),
        ("::ffff:10.0.0.1", "198.51.100.7", "10.0.0.1", "198.51.100.7"),
        ("fd00::1", "2001:DB8:0::5", "fd00::/8", "2001:db8::5"),
        # Missing or malformed chains share the proxy's budget.
        ("10.0.0.1", None, "10.0.0.1", "10.0.0.1"),
        ("10.0.0.1", "1.1.1.1, junk", "10.0.0.1", "10.0.0.1"),
        ("10.0.0.1", "198.51.100.7:4711", "10.0.0.1", "10.0.0.1"),
        ("10.0.0.1", "10.0.0.2", "10.0.0.0/8", "10.0.0.1"),
        ("", "1.1.1.1", "10.0.0.1", ""),
    ],
)
def test_client_address_resolution(peer, forwarded, trusted, expected) -> None:
    assert _resolve(peer, forwarded, trusted) == expected


def test_trusting_everyone_is_refused() -> None:
    with mock.patch("gamas.web.client_ip.logger"):
        assert parse_trusted_proxies("0.0.0.0/0, ::/0, nonsense, 10.0.0.1/8") == ()


# -- through the WSGI app ----------------------------------------------------


def _apps(tmp: Path, count: int = 2) -> list:
    """Apps over one database, standing in for separate WSGI processes."""
    settings = make_settings(db_path=tmp / "g.db", temp_dir=tmp / "tmp")
    (tmp / "dist").mkdir(exist_ok=True)
    (tmp / "dist" / "index.html").write_text("<html></html>", encoding="utf-8")
    return [
        make_wsgi_app(
            settings, web_dist=tmp / "dist", gateway=SandboxMockPaymentGateway()
        )
        for _ in range(count)
    ]


def _request(app, method: str, path: str, peer: str, forwarded: str = "") -> int:
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "CONTENT_LENGTH": "0",
        "wsgi.input": io.BytesIO(b""),
        "wsgi.url_scheme": "https",
        "HTTP_HOST": "testserver",
        "REMOTE_ADDR": peer,
    }
    if forwarded:
        environ["HTTP_X_FORWARDED_FOR"] = forwarded
    statuses: list[str] = []
    b"".join(app(environ, lambda status, headers, exc=None: statuses.append(status)))
    return int(statuses[0].split()[0])


def _post(app, path: str, peer: str, forwarded: str = "") -> int:
    # No CSRF pair: an admitted request answers 403, an over-budget one 429.
    return _request(app, "POST", path, peer, forwarded)


@pytest.mark.parametrize(
    ("path", "limit"),
    [
        ("/api/v1/auth/login", 30),
        ("/api/v1/auth/register", 30),
        ("/api/v1/auth/verify/email", 20),
        ("/api/v1/auth/password/recovery", 20),
        ("/api/v1/auth/password/reset", 20),
    ],
)
def test_auth_and_otp_abuse_across_two_apps(tmp: Path, path: str, limit: int) -> None:
    first, second = _apps(tmp)
    codes = [
        _post(app, path, "198.51.100.1")
        for app in [first, second] * ((limit // 2) + 3)
    ]
    assert codes[:limit] == [403] * limit
    assert set(codes[limit:]) == {429}


def test_spoofed_headers_do_not_reset_the_budget(tmp: Path) -> None:
    (app,) = _apps(tmp, 1)
    codes = [
        _post(app, "/api/v1/auth/password/recovery", "198.51.100.2", f"10.9.8.{n}")
        for n in range(25)
    ]
    assert codes.count(429) == 5


def test_trusted_proxy_gives_each_client_its_own_budget(tmp: Path) -> None:
    os.environ["GAMAS_TRUSTED_PROXIES"] = "10.0.0.1"
    (app,) = _apps(tmp, 1)
    path = "/api/v1/auth/password/recovery"
    for number in range(20):
        # A rotating forged prefix does not matter.
        assert _post(app, path, "10.0.0.1", f"1.2.3.{number}, 198.51.100.3") == 403
    assert _post(app, path, "10.0.0.1", "198.51.100.3") == 429
    assert _post(app, path, "10.0.0.1", "198.51.100.4") == 403


def test_gateway_callback_budget_is_per_address(tmp: Path) -> None:
    first, second = _apps(tmp)
    codes = [
        _request(app, "GET", "/api/v1/payments/callback", "198.51.100.5")
        for app in [first, second] * 11
    ]
    assert 429 not in codes[:20]
    assert codes[20:] == [429, 429]
