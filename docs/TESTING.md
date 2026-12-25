# Testing

Run Python tests from the repository root in a Python 3.11–3.13 virtualenv.
The CI verification pipeline and supported Python matrix are defined in
[`.github/workflows/tests.yml`](../.github/workflows/tests.yml); use that file
as the executable source of truth.

## Local validation

```bash
python -m pip install -e '.[dev]'
python -m pip check
python -m scripts.sync_requirements --check
ruff check .
python -m mypy
python -m compileall -q gamas scripts tests passenger_wsgi.py web_wsgi.py
python -m pytest -q
python -m gamas.media_worker check
cd web && npm ci && npm test && npm run build
```

The CI workflow additionally builds and installs a wheel into a clean virtual
environment, imports the WSGI/API/worker/booklet components without Telegram
packages, performs a one-shot worker smoke run against a temporary database,
checks fresh migration/table integrity, and runs the frontend TypeScript,
production build, test and ESLint (`npm run lint`) gates. `npm test` uses Vitest/jsdom and mocks browser
APIs; it is not live WSGI or real-device execution. The frontend suite includes
TinyASR storage, asset-integrity, worker, offline-route and transcript-only
submission contracts.

Database-layer gates (see [DB layer](DB_LAYER.md)):
`tests/test_db_layer_boundary.py` keeps the SQLite driver and raw connection
access inside `gamas/persistence` and the repositories;
`tests/test_db_layer_atomicity.py` proves approval, credit and audit roll back
together; `tests/test_dialect_conformance.py` is the behaviour suite every SQL
dialect must pass (SQLite today).

Never point migration tests at production data. The migration-integrity gate
creates a temporary `Database`, checks applied SQL filenames against the
migration directory and compares application tables with `APPLICATION_TABLES`.
`python -m scripts.sync_requirements --check` confirms that
`requirements.txt` matches `[project].dependencies` in `pyproject.toml`.

Provider HTTP is mocked in regression tests; use no live keys, paid quota or
real personal documents. The workflow's dependency audits are blocking and
network-dependent, so report them as a separate result: `python -m
scripts.pip_audit_gate` fails on any known vulnerability not listed with a
justification in `docs/quality/pip-audit-ignore.txt`, and the frontend job runs
`npm audit --omit=dev --audit-level=high`. Network metadata probes
and generation tests consume external resources and are not routine CI.

## What automated tests do not prove

Automated frontend profiles simulate browser capability decisions. They do not
prove real browser/device compatibility, successful real WASM recognition,
model download performance, storage persistence, audio codec support or
transcription accuracy. Likewise, local tests do not establish live OTP/payment
provider availability, production host configuration, backups/restoration or
production worker supervision. Run and record those checks separately before
making production-readiness claims.
