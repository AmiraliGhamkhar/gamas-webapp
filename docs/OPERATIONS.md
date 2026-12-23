# Operations

Gamas has two separately supervised processes: the WSGI website/API and the standalone booklet worker. Neither process launches or depends on a Telegram client.

## Routine checks

- Check website health at `/api/v1/healthz` and verify the built single-page app serves its deep links.
- Check worker liveness through the process supervisor and the admin job dashboard. Monitor retries, expired leases, safe failure codes and queue capacity.
- Run `python scripts/cpanel_preflight.py --offline` after runtime/configuration changes. Omit `--offline` when you also want configured-provider reachability checks.
- Back up the SQLite database and private artifact/input/receipt directories as a consistent set. Verify restoration against an isolated copy.
- Schedule `python -m gamas.job_worker --maintenance` (or `python scripts/gamas_maintenance.py`). Retention (old job rows and inputs after 90 days, receipts, and the `*_RETENTION_DAYS` settings) runs only then.
- Keep database, `.env`, job inputs, payment receipts and private artifacts outside web document roots, with owner-only permissions where supported.

## Worker lifecycle

Run `python -m gamas.job_worker` under systemd or an equivalent supervisor. Use `--once` for a one-claim smoke test or scheduled runner and `--maintenance` for maintenance-only execution. Do not run the worker inside a WSGI request or share a writable artifact directory with untrusted users. A worker service template is in `deploy/gamas-job-worker.service`.

The worker is responsible for durable queue leases/heartbeats, retries, cancellation, interrupted-job recovery and credit reservation/settlement. After a deployment, confirm that queued jobs drain and that completed artifacts remain downloadable by their owner.

## Provider and privacy operations

- Configure supported LLM routes (Gemini, AvalAI, OpenRouter), payment processing and OTP delivery explicitly. Keep API credentials in the private environment file or secret manager.
- The browser TinyASR workflow is client-side; `/app/media` uploads audio/video to the server. Uploaded media is not expired automatically, so monitor `ASR_MEDIA_DIR` ([data flows](../ARCHITECTURE.md#media-privacy-and-retention)). Submitted text reaches the LLM provider.
- Historical user identity mappings, payments, ledger entries, referrals and artifacts are business records. Preserve them during schema and deployment migrations; avoid direct ID rewrites.
- Keep receipts and private artifact storage backed up with the database. Payment receipt paths are internal metadata and must never be emitted to public clients.

## Incident response

If queue progress stalls, inspect worker logs, lease age, provider availability, database lock health, and private storage permissions. Prefer retrying through the application after the failure is understood. Do not delete job rows, holds, ledger rows, or identity records to force recovery. For a user-facing outage, web auth and already stored/downloadable artifacts remain independent from worker availability.
