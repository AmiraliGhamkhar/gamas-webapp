# AUD-009: database broker overhead

Measured 2026-12-22 on a 2-core, 4 GB sandbox (Python 3.11, SQLite 3.40).
The load generator runs the WSGI app in-process from N threads: what one
threaded WSGI process does, without HTTP parsing. Seed data: 200 users, each
with 12 study packs and 30 jobs. No providers are called. Compare the two
columns with each other; do not read them as production capacity.

```bash
python -m scripts.web_db_bench micro       # primitive costs
python -m scripts.web_db_bench endpoints   # per-route trips and lock time
python -m scripts.web_db_bench run         # closed-loop matrix
python -m scripts.web_db_bench run --scenarios login --concurrency 32 --rate 150
```

## Findings (before)

| Candidate | Verdict |
| --- | --- |
| Thread hand-offs under the GIL | **Dominant.** 8 threads ran at 679 req/s on 2 cores and 1,364 req/s pinned to 1 core. |
| `asyncio.run()` per database call | **Contributes.** Two throwaway event loops per request, each adding hand-offs. |
| scrypt on the broker's loop | **Dominant during logins.** 35 ms per hash with every other request waiting; p99 loop stall ~40 ms. |
| Broker lock | Held 98% of the time at 4+ threads, but mostly because of the above: 1 core doubled throughput with it still held 94%. |
| Round trips | 1.8 per request (session, then handler). Not a problem. |
| Slow queries | None found: non-login routes hold the lock 0.2-2.3 ms. |
| SQLite write lock | Visible only with 4 writing processes; no failed requests from it. |
| Filesystem | Not a measured factor. BLOB/artifact downloads were not load tested. |

## Changes

1. `DatabaseBroker.run_sync`: request threads wait on the broker's future
   directly instead of creating an event loop. Same lock, same connection, same
   callbacks. It refuses to be called from a running loop.
2. Login hashes outside the broker lock, on one dedicated thread per process.
   `authenticate_password` still makes every decision (lockout, ban, counters)
   under the lock on freshly read rows; a precomputed result is used only if
   the stored digest is still the one it was computed against.

## Results, closed loop (median of 3 runs, 2,000 requests each)

| Reads, threads | req/s before → after | p95 ms | p99 ms |
| --- | --- | --- | --- |
| 1 | 769 → 1286 | 2.3 → 1.7 | 2.9 → 2.0 |
| 4 | 595 → 1243 | 9.7 → 4.9 | 10.9 → 5.8 |
| 8 | 583 → 1228 | 18.7 → 9.1 | 20.6 → 10.2 |
| 16 | 594 → 1148 | 35.1 → 18.8 | 39.2 → 20.5 |
| 32 | 592 → 1219 | 67.2 → 34.6 | 72.5 → 39.6 |

| 90% reads / 10% writes, threads | req/s | p95 ms | p99 ms |
| --- | --- | --- | --- |
| 1 | 565 → 939 | 3.3 → 2.2 | 8.4 → 6.2 |
| 4 | 486 → 852 | 14.6 → 9.8 | 20.6 → 14.3 |
| 8 | 508 → 853 | 23.7 → 16.3 | 31.0 → 22.7 |
| 16 | 483 → 866 | 48.5 → 29.7 | 55.4 → 34.3 |
| 32 | 385 → 847 | 120.8 → 52.6 | 133.0 → 57.8 |

CPU per request fell from 1.8 to 0.9 ms (reads) and 2.1 to 1.2 ms (mixed) at 8
threads. Peak RSS (52 MB), trips and SQL statements per request are unchanged.

## Results, 5% logins, equal arrival rate, 32 threads

| Offered req/s | Non-login p95 ms | Non-login p99 ms | Login p50 ms |
| --- | --- | --- | --- |
| 50 | 38 → 3.1 | 54 → 8.0 | 56 → 48 |
| 150 | 106 → 3.1 | 225 → 4.8 | 80 → 48 |
| 250 | 370 → 3.6 | 418 → 6.0 | 309 → 58 |

Peak RSS stayed at 68-69 MB.

In the closed-loop login scenario, login latency gets **worse** at high
concurrency (p50 231 → 1076 ms at 32 threads). Faster clients asked for twice
as many logins (14 → 27/s), which is what one hashing thread can do. Peak RSS
there rose from at most 69 to at most 96 MB.

## Results, several processes (mixed, 1 thread each, equal arrival rate)

| Processes / offered req/s | p99 ms, three rounds before | after |
| --- | --- | --- |
| 4 / 500 | 22, 26, 21 | 15, 21, 22 |
| 4 / 1000 | 101, 41, 30 | 54, 38, 30 |

Closed loop, p99 for 4 single-threaded processes rose from about 15 to 22 ms
while throughput rose about 26%: more writes per second reach SQLite's single
writer. It does not appear at equal load.

## Not changed

- Merging the session lookup into the handler's call would save at most one
  ~0.3 ms trip and would reorder the authentication pipeline.
- Registration, password change/reset and one-time codes still hash on the
  broker loop. They are rate limited and rare; they were not load tested.
- The broker lock, transactions, billing and schema are untouched.

## Limits of these numbers

Not measured under a real WSGI server or on the production host. A server that
runs one request per process has no in-process queueing: only the per-request
saving (the 1-thread rows) applies there, and a login costs one extra trip.
