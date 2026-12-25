# Global State and Error Inventory (Phase 7 Part A)

Inventory taken at Phase 7 start (commit `21bf9b7`), before any production
change. It is the reference for the Phase 7 refactor: Part B unifies the
error hierarchy and the exception→HTTP table; Part C moves mutable globals
behind an explicit app context. Anything not listed here as *changed* must
keep its current behaviour.

**Status — Phase 7 delivered:** Part B1 added `gamas.errors.GamasError`
(§2 intro), Part B2 centralized the §2.1 mappings into the single table in
`gamas/web/errors.py`, Part C renamed the per-app container to `AppContext`
keeping `AppDependencies` as an alias (§1.3) and collapsed the duplicate
`gamas/web/settings.py` settings cache into the `webapp_api` one (§1.2).
§4 records the contract against what landed.

Method: AST scan of `gamas/**/*.py` for module-level assignments, exception
class definitions, and `except` handlers, cross-checked against manual reads
of each site. Numbers: **56 exception classes**, **435 `except` handlers**
(105 `except Exception`, 8 `except BaseException`, 0 bare), **~30 mutable
module-level objects** (plus frozen constant mappings, which are excluded).

---

## 1. Module-level mutable objects

### 1.1 Process-wide singletons

| Object | Module | Readers | Writers | Safety | Reset hook |
|---|---|---|---|---|---|
| `METRICS` (`MetricsCollector`) | `gamas/metrics.py:662` | `db_*`, `job_*`, `llm/*`, admin health, routes | every record/increment call | thread-safe: internal `threading.Lock` on every mutation and `snapshot()` | `METRICS.reset()` (tests call it) |
| `_broker` + `_broker_guard` (`threading.Lock`) | `gamas/db_broker.py:161` | every `with_db`/`run_db` request path | lazy `get_broker()` under lock; `reset_broker()` | thread-safe by lock; broker owns a dedicated asyncio loop in one thread, so DB calls from any thread/process-pool thread funnel onto it | `reset_broker()` (conftest runs it per test and at session finish) |
| `_pool` (`ProcessPoolExecutor \| None`) | `gamas/cpu_pool.py:111` | booklet/media CPU offload | opt-in via `GAMAS_BUILD_POOL=1`; `shutdown_pool()` sets `None` | single process; creation not locked (called once at startup) | `cpu_pool.shutdown_pool()` |
| `_LOOP_POOLS` (`WeakKeyDictionary[loop, CapacityPool]`) | `gamas/capacity.py:179` | `pool_for(loop)` on every LLM call | lazily created per event loop | safe for its use: each asyncio loop is single-threaded; WeakKeyDictionary avoids leaks when test loops die | `capacity.reset_pools()` (also called by `llm.reset_cooldowns()`) |
| `_LLM_COOLDOWNS` (`LoopCooldownRegistry`) | `gamas/llm/routing.py:52` | routing/backoff decisions | cooldown marking after failures | per-event-loop, same reasoning as above | `llm.reset_cooldowns()` |
| `_RECORD_FACTORY_INSTALLED` (`bool`) | `gamas/logging_config.py:54` | `_install_record_factory()` | once at logging setup | process-global by design; idempotent install | none (never uninstalled) |

### 1.2 Caches (module level)

| Object | Module | Readers | Writers | Safety | Reset |
|---|---|---|---|---|---|
| `_env_settings_cache` (`(stamp, Settings) \| None`) | `gamas/webapp_api.py:44` — the **single** cache since Part C (the duplicate in `gamas/web/settings.py:16` was removed; `get_settings(None)` now delegates here) | `AppContext.settings` / `get_settings()` when no explicit settings | `_cached_env_settings()` rewrites when `.env` mtime/size changes | unsynchronized read-modify-write; benign in single-threaded WSGI, racy under threaded servers (last writer wins with an equal-stamp value) | tests assign `webapp_api._env_settings_cache = None` |
| gzip cache (`dict[(path, mtime, size), bytes]`, max 32, `cache.clear()` on overflow) | `gamas/web/spa.py:93` | SPA static serving | on miss | per-app (owned by `AppDependencies.gzip_cache`) — not shared between two `make_wsgi_app` calls | per-app instance |
| `_WORD_RE_CACHE` (`dict[str, re.Pattern]`) | `gamas/document/assets.py:127` | booklet asset lookup | on miss | unbounded, unsynchronized; only written from job workers (one loop each) — practically safe, never cleared | none |
| `manifest()` `@lru_cache(maxsize=1)` | `gamas/document/assets.py:138` | asset QA, booklet render | first call | `functools.lru_cache` is thread-safe | `manifest.cache_clear()` (unused by tests) |
| `build_source_index()` `@lru_cache(maxsize=16)` | `gamas/booklet/evidence/source_evidence.py:49` | booklet evidence scoring | first call | thread-safe cache, values immutable | `cache_clear()` |
| `question_tokens()` `@lru_cache(maxsize=2048)` | `gamas/explore_seed.py:112` | explore seeding/dedupe | first call | thread-safe, immutable values | `cache_clear()` |
| learning/review HTML `@lru_cache(maxsize=1)` | `gamas/learning_html.py:49`, `gamas/review_sheet_html.py:122` | renderers | first call | thread-safe, immutable | `cache_clear()` |

