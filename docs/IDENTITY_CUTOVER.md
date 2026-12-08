# Canonical identity bridge and production cutover gate

## Current phase

Migration `052_canonical_ownership_bridge.sql` is a **non-destructive bridge**, not the final identity cutover. It uses `internal_users.id` (introduced by migration 045) as the canonical internal principal and adds nullable canonical owner references to existing user-owned records, plus canonical actor/subject/reviewer, blog-author, broadcast-actor/recipient, and balance-dirty links. Existing ownership columns, Telegram identity records, balances, ledger rows, payments, study/library records, referral attribution, audit rows, and web credentials are not rewritten or deleted. Backfill is by exact `legacy_user_id` equality only; email and client-supplied identifiers are never used to merge identities.

Insert/update triggers maintain the bridge for future writes from the current legacy-key application. A missing canonical mapping remains NULL and must be treated as an integrity exception, not guessed. Migration runner retry after SQL completion but before recording the migration filename is covered by an idempotence test; added columns are filtered by the runner and indexes/triggers are `IF NOT EXISTS`.

**This phase does not yet meet the final independence acceptance criteria.** Current repositories still read/write legacy ownership keys; web auth and sessions still use those keys, the web RBAC path still accepts legacy `ADMIN_IDS`, and synthetic negative legacy IDs still exist for web registrations. Migration 052 intentionally does not claim otherwise or make an unsafe one-shot rewrite. A later reviewed application cutover must switch all repositories and authorization principals to canonical IDs, explicitly resolve the admin configuration, and only then consider dropping legacy fields in a separately approved destructive migration.

## Read-only reconciliation

Run against the same stopped/consistent database snapshot used for deployment planning:

```sh
.venv/bin/python -m scripts.identity_reconciliation \
  --db /srv/gamas/data/gamas.sqlite \
  --output /srv/gamas/backups/identity-reconciliation.json
```

After applying migration 052 in staging, and again after production's additive rollout, run the same command and retain both JSON outputs. The report includes, per ownership table:

- record counts and distinct legacy-owner counts (the before side);
- distinct canonical-owner counts (the after side);
- unmapped or mismatched owner references;
- exact actor, subject, and payment-reviewer mapping results;
- ledger row counts and seconds by kind, payments/holds/balance row counts and balance totals;
- identity orphan counts and `PRAGMA foreign_key_check` results.

The command exits `0` only when references reconcile; exit `2` means a report was generated but reconciliation is not clean; exit `1` means it could not produce a report. Never hand-edit canonical columns to make the report green. Investigate using source records and reviewed account evidence, preserve unresolved rows, and produce a signed exception list. A clean bridge report is a gate for planning the next phase, not authority to delete or merge accounts.

## Backup and recovery drill

Before any schema or application cutover, take an SQLite-consistent online backup and verify a disposable restore:

```sh
.venv/bin/python -m scripts.identity_reconciliation \
  --db /srv/gamas/data/gamas.sqlite \
  --backup /srv/gamas/backups/gamas-pre-canonical-$(date -u +%Y%m%dT%H%M%SZ).sqlite \
  --output /srv/gamas/backups/pre-cutover-report.json
```

The backup path must be on protected storage with adequate free space and the normal encrypted/off-host retention policy. The tool uses SQLite's backup API (safe with WAL), checks `integrity_check`, foreign keys, accounting fingerprints, and opens the backup as an isolated read-only restore to compare ownership. Keep the original live database untouched. For a recovery drill, copy the verified backup to a separate staging path, point a staging instance at that copy, run the report and application smoke tests there, and record the result. Do not test recovery by overwriting the production file.

If a later cutover fails: stop all writers; preserve the failed database and logs under a new name for diagnosis; restore the last verified backup to a separate path; run reconciliation/integrity checks and smoke tests; then switch the service's database path only through the approved deployment procedure. Retain both the failed copy and pre-cutover backup until the incident is closed. No destructive production migration is authorized by this document or migration 052.

## Final cutover blockers

Before a destructive migration is proposed, the next change must include all of the following:

1. Canonical IDs used for session/account joins, authorization, role assignments, every business repository, ownership-scoped API query, worker/job path, referrals, and audit writes; legacy Telegram values may remain only as historical external identity metadata.
2. A reviewed one-to-one mapping for existing principals and an explicit administrator-role conversion. Do not transfer `ADMIN_IDS` by assuming its values are canonical IDs; reconcile each configured principal and record its canonical ID through an operator-controlled process.
3. Dual-write/cutover compatibility or a maintenance window preventing mixed-version ownership writes; no request may choose another account by supplying an identifier.
4. Passing tests for auth/session/CSRF/fixation, cross-user access, admin escalation, recovery, duplicate identities, fresh/populated migration replay, referral attribution, and exact ownership/balance/payment/audit preservation.
5. A clean production-sized reconciliation report, tested backup and isolated restore, rollback rehearsal, and explicit approval before any field/table removal.
