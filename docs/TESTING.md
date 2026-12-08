# Testing

Run Python tests from the repository root in a Python 3.11–3.13 virtualenv.
The maintained CI regression selection and supported Python matrix are defined
in [`.github/workflows/tests.yml`](../.github/workflows/tests.yml); use that
file as the executable source of truth. Historical tests that import the
removed Telegram transport are not part of the maintained selection. Do not
claim the entire legacy `tests/` tree passes unless full collection and
execution succeed.

## Local validation

```bash
python -m pip install -e '.[dev]'
python -m pip check
python -m scripts.sync_requirements --check
ruff check .
python -m mypy
python -m compileall -q gamas_bot scripts tests passenger_wsgi.py web_wsgi.py
python -m pytest -q \
  tests/test_import_smoke.py \
  tests/test_identity_reconciliation.py \
  tests/test_cpanel_preflight.py \
  tests/test_web_auth.py \
  tests/test_web_auth_hardening.py \
  tests/test_web_payments.py \
  tests/test_web_booklet_journey.py \
  tests/test_web_admin.py \
  tests/test_blog_api.py \
  tests/test_blog_cms.py \
  tests/test_transport_neutral_maintenance.py \
  tests/test_receipt_files.py \
  tests/test_booklet_service.py \
  tests/test_booklet_rendering.py \
  tests/test_document_model.py \
  tests/test_docx_export.py \
  tests/test_doc_extract.py \
  tests/test_notes.py \
  tests/test_note_provider_compatibility.py \
  tests/test_llm.py \
  tests/test_normalized_source.py
python -m gamas_bot.media_worker check
cd miniapp && npm ci && npm test && npm run build
```

The CI workflow additionally builds and installs a wheel into a clean virtual
environment, imports the WSGI/API/worker/booklet components without Telegram
packages, performs a one-shot worker smoke run against a temporary database,
checks fresh migration/table integrity, and runs the frontend TypeScript,
production build and test gates. `npm test` uses Vitest/jsdom and mocks browser
APIs; it is not live WSGI or real-device execution. The frontend suite includes
TinyASR storage, asset-integrity, worker, offline-route and transcript-only
submission contracts.

Never point migration tests at production data. The migration-integrity gate
creates a temporary `Database`, checks applied SQL filenames against the
migration directory and compares application tables with `APPLICATION_TABLES`.
`python -m scripts.sync_requirements --check` confirms that
`requirements.txt` matches `[project].dependencies` in `pyproject.toml`.

Provider HTTP is mocked in regression tests; use no live keys, paid quota or
real personal documents. The workflow's `pip-audit` step is advisory and
network-dependent, so report it as a separate result. Network metadata probes
and generation tests consume external resources and are not routine CI.

## What automated tests do not prove

Automated frontend profiles simulate browser capability decisions. They do not
prove real browser/device compatibility, successful real WASM recognition,
model download performance, storage persistence, audio codec support or
transcription accuracy. Likewise, local tests do not establish live OTP/payment
provider availability, production host configuration, backups/restoration or
production worker supervision. Run and record those checks separately before
making production-readiness claims.