### 1.3 Per-app state (instance-owned via `AppContext`)

Created in `make_wsgi_app` → `AppContext.__init__` (Part C renamed the
class; `AppDependencies` remains a module-level alias of the same class),
one set per app instance — **two app instances do not share these**
(characterization tests `test_two_apps_do_not_share_per_app_state` and
`test_app_context_is_explicit_and_per_app` pin this):

- `credential_limiter` / `otp_limiter` / `payment_limiter`
  (built on first use by `build_limiters`: `SharedSlidingWindowLimiter` over a
  SQLite file beside `DB_PATH`, with per-process deques as fallback;
  thread-safe; no reset hook — test harness uses unique `REMOTE_ADDR` per
  call instead). Apps with different `DB_PATH`s stay independent.
- `gzip_cache` (see §1.2).
- `_explicit_settings`, `_otp_delivery`, `_pay_gateway`, `web_dist`,
  `private_assets_dir`, `root_spa`, `_clock`, `settings_resolver`.

### 1.4 Per-context (ContextVar) state — not shared across requests/jobs

| Object | Module | Purpose |
|---|---|---|
| `log_job_id` | `gamas/logging_config.py` | stamps `job_id` onto log records |
| `_CURRENT`, `_JOB_ID` | `gamas/booklet/telemetry.py` | booklet telemetry scope |
| `_REQUEST_STAGE`, `_REQUEST_USAGE`, `_ACTUAL_USAGE_TOKENS`, `_WIRE_ATTEMPTS`, `_SAMPLING_TEMPERATURE` | `gamas/llm/state.py` | per-request LLM stage/usage bookkeeping |

Each has scope enter/exit helpers; failure-safe (exit in `finally`). Not
part of the app context; left as-is in Phase 7.

### 1.5 Lazily-bound module globals (import seams)

| Object | Module | Notes |
|---|---|---|
| `_LAZY` + module `__getattr__` | `gamas/booklet/__init__.py:78` | PEP 562 lazy re-exports; `_resolve_llm()` binds names into `globals()` **only if not already present** (monkeypatch seam tests rely on) |
| `_LAZY_LLM` + `__getattr__` / `_resolve_llm()` | `gamas/booklet/outline.py:40` | same pattern for `gamas.llm` names |
| `_UNPARSED_SSE` sentinel dict | `gamas/llm/streaming.py:64` | shared sentinel compared by identity (`chunk is _UNPARSED_SSE`); must stay a single object |
| `_BOOKMARK_COUNTER_ATTRIBUTE` | `gamas/docx_export/_theme.py:30` | *not* a global counter anymore — counter is per-document attribute (fixed in an earlier phase; kept here for the record) |

### 1.6 Frozen constant mappings (not mutated — listed for completeness)

Dozens of module-level `dict`/`set`/`list` literals are configuration
tables read on every request (`_AUTH_STATUS`, `_STATUS_TEXT`, `ROLE_RANK`,
`PERMISSIONS`, `VALID_JOB_TRANSITIONS`, `REWARD_CATALOG`, `DIALECTS`,
`MODEL_PROFILES`, `TASK_PROVIDER_ORDER`, `PAYLOAD_VALIDATORS`, …). They are
never written after import; `ruff`/review treat them as constants. Phase 7
must not move them (no behaviour gain, large diff risk).

### 1.7 Safety summary

- **Thread safety**: `METRICS`, `SlidingWindowLimiter`, `functools.lru_cache`
  caches are explicitly locked/thread-safe. `db_broker` is lock-guarded. The
  two `_env_settings_cache` globals and `_WORD_RE_CACHE` are unsynchronized
  (documented race: benign value-equal rewrites; left as-is or moved into
  the app context in Part C without changing access semantics).
