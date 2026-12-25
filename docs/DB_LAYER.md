# Database access layer

Goal: every database access goes through one thin, well-defined layer, so the
application no longer scatters raw driver calls and a future backend (for
example PostgreSQL) means replacing that layer and the repository SQL — not
editing callers. Behaviour today is unchanged: SQLite WAL, one serialized
`BEGIN IMMEDIATE` writer, a query-only reporting connection.

## The layer

| Part | Module(s) | Responsibility |
| --- | --- | --- |
| Driver seam | `gamas/persistence/errors.py` | Backend-neutral names (`DatabaseError`, `OperationalError`, `IntegrityError`, `Row`) and `is_transient_lock()`. Aliases of the `sqlite3` classes today, so `except`/`isinstance` behave exactly as before. |
| Dialect | `gamas/persistence/dialect.py` | `Dialect` protocol — placeholders, `begin_write()`, `upsert()`, `insert_returning()`, `now_utc()`, `json_extract()` — and its only implementation `SQLITE`. New engine-specific SQL is built here. |
| Connection & transactions (main DB) | `gamas/db_core.py` (`DatabaseCore`) | Writer + query-only WAL connections (`busy_timeout=5000`, `aiosqlite.Row` factory, `foreign_keys=ON`), migrations, permission hardening, and the single serialized writer `_transaction()` (asyncio lock → `BEGIN IMMEDIATE` with bounded lock retry → balance-cache flush → commit; rollback on any exception). |
| Session API (main DB) | `gamas/persistence/session.py` | The sanctioned way for code outside repositories to touch the main DB: `read_rows`/`read_one` (query-only connection), `primary_rows`/`primary_one` (writer connection, read-your-writes) and **`transaction(db)`**, the one write path, yielding a `WriteSession` (`execute` → `ExecResult(rowcount, lastrowid)`, `rows`, `one`). Pure delegation to `DatabaseCore`; no new connection or lock. |
| Side stores | `gamas/persistence/sync.py` | Blocking per-call connections (`open_sync_connection`, autocommit) and `write_transaction()` (`BEGIN IMMEDIATE`/commit/rollback) for the separate SQLite files: LLM quota ledger (`gamas/llm_quota.py`) and shared rate-limit windows (`gamas/web/limiters.py`). |
| Repositories | `gamas/db_*.py`, `gamas/asr/db.py`, facade `gamas/db.py` | Domain SQL. `Database` is the compatibility facade whose surface and SQL text are frozen by `tests/test_phase5_facade_surface.py`. Module-level repositories built on the session API: `db_web_auth.py` (web sessions, accounts, OTP/reset grants, roles), `db_admin_views.py` (admin console counts/pages, explore moderation, daily job report), `db_explore_seed.py` (explore bank seeding). |
| WSGI bridge | `gamas/db_broker.py` | Runs facade coroutines for WSGI threads on one dedicated loop. Unchanged. |

### Rules (enforced by `tests/test_db_layer_boundary.py`)

1. `import sqlite3` / `aiosqlite` only inside the layer (`gamas/persistence/`,
   `gamas/db.py`, `gamas/db_*.py`, `gamas/asr/db.py`). Offline operator scripts
   that operate on SQLite files (backup API, read-only URIs, legacy import,
   benchmark instrumentation) are an explicit allowlist.
2. No raw connection access outside the layer (`x.db.execute*`, `x.read_db`,
   `x._transaction()`, `x._write(_many)()`, importing `_rows`). The
   shrink-only ratchet (`RAW_ACCESS_PENDING`) is empty since PR 2 and a test
   keeps it empty.
3. Writes that must be atomic (receipt/card approval + credit + audit, holds,
   refunds, referral rewards) run in **one** `_transaction()`/`transaction()`
   block; raising inside it rolls back every statement.
4. Async code never blocks the loop: main-DB calls are aiosqlite coroutines;
   side-store calls are blocking and must stay on `asyncio.to_thread`/executor
   paths or WSGI threads (unchanged call sites).
5. Migrations: add new numbered files only; never edit applied ones.

## Inventory (before this work, `main` @ 85ac40d)

Driver imports outside the repositories:

