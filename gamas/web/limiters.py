"""Sliding-window request budgets for the web surface.

The budget is shared by every WSGI process on the host through a small SQLite
file next to the main database (``<DB_PATH>.ratelimit.sqlite3``). It is kept
separate from the main database so that a flood of unauthenticated requests
never competes for the write lock that payments and credits need.

Each process also keeps an in-memory window of the hits it accepted itself. If
the shared file cannot be used (locked, full, unwritable, corrupt) that window
decides, so requests keep flowing and are never unlimited; the budget is then
per process until the file works again. Durable per-account protections in
:mod:`gamas.web_auth` do not depend on either.
"""

from __future__ import annotations

import logging
import math
import os
import random
import threading
import time
from collections import deque
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from ..persistence.errors import DatabaseError, OperationalError
from ..persistence.sync import SyncConnection, open_sync_connection, write_transaction

logger = logging.getLogger(__name__)

AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE = 30
AUTH_OTP_POSTS_PER_IP_PER_MINUTE = 20
PAYMENT_POSTS_PER_IP_PER_MINUTE = 20

WINDOW_SECONDS = 60
MAX_CONFIGURED_LIMIT = 1000

#: Hard bound on the keys one process tracks in memory.
MAX_LOCAL_KEYS = 50_000
#: Hard bound on the shared file (4 KiB pages: 16 MiB, far above normal use).
MAX_STORE_PAGES = 4096
#: How long a request may wait for another process before falling back.
STORE_BUSY_TIMEOUT_SECONDS = 0.5

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS hits ("
    "bucket TEXT NOT NULL, key TEXT NOT NULL, expires_at REAL NOT NULL)",
    "CREATE INDEX IF NOT EXISTS hits_by_key ON hits(bucket, key, expires_at)",
    "CREATE INDEX IF NOT EXISTS hits_by_expiry ON hits(expires_at)",
)