- **Process safety**: `METRICS` and the caches are per-process (the job
  worker and media worker run in separate processes with their own copies).
  Cross-process coordination lives in SQLite (`llm_quota`, job leases, request
  budgets), not
  in these objects. `cpu_pool._pool` is explicitly per-process (spawn).
- **Event-loop safety**: `capacity._LOOP_POOLS` and `llm.routing._LLM_COOLDOWNS`
  are keyed by event loop, so independent loops (WSGI thread vs. test
  `asyncio.run`) never share cooldown/pool state.

---

## 2. Exception classes

56 classes. Bases today: most inherit `RuntimeError`; `ValueError` roots:
`UserBannedError`, `InvalidJobPayloadError` (also `JobQueueError` → dual
root), `AuthError`, `PaymentGatewayConfigError`, `OtpConfigError`,
`ReviewPlanError`; plain `Exception` roots: `BlogError`, `RbacError`,
`_RouteError`, `_DryRunRollback`; `MissingAsset(LookupError)`.

Pinned by `tests/test_phase7_errors_characterization.py`:
`__module__`, stdlib roots, LLM `__module__ == "gamas.llm"` + pickling.

Since Part B1 every class also inherits `gamas.errors.GamasError` (roots
composed as multiple bases, e.g. `class AuthError(GamasError, ValueError)`;
no class renamed or moved, all stdlib roots unchanged — pinned by
`test_domain_exceptions_derive_from_gamas_error`).

### 2.1 HTTP-mapped (web layer)

Since Part B2 every status/body decision below is looked up in the single
ordered table in `gamas/web/errors.py` (one variant per route surface;
routes keep their `except` clauses and side effects). The mappings and
bodies are unchanged — the route-contract snapshot and the response-body
tests pin them.

| Exception | Module | Raised in | Caught in | HTTP mapping |
|---|---|---|---|---|
| `AuthError` (`code`, `status`) | `web_auth.py` | session/CSRF/rate-limit failures | `routes/auth.py` (7 sites) | `_AUTH_STATUS` map → 400/401/403/409/429; body `{"error": code}` |
| `RbacError` (`code`, `status`) | `web_rbac.py` | role/permission denials | `web_admin.py:686` | admin dispatcher → 401/403 |
| `BlogError` (`code`, `status`) | `db_blog.py` | admin blog CRUD validation | `web_admin.py:684` | admin dispatcher → 400/404/409 |
| `_RouteError` (`code`, `status`) | `web_admin.py` | admin route validation | `web_admin.py:682` | admin dispatcher → `_STATUS_TEXT` (400/401/403/404/409/429) |
| `InsufficientBalanceError` | `db_core.py` | `db_billing.py` charge paths | `routes/jobs.py:128,192`, `job_service.py:870` | 402 `{"error":"insufficient_balance"}` |
| `UserBannedError` | `db_core.py` | billing/job admission, route re-checks | `routes/jobs.py`, `library.py:160`, `payments.py:101`, `rewards.py:68` | 403 `{"error":"user_banned"}` |
| `OpenPaymentError` | `db_core.py` | `db_payments.py` | `routes/payments.py:103` | 409 `{"error":"open_payment_exists"}` |
| `QueueCapacityError` / `UserJobLimitError` | `db_jobs.py` | `db_jobs_admission.py` admission | `routes/jobs.py:146,198`, `job_service.py:864-867` | 429 `queue_full` / 409 `user_job_limit` (jobs create), 429/409 on retry |
| `JobNotFoundError` | `db_jobs.py` | `db_jobs.py`, `job_service.py:1108` | `routes/jobs.py:190,234` | 404 `{"error":"job_not_found"}` |
| `InvalidJobTransitionError` | `db_jobs.py` | `db_jobs_leases.py` / `db_jobs_recovery.py` transitions | (worker treats as terminal via `JobQueueError` catch) | retry/cancel: 409 |
| `PaymentGatewayError` (`code`, `transient`) | `payment_gateway.py` | adapters (zarinpal/zibal/sandbox) | `routes/payments.py:139,264`, `routes/callback.py:63` | 502/503 `gateway_*`; transient → 503 |
| `PaymentGatewayConfigError` | `payment_gateway.py` | env parsing at startup | — (fails `make_wsgi_app`) | startup failure, not HTTP |
| `OtpConfigError` | `otp_delivery.py` | env parsing at startup | — | startup failure |
| `QueueFullError` (base of capacity errors) | `db_jobs.py` | — | `job_service.py:867` | folded into capacity mapping above |