| File | Usage | Resolution |
| --- | --- | --- |
| `gamas/job_worker.py` | `sqlite3.Error` / `sqlite3.OperationalError` in error classification and heartbeat | PR 1: `persistence.errors` aliases |
| `gamas/llm_quota.py` | own `sqlite3.connect` + manual `BEGIN IMMEDIATE`/commit/rollback | PR 1: `persistence.sync` |
| `gamas/web/limiters.py` | own `sqlite3.connect` + manual `BEGIN IMMEDIATE`/`COMMIT` | PR 1: `persistence.sync` |
| `scripts/{admin_report_bench,identity_reconciliation,import_v2,plan_catalog_preview,web_db_bench}.py` | offline tools on SQLite files | allowlisted (SQLite-specific by nature) |

Raw SQL on the shared connections outside repositories (statement sites):

| File | Sites | Domain | Resolution |
| --- | --- | --- | --- |
| `gamas/web_auth.py` | ~43 | web sessions, accounts, OTP, reset grants | PR 2: `db_web_auth.py` |
| `gamas/web_admin.py` | ~17 | admin lists/counts (read-only connection), blog stats, explore moderation + audit | PR 2: `db_admin_views.py` |
| `gamas/web_rbac.py` | 5 | stored role reads, role change + audit (one txn) | PR 2: `db_web_auth.py` |
| `gamas/explore_seed.py` | 9 | explore bank seeding (one txn, dry-run rollback) | PR 2: `db_explore_seed.py` |
| `gamas/jobs_report.py` | 1 | daily submissions report | PR 2: `db_admin_views.py` |
| `gamas/asr/db.py` | 31 | media uploads/attempts/audio/provider health | already a repository (`AsrRepository`); stays |

Everything else (`gamas/maintenance.py`, routes, services) already uses facade
methods.

## Plan

1. **PR 1 — core + driver isolation.** Add `gamas/persistence` (errors,
   dialect, sync, session). Move `job_worker`, `llm_quota`, `limiters` off
   `sqlite3`; `db_core._is_transient_sqlite_lock` delegates to
   `persistence.errors`. Add the boundary guard with the raw-access ratchet.
   No SQL text changes; no facade changes.
2. **PR 2 — repositories.** Move the SQL from the ratchet modules into
   repository modules (same statements, same connection choice, same
   transaction boundaries, built on `persistence.session`) and empty the
   ratchet. The 54 new repository functions were *added* to the frozen SQL
   digest table; no existing digest changed. Two triple-quoted explore-seed
   statements lost only leading indentation. Policy (lockout, cooldown,
   timing equalization, escalation guards) stays in the callers.
   `tests/test_db_layer_atomicity.py` injects failures (TEMP triggers aborting
   the audit or ledger insert, a failing referral step) into card and manual
   receipt approval and role changes, and proves status, ledger credit, cached
   balance and audit roll back together, then succeed exactly once.

   Inside a caller-owned transaction, explore seeding's reads now use the
   plain writer read (`WriteSession.rows`) instead of the lock-retrying
   `_rows`; the transaction already holds the write lock, so lock contention
   on those reads cannot occur.
3. **PR 3 — dialect conformance.** `tests/test_dialect_conformance.py` is the
   suite every `Dialect` implementation must pass against a live database of
   its engine. It asserts behaviour, not SQL text: positional binds,
   upsert (update all / named columns / do nothing, identifier validation),
   `RETURNING`, `now_utc()` in the app's ISO shape, JSON extraction (nested,
   array, missing, unsafe paths rejected), commit/rollback, `begin_write()`
   excluding a second writer, and concurrent upserts converging. A backend
   registers a `DialectHarness` (dialect + connection factory + lock-error
   predicate) in `HARNESSES` and subclasses the mixin; SQLite is the only
   harness today.

## Adding a backend later (not done here)

Implement `Dialect` for the engine and make it pass
`tests/test_dialect_conformance.py` through a new `DialectHarness`, give `DatabaseCore` an engine-specific
connection factory (the PRAGMA block in `connect()` and `BEGIN IMMEDIATE` in
`_transaction()` are the only SQLite-specific lifecycle statements), port the
repository SQL (the digest test shows every function that carries SQL), and
run the full regression suite against it.
Migrations would need a parallel per-engine directory.
