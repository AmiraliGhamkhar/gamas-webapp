"""AUD-009: the synchronous broker entry point and off-lock password hashing."""

from __future__ import annotations

import asyncio
import tempfile
import threading
from pathlib import Path
from unittest import mock

import pytest

from gamas import web_auth
from gamas.db_broker import get_broker, reset_broker
from tests._route_contract_harness import ContractApp

PASSWORD = "correct-horse-battery"


@pytest.fixture
def path():
    with tempfile.TemporaryDirectory() as directory:
        yield Path(directory) / "g.db"
        reset_broker()


def _run(path: Path, fn):
    return get_broker().run_sync(path, fn)


def _account(path: Path, email: str = "a@example.com") -> None:
    _run(path, lambda db: web_auth.create_web_account(db, email=email, password=PASSWORD))


def _login(path: Path, password: str, email: str = "a@example.com", between=None) -> str:
    """The route's three steps; returns ``ok`` or the error code."""
    stored = _run(path, lambda db: web_auth.password_hash_to_check(db, email))
    check = web_auth.precheck_password(password, stored) if stored else None
    if between:
        between()
    try:
        _run(path, lambda db: web_auth.authenticate_password(
            db, email=email, password=password, precheck=check))
    except web_auth.AuthError as exc:
        return exc.code
    return "ok"


# -- run_sync ----------------------------------------------------------------


def test_run_sync_returns_values_and_raises_errors(path: Path) -> None:
    async def value(db):
        return 41 + 1

    async def boom(db):
        raise KeyError("boom")

    assert _run(path, value) == 42
    with pytest.raises(KeyError):
        _run(path, boom)
    assert _run(path, value) == 42  # the lock was released


def test_run_sync_refuses_to_block_an_event_loop(path: Path) -> None:
    async def value(db):
        return 1

    async def nested():
        get_broker().run_sync(path, value)

    with pytest.raises(RuntimeError, match="running event loop"):
        asyncio.run(nested())
    with pytest.raises(RuntimeError, match="running event loop"):
        _run(path, lambda db: nested())  # would deadlock the owner loop


def test_callbacks_stay_serialized_across_threads(path: Path) -> None:
    active, peak = 0, 0

    async def overlap(db):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.002)
        active -= 1

    threads = [threading.Thread(target=_run, args=(path, overlap)) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak == 1


# -- login -------------------------------------------------------------------


def test_concurrent_logins_hash_on_a_bounded_pool() -> None:
    seen: set[str] = set()

    def record(password, stored):
        seen.add(threading.current_thread().name)
        return False

    with mock.patch.object(web_auth, "verify_password", side_effect=record):
        threads = [
            threading.Thread(target=web_auth.precheck_password, args=("pw", "x"))
            for _ in range(12)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    # Hashing stays on the dedicated scrypt pool, never on request threads,
    # and never uses more threads than GAMAS_SCRYPT_THREADS allows.
    assert seen
    assert all(name.startswith("gamas-scrypt") for name in seen)
    assert len(seen) <= web_auth._scrypt_workers()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, 2), ("1", 1), ("3", 3), ("4", 4), ("9", 4), ("0", 1), ("-2", 1), ("abc", 2)],
)
def test_scrypt_workers_are_bounded(monkeypatch, raw, expected) -> None:
    if raw is None:
        monkeypatch.delenv("GAMAS_SCRYPT_THREADS", raising=False)
    else:
        monkeypatch.setenv("GAMAS_SCRYPT_THREADS", raw)
    assert web_auth._scrypt_workers() == expected


def test_database_stays_usable_while_a_login_is_hashing(path: Path) -> None:
    _account(path)

    async def probe(db):
        await db.ping()

    def between_other_request() -> None:
        _run(path, probe)

    original = web_auth.verify_password

    def slow_verify(password, stored):
        # Another request needs the database while scrypt is running.
        other = threading.Thread(target=between_other_request)
        other.start()
        other.join(timeout=10)
        assert not other.is_alive(), "hashing held the database lock"
        return original(password, stored)

    with mock.patch.object(web_auth, "verify_password", side_effect=slow_verify):
        assert _login(path, PASSWORD) == "ok"


def test_hash_is_computed_once_per_login(path: Path) -> None:
    _account(path)
    web_auth._dummy_code_hash()  # cached on first use
    for email, password, expected in (
        ("a@example.com", PASSWORD, "ok"),
        ("a@example.com", "wrong-password", "invalid_credentials"),
        ("nobody@example.com", "wrong-password", "invalid_credentials"),
        ("not-an-email", "", "invalid_credentials"),
    ):
        with mock.patch.object(
            web_auth, "verify_password", wraps=web_auth.verify_password
        ) as verify:
            assert _login(path, password, email) == expected
        assert verify.call_count == 1


def test_concurrent_guesses_cannot_pass_the_lockout(path: Path) -> None:
    """Everyone hashes before anyone records: the decision is still serial."""
    _account(path)
    guesses = ["wrong-password"] * web_auth.MAX_FAILED_LOGINS + [PASSWORD] * 3
    barrier = threading.Barrier(len(guesses))
    outcomes: list[str] = []
    turns = [threading.Event() for _ in guesses]

    def attempt(index: int, password: str) -> None:
        def wait_for_turn() -> None:
            barrier.wait(timeout=60)  # all hashes are done, none recorded
            assert turns[index].wait(timeout=60)

        outcomes.append(_login(path, password, between=wait_for_turn))
        if index + 1 < len(turns):
            turns[index + 1].set()

    threads = [
        threading.Thread(target=attempt, args=(i, p)) for i, p in enumerate(guesses)
    ]
    turns[0].set()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # The correct passwords arrive after the fifth failure and are refused.
    assert outcomes == ["invalid_credentials"] * 5 + ["locked"] * 3


def test_locked_account_is_not_hashed(path: Path) -> None:
    _account(path)
    for _ in range(web_auth.MAX_FAILED_LOGINS):
        assert _login(path, "wrong-password") == "invalid_credentials"
    with mock.patch.object(web_auth, "verify_password") as verify:
        assert _login(path, PASSWORD) == "locked"
    verify.assert_not_called()


@pytest.mark.parametrize(
    ("old_guess", "expected"),
    [(PASSWORD, "invalid_credentials"), ("brand-new-password", "ok")],
)
def test_password_changed_while_hashing_is_honoured(path, old_guess, expected) -> None:
    _account(path)

    def change() -> None:
        _run(path, lambda db: db._write(
            "UPDATE web_accounts SET password_hash = ?",
            (web_auth.hash_password("brand-new-password"),)))

    assert _login(path, old_guess, between=change) == expected


def test_login_route_hashes_on_the_single_hashing_thread() -> None:
    app = ContractApp()
    try:
        credentials = {"email": "route@example.com", "password": PASSWORD}
        assert app.call("POST", "/api/v1/auth/register",
                        headers=app.anon_csrf, body=credentials)[0] < 300
        threads: list[str] = []
        original = web_auth.verify_password

        def record(password, stored):
            threads.append(threading.current_thread().name)
            return original(password, stored)

        with mock.patch.object(web_auth, "verify_password", side_effect=record):
            status, _, _ = app.call("POST", "/api/v1/auth/login",
                                    headers=app.anon_csrf, body=credentials)
        assert status == 200
        assert len(threads) == 1 and threads[0].startswith("gamas-scrypt")
    finally:
        app.close()
        reset_broker()