Route dispatch order that produces these responses (single pipeline, must be
centralized without reordering): session resolve → CSRF → known-path gate →
public router (health/blog/plans/callback) → auth router → private router
(`_private_dispatch`: `resolve_private_session` → rbac → route handler) →
SPA fallback. `web/app.py` itself answers 403 `csrf_failed`, 404
`not_found`/`method_not_allowed`; middleware answers 401 `authentication_required`
and 404 for unknown `/api/*` paths (via `paths.known_api_path`).

### 2.2 Job-retry mapped (`classify_job_exception` in `job_worker.py`)

Returns `(retryable, error_code, safe_message, retry_after)`:

| Exception / condition | retryable | code |
|---|---|---|
| `TransientJobError` / `PermanentJobError` (subclass `JobExecutionError`) | pass-through fields | pass-through |
| `InvalidJobPayloadError` | no | `invalid_payload` |
| `InsufficientBalanceError` | no | `insufficient_balance` |
| `UserBannedError` | no | `user_banned` |
| `asyncio.TimeoutError` / `TimeoutError` | yes | `timeout` |
| `ConnectionError` | yes | `connection_error` |
| transient SQLite lock | yes | `database_busy` |
| other `sqlite3.Error` | no | `database_error` |
| `ValueError` / `TypeError` / `KeyError` | no | `invalid_input` |
| `exc.__module__` startswith `aiohttp` | yes | `http_transport` (retry-after from `exc.retry_after`) |
| **`exc.__module__ == "gamas.llm"`** and name in `{LLMTransientError, _TTFBTimeoutError}` | yes | `llm_transient` |
| **`exc.__module__ == "gamas.llm"`, other names** | no | `llm_permanent` |
| name in `{NoteQualityError, StructuringError, SectionGenerationError}` | no | `note_quality` |
| name in `{PresentationError, MediaToolError, OfficeError}` | no | `media_input` |
| `OSError` | yes | `io_error` |
| anything else | `retry_unknown` flag | `internal_error` |

**Critical invariant**: the LLM branch checks `type(exc).__module__` as a
*string* (never imports `gamas.llm`, never uses `isinstance`). `gamas/llm/errors.py`
pins `__module__ = "gamas.llm"` on every class. Part B must keep this working;
`test_classifier_uses_module_string_not_isinstance` pins the mechanism.

Other retry-relevant catches in `job_worker.py`: lease loss → drop outcome;
callback failures → log and continue; heartbeat/claim errors → log and
re-loop; `AlreadyRunningError` at startup → exit (another instance holds
the lock).

### 2.3 Domain/internal (raise → catch inside `gamas/`, no direct HTTP)