class SlidingWindowLimiter:
    """In-memory limiter for one process. Rejected hits are not recorded."""

    def __init__(
        self,
        limit: int,
        window_seconds: float,
        *,
        max_keys: int = MAX_LOCAL_KEYS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = int(limit)
        self._window = float(window_seconds)
        self._max_keys = max(1, int(max_keys))
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._next_sweep = 0.0
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        with self._lock:
            now = self._clock()
            hits = self._live_hits(key, now)
            if len(hits) >= self._limit:
                return False
            self._append(key, hits, now)
            return True

    def has_room(self, key: str) -> bool:
        with self._lock:
            return len(self._live_hits(key, self._clock())) < self._limit

    def retry_after(self, key: str) -> int:
        """Whole seconds until ``key`` has room again (at least 1)."""
        with self._lock:
            now = self._clock()
            hits = self._live_hits(key, now)
            if len(hits) < self._limit:
                return 1
            return _whole_seconds(self._window - (now - hits[0]))

    def record(self, key: str) -> None:
        with self._lock:
            now = self._clock()
            hits = self._live_hits(key, now)
            if len(hits) < self._limit:
                self._append(key, hits, now)

    def _live_hits(self, key: str, now: float) -> deque[float]:
        hits = self._hits.get(key)
        if hits is None:
            return deque()
        while hits and now - hits[0] >= self._window:
            hits.popleft()
        return hits

    def _append(self, key: str, hits: deque[float], now: float) -> None:
        if key not in self._hits:
            self._make_room(now)
            self._hits[key] = hits
        hits.append(now)

    def _make_room(self, now: float) -> None:
        if len(self._hits) >= 1024 and now >= self._next_sweep:
            # At most one full scan per second, however fast new keys arrive.
            self._next_sweep = now + 1.0
            for stale in [
                k
                for k, v in self._hits.items()
                if not v or now - v[-1] >= self._window
            ]:
                del self._hits[stale]
        while len(self._hits) >= self._max_keys:
            del self._hits[next(iter(self._hits))]


class SharedWindowStore:
    """Accepted hits of every process, one row each, in a private SQLite file.

    A row lives for one window; every accepted hit first deletes all expired
    rows. A key never holds more than its limit, and ``max_pages`` caps the
    file whatever the number of keys.
    """

    def __init__(
        self,
        path: Path,
        *,
        clock: Callable[[], float] = time.time,
        busy_timeout: float = STORE_BUSY_TIMEOUT_SECONDS,
        max_pages: int = MAX_STORE_PAGES,
    ) -> None:
        self.path = Path(path)
        self._clock = clock
        self._busy_timeout = busy_timeout
        self._max_pages = int(max_pages)
        self._ready = False
        self._init_lock = threading.Lock()

    def _connect(self) -> SyncConnection:
        # A connection per call: nothing to share across threads or forks, and
        # a deleted or repaired file is picked up without a restart.
        if not self.path.exists():
            self._ready = False
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # SQLite gives its -wal/-shm files the same mode as the database.
            os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))
        conn = open_sync_connection(self.path, timeout=self._busy_timeout)
        try:
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute(f"PRAGMA max_page_count={self._max_pages}")
            if not self._ready:
                with self._init_lock:
                    if not self._ready:
                        self._initialise(conn)
        except BaseException:
            conn.close()
            raise
        return conn

    def _initialise(self, conn: SyncConnection) -> None:
        # SQLite can refuse the switch to WAL at once, without consulting the
        # busy timeout, when several processes create the file together.
        deadline = time.monotonic() + self._busy_timeout
        while True:
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                for statement in _SCHEMA:
                    conn.execute(statement)
            except OperationalError as exc:
                if "locked" not in str(exc) or time.monotonic() >= deadline:
                    raise
                time.sleep(random.uniform(0.002, 0.01))
            else:
                self._ready = True
                return

    def oldest_expiry(self, bucket: str, key: str) -> float | None:
        """Seconds until the oldest live hit of ``key`` expires, if any."""
        with closing(self._connect()) as conn:
            now = self._clock()
            row = conn.execute(
                "SELECT MIN(expires_at) FROM hits WHERE bucket = ? AND key = ? AND expires_at > ?",
                (bucket, key, now),
            ).fetchone()
        return None if row is None or row[0] is None else float(row[0]) - now

    def hit(self, bucket: str, key: str, limit: int, window: float) -> bool:
        """Atomically count and record one hit; ``False`` when over budget.

        Raises ``DatabaseError`` (``sqlite3.Error``) or ``OSError`` when the store is unusable.
        """
        count = (
            "SELECT COUNT(*) FROM hits WHERE bucket = ? AND key = ?"
            " AND expires_at > ? AND expires_at <= ?"
        )
        with closing(self._connect()) as conn:
            # Read-only rejection first, so a blocked client costs no write lock.
            now = self._clock()
            if conn.execute(count, (bucket, key, now, now + window)).fetchone()[0] >= limit:
                return False
            with write_transaction(conn):
                # Read the clock only once the lock is held: a waiter's older
                # time would make newer rows look like they came from the future.
                now = self._clock()
                conn.execute("DELETE FROM hits WHERE expires_at <= ?", (now,))
                # The wall clock stepped backwards: do not lock clients out.
                conn.execute(
                    "DELETE FROM hits WHERE expires_at > ? AND bucket = ?",
                    (now + window, bucket),
                )
                used = conn.execute(count, (bucket, key, now, now + window)).fetchone()[0]
                allowed = bool(used < limit)
                if allowed:
                    conn.execute(
                        "INSERT INTO hits(bucket, key, expires_at) VALUES (?, ?, ?)",
                        (bucket, key, now + window),
                    )
            return allowed


