"""Offline load benchmark for the web API's database path (AUD-009).

Drives the real WSGI app in-process from ``N`` threads (what one threaded WSGI
process does, minus HTTP parsing) against a seeded throwaway SQLite database.
No network and no provider keys. Instrumentation wraps the broker from here;
production code is not changed.

    python -m scripts.web_db_bench run                     # full matrix
    python -m scripts.web_db_bench run --scenarios login --concurrency 8
    python -m scripts.web_db_bench micro                   # primitive costs
    python -m scripts.web_db_bench endpoints               # per-route profile

``queue`` is submit-to-callback-start (includes the cross-thread hop), ``hold``
is time inside the callback (the broker lock is held), ``busy`` is the share of
wall time the lock was held, ``lag`` is how late a 2 ms timer fired on the
broker's loop (something was blocking it). Load threads share the GIL with the
app, so compare runs on the same machine rather than reading absolute numbers.
Closed-loop clients send faster when the app is faster; to compare latency at
equal load use ``--rate``.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import io
import json
import logging
import os
import random
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "bench-password-123"
USERS = 200
LOGIN_USERS = 40
SCENARIOS = ("reads", "mixed", "login")


def _settings(db_path: Path) -> Any:
    from tests.support import make_settings

    return make_settings(
        db_path=db_path,
        temp_dir=db_path.parent / "tmp",
        max_queued_jobs=1_000_000,
    )


# -- seeding ------------------------------------------------------------------


async def _seed(db_path: Path) -> dict[str, Any]:
    from gamas import web_auth
    from gamas.db import Database

    db = Database(db_path)
    await db.connect()
    users: list[dict[str, Any]] = []
    try:
        for number in range(USERS):
            email = f"user{number}@bench.example"
            if number < LOGIN_USERS:
                account = await web_auth.create_web_account(
                    db, email=email, password=PASSWORD
                )
                user_id = int(account["user_id"])
            else:
                user_id = 10_000 + number
                await db.ensure_user(user_id)
            await db.add_credit(user_id, 10_000_000, note="bench")
            token, csrf, _ = await web_auth.create_session(db, user_id)
            packs = [
                await db.study_packs.study_pack_create(user_id, f"pack {i}")
                for i in range(12)
            ]
            for pack in packs[:3]:
                for i in range(4):
                    await db.study_packs.study_asset_add(
                        pack, user_id, kind=f"k{i}", title="asset",
                        storage_path="", source_kind="document_text",
                        source_ref=str(i + 1),
                    )
            users.append(
                {"id": user_id, "email": email, "token": token, "csrf": csrf,
                 "packs": packs, "jobs": []}
            )
        # Job history, inserted directly: 30 finished jobs per user.
        async with db._transaction():
            for user in users:
                for i in range(30):
                    job_id = f"job-{user['id']}-{i}"
                    stamp = f"2026-01-01T00:00:{i:02d}+00:00"
                    await db.db.execute(
                        "INSERT INTO jobs(job_id, job_type, user_id,"
                        " created_at, updated_at, available_at)"
                        " VALUES (?, 'text_booklet', ?, ?, ?, ?)",
                        (job_id, user["id"], stamp, stamp, stamp),
                    )
                    # New jobs must start queued (schema trigger).
                    await db.db.execute(
                        "UPDATE jobs SET status = 'cancelled', finished_at = ?"
                        " WHERE job_id = ?",
                        (stamp, job_id),
                    )
                    user["jobs"].append(job_id)
        await db.db.execute("ANALYZE")
        await db.db.commit()
    finally:
        await db.close()
    return {"users": users}


# -- requests -----------------------------------------------------------------


def _request(
    app: Any,
    method: str,
    path: str,
    user: dict[str, Any] | None,
    body: dict[str, Any] | None = None,
    peer: str = "127.0.0.1",
) -> int:
    from gamas import web_auth

    raw = b"" if body is None else json.dumps(body).encode()
    path, _, query = path.partition("?")
    environ: dict[str, Any] = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": str(len(raw)),
        "CONTENT_TYPE": "application/json",
        "wsgi.input": io.BytesIO(raw),
        "wsgi.url_scheme": "https",
        "HTTP_HOST": "bench",
        "REMOTE_ADDR": peer,
    }
    if user is not None:
        environ["HTTP_COOKIE"] = (
            f"{web_auth.SESSION_COOKIE}={user['token']}; "
            f"{web_auth.CSRF_COOKIE}={user['csrf']}"
        )
        key = "HTTP_" + web_auth.CSRF_HEADER.upper().replace("-", "_")
        environ[key] = user["csrf"]
    status: list[str] = []
    result = app(environ, lambda s, h, e=None: status.append(s))
    b"".join(result)
    return int(status[0].split()[0])


READS = (
    "/api/v1/auth/session", "/api/v1/me", "/api/v1/me/credits", "/api/v1/library",
    "/api/v1/library/{pack}", "/api/v1/jobs", "/api/v1/jobs/{job}",
    "/api/v1/review/questions", "/api/v1/explore/feed", "/api/v1/me/payments",
    "/api/v1/plans", "/api/v1/blog",
)


def _operation(rng: random.Random, number: int, scenario: str, users: list) -> tuple:
    """One request as ``(method, path, user, body, peer)``."""
    peer = f"10.{(number >> 16) & 255}.{(number >> 8) & 255}.{number & 255}"
    roll = rng.random()
    if scenario == "login" and roll < 0.05:
        user = users[rng.randrange(LOGIN_USERS)]
        token = "bench-anonymous-csrf-token-0123456789"
        anon = {"token": "", "csrf": token}
        return ("POST", "/api/v1/auth/login", anon,
                {"email": user["email"], "password": PASSWORD}, peer)
    user = users[rng.randrange(len(users))]
    if scenario == "mixed" and roll < 0.10:
        if roll < 0.05:
            return ("POST", "/api/v1/library", user, {"title": f"new {number}"}, peer)
        return ("POST", "/api/v1/jobs", user,
                {"raw_text": f"benchmark text {number} " * 50,
                 "idempotency_key": f"bench-{number}"}, peer)
    path = READS[rng.randrange(len(READS))]
    path = path.replace("{pack}", str(user["packs"][rng.randrange(3)]))
    path = path.replace("{job}", user["jobs"][rng.randrange(30)])
    return ("GET", path, user, None, peer)


# -- instrumentation ----------------------------------------------------------


class Probe:
    def __init__(self) -> None:
        self.queue: list[float] = []
        self.hold: list[float] = []
        self.begin_wait: list[float] = []
        self.lag: list[float] = []
        self.statements = 0
        self.local = threading.local()
        self.stop = False

    def install(self) -> None:
        import aiosqlite

        from gamas.db import Database
        from gamas.db_broker import DatabaseBroker

        probe = self
        run = DatabaseBroker.run
        transaction = Database._transaction
        execute = aiosqlite.Connection._execute

        def instrumented(fn: Any) -> Any:
            probe.local.trips = getattr(probe.local, "trips", 0) + 1
            submitted = time.perf_counter()

            async def timed(db: Any) -> Any:
                started = time.perf_counter()
                probe.queue.append(started - submitted)
                try:
                    return await fn(db)
                finally:
                    probe.hold.append(time.perf_counter() - started)

            return timed

        async def timed_run(broker: Any, path: Path, fn: Any) -> Any:
            return await run(broker, path, instrumented(fn))

        @contextlib.asynccontextmanager
        async def timed_transaction(db: Any) -> Any:
            started = time.perf_counter()
            async with transaction(db):
                probe.begin_wait.append(time.perf_counter() - started)
                yield

        async def counted_execute(conn: Any, fn: Any, *args: Any, **kwargs: Any) -> Any:
            probe.statements += 1  # one hop to the aiosqlite thread
            return await execute(conn, fn, *args, **kwargs)

        run_sync = getattr(DatabaseBroker, "run_sync", None)

        def timed_run_sync(broker: Any, path: Path, fn: Any) -> Any:
            return run_sync(broker, path, instrumented(fn))

        DatabaseBroker.run = timed_run  # type: ignore[method-assign]
        if run_sync is not None:  # absent before AUD-009
            DatabaseBroker.run_sync = timed_run_sync  # type: ignore[method-assign]
        Database._transaction = timed_transaction  # type: ignore[method-assign]
        aiosqlite.Connection._execute = counted_execute  # type: ignore[method-assign]

    def watch_loop(self) -> None:
        from gamas.db_broker import get_broker

        async def sample() -> None:
            while not self.stop:
                before = time.perf_counter()
                await asyncio.sleep(0.002)
                self.lag.append(time.perf_counter() - before - 0.002)

        asyncio.run_coroutine_threadsafe(sample(), get_broker()._ensure_loop())


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))] * 1000


# -- one measured case (runs in its own process) ------------------------------


def _case(args: argparse.Namespace) -> None:
    logging.disable(logging.CRITICAL)
    from gamas.metrics import METRICS
    from gamas.webapp_api import make_wsgi_app

    users = json.loads(Path(args.meta).read_text())["users"]
    probe = Probe()
    probe.install()
    app = make_wsgi_app(_settings(Path(args.db)), web_dist=Path(args.db).parent)
    for path in READS:  # warm up: open the database, fill caches
        _request(app, "GET", path.replace("{pack}", str(users[0]["packs"][0]))
                 .replace("{job}", users[0]["jobs"][0]), users[0])
    for values in (probe.queue, probe.hold, probe.begin_wait):
        values.clear()
    probe.statements = 0
    probe.watch_loop()
    errors_before = METRICS.snapshot().get("db_errors", 0)

    rng = random.Random(1000 + args.worker)
    offset = args.worker * 1_000_000
    operations = [
        _operation(rng, offset + n, args.scenario, users) for n in range(args.requests)
    ]
    latencies: list[float] = []
    others: list[float] = []  # everything except logins
    logins: list[float] = []
    trips: list[int] = []
    statuses: dict[int, int] = {}
    # Seeded Poisson arrivals, different in every process.
    arrivals: list[float] = []
    if args.rate:
        moment = 0.0
        for _ in operations:
            moment += rng.expovariate(args.rate)
            arrivals.append(moment)
    cursor = enumerate(operations)
    lock = threading.Lock()

    def client() -> None:
        while True:
            with lock:
                item = next(cursor, None)
            if item is None:
                return
            index, (method, path, user, body, peer) = item
            probe.local.trips = 0
            if args.rate:
                # Open loop: latency is counted from the scheduled arrival.
                started = wall + arrivals[index]
                time.sleep(max(0.0, started - time.perf_counter()))
            else:
                started = time.perf_counter()
            status = _request(app, method, path, user, body, peer)
            elapsed = time.perf_counter() - started
            with lock:
                latencies.append(elapsed)
                (logins if path.endswith("/login") else others).append(elapsed)
                trips.append(probe.local.trips)
                statuses[status] = statuses.get(status, 0) + 1

    threads = [threading.Thread(target=client) for _ in range(args.concurrency)]
    if args.start_at:
        time.sleep(max(0.0, args.start_at - time.time()))
    cpu = time.process_time()
    wall = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    wall = time.perf_counter() - wall
    cpu = time.process_time() - cpu
    probe.stop = True
    print(json.dumps({
        "rps": len(latencies) / wall,
        "p50": _pct(latencies, 0.50), "p95": _pct(latencies, 0.95),
        "p99": _pct(latencies, 0.99),
        "other_p95": _pct(others, 0.95), "other_p99": _pct(others, 0.99),
        "login_p50": _pct(logins, 0.50), "login_p99": _pct(logins, 0.99),
        "login_rps": len(logins) / wall,
        "queue_p50": _pct(probe.queue, 0.50), "queue_p95": _pct(probe.queue, 0.95),
        "hold_p50": _pct(probe.hold, 0.50), "hold_p99": _pct(probe.hold, 0.99),
        "busy": sum(probe.hold) / wall,
        "lag_p99": _pct(probe.lag, 0.99), "lag_max": _pct(probe.lag, 1.0),
        "begin_p99": _pct(probe.begin_wait, 0.99),
        "trips": statistics.fmean(trips),
        "statements": probe.statements / len(latencies),
        "cpu_ms": cpu / len(latencies) * 1000,
        "rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
        "db_errors": METRICS.snapshot().get("db_errors", 0) - errors_before,
        "statuses": statuses,
    }))


def _spawn(template: Path, meta: Path, scenario: str, concurrency: int,
           requests: int, processes: int, rate: float = 0) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "bench.sqlite3"
        shutil.copy(template, db)
        start_at = time.time() + 2.5 if processes > 1 else 0
        children = [
            subprocess.Popen(
                [sys.executable, "-m", "scripts.web_db_bench", "case",
                 "--db", str(db), "--meta", str(meta), "--scenario", scenario,
                 "--concurrency", str(concurrency), "--worker", str(worker),
                 "--requests", str(requests // processes),
                 "--start-at", str(start_at), "--rate", str(rate / processes)],
                cwd=ROOT, stdout=subprocess.PIPE, text=True,
                env={**os.environ, "PYTHONPATH": str(ROOT)},
            )
            for worker in range(processes)
        ]
        results = [json.loads(c.communicate()[0].splitlines()[-1]) for c in children]
    merged = {k: statistics.fmean(r[k] for r in results)
              for k in results[0] if k != "statuses"}
    merged["rps"] = sum(r["rps"] for r in results)
    merged["db_errors"] = sum(r["db_errors"] for r in results)
    merged["errors"] = sum(
        count for r in results for code, count in r["statuses"].items()
        if int(code) >= 400
    )
    return merged


COLUMNS = ("rps", "p50", "p95", "p99", "other_p95", "other_p99",
           "login_p50", "login_p99", "login_rps", "queue_p50", "queue_p95", "hold_p99",
           "busy", "lag_p99", "lag_max", "begin_p99", "trips", "statements",
           "cpu_ms", "rss_mb", "db_errors", "errors")


@contextlib.contextmanager
def _seeded() -> Any:
    with tempfile.TemporaryDirectory() as tmp:
        template = Path(tmp) / "template.sqlite3"
        meta = Path(tmp) / "meta.json"
        meta.write_text(json.dumps(asyncio.run(_seed(template))))
        yield template, meta


def _run(args: argparse.Namespace) -> None:
    logging.disable(logging.CRITICAL)
    records = []
    with _seeded() as (template, meta):
        print(f"{'scenario':8s}{'proc':>5s}{'conc':>5s}" +
              "".join(f"{c:>11s}" for c in COLUMNS))
        for scenario in args.scenarios.split(","):
            for processes in map(int, args.processes.split(",")):
                for concurrency in map(int, args.concurrency.split(",")):
                    runs = [
                        _spawn(template, meta, scenario, concurrency,
                               args.requests, processes, args.rate)
                        for _ in range(args.repeat)
                    ]
                    # Median of the repeats, metric by metric.
                    row = {k: statistics.median(r[k] for r in runs) for k in runs[0]}
                    row["rps_min"] = min(r["rps"] for r in runs)
                    row["rps_max"] = max(r["rps"] for r in runs)
                    records.append({"scenario": scenario, "processes": processes,
                                    "concurrency": concurrency, **row})
                    print(f"{scenario:8s}{processes:5d}{concurrency:5d}" +
                          "".join(f"{row[c]:11.2f}" for c in COLUMNS), flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps(records, indent=1))


def _endpoints(args: argparse.Namespace) -> None:
    logging.disable(logging.CRITICAL)
    from gamas.webapp_api import make_wsgi_app

    with _seeded() as (template, meta):
        users = json.loads(meta.read_text())["users"]
        probe = Probe()
        probe.install()
        app = make_wsgi_app(_settings(template), web_dist=template.parent)
        user = users[0]
        anon = {"token": "", "csrf": "bench-anonymous-csrf-token-0123456789"}
        cases = [("GET", p.replace("{pack}", str(user["packs"][0]))
                  .replace("{job}", user["jobs"][0]), user, None) for p in READS]
        cases += [
            ("POST", "/api/v1/library", user, {"title": "x"}),
            ("POST", "/api/v1/jobs", user, {"raw_text": "benchmark text " * 50}),
            ("POST", "/api/v1/auth/login", anon,
             {"email": user["email"], "password": PASSWORD}),
        ]
        print(f"{'request':42s}{'status':>7s}{'p50 ms':>9s}{'hold ms':>9s}"
              f"{'trips':>7s}{'stmts':>7s}")
        for index, (method, path, who, body) in enumerate(cases):
            _request(app, method, path, who, body, f"10.0.{index}.0")
            latencies = []
            probe.hold.clear()
            probe.statements = 0
            probe.local.trips = 0
            status = 0
            for n in range(1, 31):
                started = time.perf_counter()
                status = _request(app, method, path, who, body, f"10.0.{index}.{n}")
                latencies.append(time.perf_counter() - started)
            name = f"{method} {path.replace(user['jobs'][0], '{job}')}"
            print(f"{name:42s}{status:7d}{_pct(latencies, 0.5):9.2f}"
                  f"{sum(probe.hold) / 30 * 1000:9.2f}"
                  f"{probe.local.trips / 30:7.1f}{probe.statements / 30:7.1f}")


def _micro(_args: argparse.Namespace) -> None:
    from gamas import web_auth
    from gamas.db_broker import get_broker

    def measure(label: str, action: Any, count: int = 500) -> None:
        samples = []
        for _ in range(count):
            started = time.perf_counter()
            action()
            samples.append(time.perf_counter() - started)
        print(f"{label:52s}{_pct(samples, 0.5):9.3f} ms")

    async def nothing(_db: Any = None) -> None:
        return None

    async def select(db: Any) -> None:
        await db.db.execute_fetchall("SELECT 1")

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "m.sqlite3"
        broker = get_broker()
        measure("asyncio.run(noop)", lambda: asyncio.run(nothing()))
        measure("asyncio.run + broker hop + lock (noop)",
                lambda: asyncio.run(broker.run(path, nothing)))
        measure("the same with one SELECT 1",
                lambda: asyncio.run(broker.run(path, select)))
    measure("scrypt password hash", lambda: web_auth.hash_password(PASSWORD), 40)
    measure("sha256 (session token digest)",
            lambda: hashlib.sha256(b"x" * 43).hexdigest())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--scenarios", default=",".join(SCENARIOS))
    run.add_argument("--concurrency", default="1,4,8,16,32")
    run.add_argument("--processes", default="1")
    run.add_argument("--requests", type=int, default=2000)
    run.add_argument("--repeat", type=int, default=3)
    run.add_argument("--json", default="")
    run.add_argument("--rate", type=float, default=0,
                     help="Poisson arrivals per second (0: closed loop)")
    case = commands.add_parser("case")
    for name in ("--db", "--meta", "--scenario"):
        case.add_argument(name, required=True)
    for name in ("--concurrency", "--requests", "--worker"):
        case.add_argument(name, type=int, required=True)
    case.add_argument("--start-at", type=float, default=0)
    case.add_argument("--rate", type=float, default=0)
    commands.add_parser("endpoints")
    commands.add_parser("micro")
    args = parser.parse_args(argv)
    {"run": _run, "case": _case, "endpoints": _endpoints, "micro": _micro}[
        args.command
    ](args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