| Exception | Raised (representative) | Caught / effect |
|---|---|---|
| `LLMError` hierarchy (`LLMTransientError`, `LLMAuthError`, `LLMResponseError`→`LLMRequestError`→`LLMContextOverflowError`/`LLMOutputBudgetError`, `_TTFBTimeoutError`) | `llm/completion.py`, `llm/dialects.py`, `llm/transport.py`, `llm/routing.py` | `completion.py` re-wraps transport failures as `LLMResponseError`; booklet/notes catch `LLMContextOverflowError`/`LLMOutputBudgetError` to shrink budgets and retry; routing releases quota reservation on failure |
| `StructuringError` / `NoteQualityError` / `SectionGenerationError` | `booklet/merge.py`, `booklet/fallback.py`, `notes.py`, `booklet/gate.py` | `booklet/pipeline.py:786`, `verification.py`, `office_notes.py` degrade to transcript/partial output; classified `note_quality` by worker |
| `CapacityOverloadError` | `capacity.py:145` | `llm/routing.py:163` → provider cooldown |
| `QuotaUnavailable` | `llm_quota.py` reservation paths | `llm/routing.py:267` → next provider/fail |
| `DocExtractError` / `ScannedPdfError` / `EmptyPresentationTextError` | `doc_extract.py` | `doc_extract.py:289,448` wrap/annotate; job fails permanent (via `ValueError`-like terminal path) |
| `MediaToolError`, `WorkerError`, `OfficeError`, `PresentationError` | `media.py`, `media_worker.py`, `office.py`, `presentations.py` | `media.py` internal retries; `pdf_export.py:457` logs; worker classifies `media_input` |
| `TicketStateError`, `TicketLimitError`, `TooManyActiveJobsError` | `db_support.py`, `db_library.py` | surface as `ValueError`-style 400/409 in support/admin routes via generic handlers |
| `JobNotFoundError`, `LeaseLostError`, `DuplicateJobError` | `db_jobs.py`, `db_billing.py` | worker drops/keeps lease semantics; routes → 404/409 |
| `InvalidJobPayloadError` | 63 sites in `db_jobs_*.py` payload validation | worker → terminal `invalid_payload`; routes → 400 |
| `PaymentSnapshotError` | `db_payments.py:903` | `web_admin.py:371` → admin 409/400 via `_RouteError` translation |
| `AlreadyRunningError` | `instance_lock.py:63` | `job_worker.py:1240` exits; `instance_lock.py:102` reports |
| `GenerationShortfallError` | `learning.py` (B4 minimums) | billing refunds once; no HTTP of its own |
| `LearningHtmlRenderError`, `ReviewSheetRenderError`, `ReviewSheetError`, `ReviewPlanError` | renderers/validators | artifact-validation catches turn them into `ValueError`/reports |
| `SourceCoverageError` | `booklet/coverage.py:110` | never caught in-package — fails the booklet job (permanent) |
| `MissingAsset` | `document/assets.py` | caught in-package (`assets.py:187,217`) → warning/empty manifest |
| `_DryRunRollback` | `explore_seed.py:396` | caught at `explore_seed.py:402` — control-flow exception for dry runs |
| `MediaToolError` in `media.py` | tool invocations | `media.py:265,352,364,376` retry with alternate tool |
| `OtpDeliveryError` | sender failures | `web_auth` → `AuthError(delivery_unavailable)` → 503 (indirect) |
| `WorkerError` in `media_worker.py` | worker CLI | printed to stderr, exit code — process boundary |

---

## 3. Broad except handlers (`except Exception` / `except BaseException`)

435 handlers total; **105 `except Exception`, 8 `except BaseException`, 0 bare**.
Top specific handlers (not listed individually): `(TypeError, ValueError)` ×42,
`ValueError` ×34, `OSError` ×33, `ImportError` ×13, `asyncio.CancelledError` ×10.

### 3.1 `except Exception` — grouped by behaviour (file:line)

**A. Re-raise wrapped as a domain error (narrowing candidates — only narrow
when tests prove identical behaviour):**

| Site | Does |
|---|---|
| `artifact_validation.py:25,47,409,470` | wrap parse failures as `ValueError` with fixed messages |
| `doc_extract.py:220,235,291,303,450` | wrap reader failures as `DocExtractError` (Persian messages) |
| `llm/completion.py:706,723` | wrap as `LLMResponseError(str(exc))` |
| `payment_gateway.py:239` | wrap as `PaymentGatewayError('gateway_timeout', scrubbed, transient=True)` |
| `pdf_common.py:69` | wrap font read failure as `OfficeError` |

**B. Log-and-continue / log-and-degrade (observability, ops rely on messages):**

| Site | Does |
|---|---|
| `job_worker.py:493,709,723,821,1081,1091,1190` | progress/claim/heartbeat/lease/callback/reconciliation failures logged, loop continues |
| `notes/_sections.py:511`, `notes/_pipeline.py:414,566,586,708,711` | checkpoint/callback/telemetry failures logged; `2874` re-raises unless `is_recoverable_provider_failure` |
| `booklet/outline.py:298`, `booklet/pipeline.py:359`, `booklet/planning.py:505`, `booklet/telemetry.py:46` | ledger/trace/fallback-plan/telemetry failures logged or recorded |
| `db_broker.py:109,123,145` | close-path failures logged |
| `db_reporting.py:295,308,598` | admin probe/schema/metric restore failures logged, degrade to zero |
| `docx_export/_layout.py:552`, `docx_export/_cover.py:141,167`, `notes_pdf.py:619,1047` | asset embed / Typst→ReportLab fallback logged |
| `office.py:1128`, `office_ai.py:368,479`, `office_notes.py:59`, `presentations.py:466,492,512,524,900,917,1247`, `transcript.py:753` | per-item extract/progress failures logged, item skipped |
| `web/routes/callback.py:68` | unexpected callback error → `logger.exception`, 500 JSON |
| `web/routes/health.py:41` | healthz DB check failure → 503 |
| `web/routes/rewards.py:70` | unexpected redeem error → 500 `redemption_failed` "no points deducted" |
| `web_auth.py:446,646` | referral attribution logged; OTP delivery failure → `delivered = False` → 503 |
| `logging_config.py:232` | handler emit failure → `handleError` (logging stdlib contract) |
| `web_admin.py:514` | option parsing failure → `options = []` |
| `pdf_export.py:459` | office PDF build failure logged |