class SharedSlidingWindowLimiter:
    """One named budget in a :class:`SharedWindowStore`, with local fallback."""

    def __init__(
        self,
        store: SharedWindowStore,
        bucket: str,
        limit: int,
        window_seconds: float,
    ) -> None:
        self._store = store
        self._bucket = bucket
        self._limit = int(limit)
        self._window = float(window_seconds)
        self._local = SlidingWindowLimiter(limit, window_seconds)
        self._next_warning = 0.0

    def allow(self, key: str) -> bool:
        # This process's own hits are a subset of the shared ones, so a full
        # local window is already a definite "no".
        if not self._local.has_room(key):
            return False
        try:
            allowed = self._store.hit(self._bucket, key, self._limit, self._window)
        except (DatabaseError, OSError) as exc:
            self._warn(exc)
            return self._local.allow(key)
        if allowed:
            self._local.record(key)
        return allowed

    def retry_after(self, key: str) -> int:
        """Whole seconds until ``key`` has room again (at least 1)."""
        try:
            remaining = self._store.oldest_expiry(self._bucket, key)
        except (DatabaseError, OSError):
            return self._local.retry_after(key)
        return _whole_seconds(self._window if remaining is None else remaining)

    def _warn(self, exc: Exception) -> None:
        now = time.monotonic()
        if now >= self._next_warning:
            self._next_warning = now + 60
            logger.warning(
                "shared rate-limit store %s unavailable (%s); limiting per process",
                self._store.path,
                exc,
            )


Limiter = SlidingWindowLimiter | SharedSlidingWindowLimiter


def _whole_seconds(value: float) -> int:
    return max(1, min(int(WINDOW_SECONDS), math.ceil(value)))


def build_editor_limiter(db_path: Path | str, limit: int) -> Limiter:
    """Per-user budget of booklet editor writes (``EDITOR_WRITES_PER_MINUTE``)."""
    limit = max(1, min(MAX_CONFIGURED_LIMIT, int(limit)))
    mode = os.environ.get("GAMAS_RATE_LIMIT_STORE", "").strip().lower() or "shared"
    if mode == "memory" or str(db_path) in {"", ":memory:"}:
        return SlidingWindowLimiter(limit, WINDOW_SECONDS)
    path = Path(db_path)
    store = SharedWindowStore(path.with_name(f"{path.name}.ratelimit.sqlite3"))
    return SharedSlidingWindowLimiter(store, "editor", limit, WINDOW_SECONDS)


def _configured_limit(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if not 1 <= value <= MAX_CONFIGURED_LIMIT:
        logger.warning(
            "ignoring %s: expected 1-%d, using %d", name, MAX_CONFIGURED_LIMIT, default
        )
        return default
    return value


def build_limiters(db_path: Path | str) -> tuple[Limiter, Limiter, Limiter]:
    """The ``(credential, otp, payment)`` limiters for one app, from the env."""
    budgets = (
        ("credential", _configured_limit(
            "GAMAS_RATE_LIMIT_CREDENTIAL_PER_MINUTE",
            AUTH_CREDENTIAL_POSTS_PER_IP_PER_MINUTE,
        )),
        ("otp", _configured_limit(
            "GAMAS_RATE_LIMIT_OTP_PER_MINUTE", AUTH_OTP_POSTS_PER_IP_PER_MINUTE
        )),
        ("payment", _configured_limit(
            "GAMAS_RATE_LIMIT_PAYMENT_PER_MINUTE", PAYMENT_POSTS_PER_IP_PER_MINUTE
        )),
    )
    credential, otp, payment = (limit for _, limit in budgets)
    mode = os.environ.get("GAMAS_RATE_LIMIT_STORE", "").strip().lower() or "shared"
    if mode not in {"shared", "memory"}:
        logger.warning("unknown GAMAS_RATE_LIMIT_STORE %r; using shared", mode)
        mode = "shared"
    if mode == "memory" or str(db_path) in {"", ":memory:"}:
        return (
            SlidingWindowLimiter(credential, WINDOW_SECONDS),
            SlidingWindowLimiter(otp, WINDOW_SECONDS),
            SlidingWindowLimiter(payment, WINDOW_SECONDS),
        )
    path = Path(db_path)
    store = SharedWindowStore(path.with_name(f"{path.name}.ratelimit.sqlite3"))
    return (
        SharedSlidingWindowLimiter(store, "credential", credential, WINDOW_SECONDS),
        SharedSlidingWindowLimiter(store, "otp", otp, WINDOW_SECONDS),
        SharedSlidingWindowLimiter(store, "payment", payment, WINDOW_SECONDS),
    )