**C. Fallback / return-default (behaviour = degrade silently):**

| Site | Does |
|---|---|
| `artifact_validation.py:293` | unparseable review HTML → report with error string |
| `cpu_pool.py:96,105` | unpicklable/failed pool submission → thread path |
| `doc_extract.py:382` | probe returns `False` |
| `document/qa.py:300` | skip broken asset row (`continue`) |
| `explore_recommender.py:119,217` | bad date → `age_days = 0.0` |
| `fileio.py:38,59,64` | cleanup `pass` |
| `http/wsgi.py:72` | bad environ item → `{}` |
| `job_worker.py:764` | name lookup fallback `return base` |
| `jobs_report.py:28,80` | row parse → `None` / `continue` |
| `media_worker.py:139,203,207,211,256,286,301,312,362,417,432,454,633,695` | GStreamer probe/parse fallbacks (return defaults, skip, stderr print) |
| `metrics.py:232,240` | RSS probe → `0` |
| `receipt_files.py:86` | receipt check → `False` |
| `otp_delivery.py:222,396` | capture scrubbed `last_error`, retry loop continues |
| `media.py:146,150,156` | cancellation cleanup `pass` |
| `web/context.py:23` | broken Cookie header → `SimpleCookie()` empty |
| `web_auth.py` (via `646`) | see B |

**D. `except BaseException` (8)** — all deliberate:

| Site | Does |
|---|---|
| `db_core.py:441` | rollback on any failure incl. `CancelledError`, then re-raise |
| `job_service.py:679,959` | temp-file cleanup in `finally`-style handlers, re-raise |
| `llm/completion.py:139,321` | record failure category in telemetry, re-raise |
| `llm/routing.py:317` | record failure category, release reservation, re-raise |
| `llm_quota.py:162,294` | `conn.rollback()` on any failure, re-raise |

**E. Web-layer broad excepts (4 — the ones Part B cares about):**

| Site | Does | Phase 7 note |
|---|---|---|
| `web/context.py:23` | cookie parse → empty jar | leave (defensive input parsing, no domain error involved) |
| `web/routes/callback.py:68` | `logger.exception` + 500 JSON | leave; message pinned by callback tests |
| `web/routes/health.py:41` | `logger.warning` + 503 | leave; ops log line |
| `web/routes/rewards.py:70` | 500 JSON with fixed detail | leave; response body pinned |

No broad except is narrowed in Phase 7 unless a characterization test proves
identical behaviour for the narrowed set (none currently do — documented
here as *left as-is* per the task rule).

---

## 4. What Part B / Part C will change (contract)

**Delivered in Phase 7** — commits `a9f63b2` (B1), `d3ee5eb` (B2),
`55eaf9e` (C); what landed matches the contract below:

- **Part B**: add `GamasError` base under the existing classes without
  renaming or moving any class (all 56 keep their module and stdlib roots —
  pinned by `HIERARCHY_ROWS`); centralize the HTTP status/body mapping of
  §2.1 into one table in `gamas/web` reproducing the exact status codes and
  bodies the route-contract snapshot pins; keep
  `classify_job_exception`'s `__module__` string checks working (pinned).
  → landed as `gamas/errors.py` + `gamas/web/errors.py` (15 route-surface
  variants; `web_admin` joins through a lazy `_RouteError` import so the
  module graph stays acyclic; `_AUTH_STATUS`/`_STATUS_TEXT` moved into the
  table).
- **Part C**: build an explicit context in `make_wsgi_app` owning the
  per-app objects of §1.3 (and, where safe, the settings caches of §1.2);
  module-level accessors remain as thin shims; `METRICS`, `db_broker`,
  capacity/cooldown registries stay process-scoped singletons behind their
  existing reset hooks (pinned by `test_phase7_global_state_characterization`).
  → landed as `AppContext` (alias `AppDependencies`), and the "where safe"
  settings cache was consolidated: `web.settings.get_settings(None)`
  delegates to `webapp_api._cached_env_settings` (the cache tests reset and
  patch). The remaining process-scoped singletons and their reset hooks are
  unchanged.
