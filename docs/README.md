# Documentation index

Read current behavior here; archived material is not an instruction source.

## Product and system

| Topic | Authoritative document |
| --- | --- |
| User workflows and supported features | [Features](FEATURES.md) |
| Runtime components, entry points and data flow | [Architecture](../ARCHITECTURE.md) |
| Browser application visual and interaction rules | [Web design](../web/DESIGN.md) |
| Booklet generation, budgets, verification and failure behavior | [Booklet pipeline](BOOKLET_PIPELINE.md) |
| Booklet PDF/DOCX visual system | [Booklet design](BOOKLET_DESIGN.md) |
| HTTP routes and payload contracts | [API contract](../API_CONTRACT.md) |
| Tables, migrations and data integrity | [Database design](../DATABASE_DESIGN.md) |

## Build and operate

| Topic | Authoritative document |
| --- | --- |
| Environment variable inventory and configuration map | [`.env.example`](../.env.example) and [Configuration](CONFIGURATION.md) |
| Provider routing, capabilities, quotas and fallback | [Providers](PROVIDERS.md) |
| Installable PWA: manifest, service worker, cache policy and offline behavior | [PWA](PWA.md) |
| Install and first deployment | [Deployment](DEPLOYMENT.md) |
| Backups, updates, monitoring, retention and sizing | [Operations](OPERATIONS.md) |
| Admin commands, moderation and support | [Admin](ADMIN.md) |
| Prices, credit ledger and payment flow | [Billing](BILLING.md) |
| Security and privacy controls | [Security](SECURITY.md) |
| Canonical identity bridge, reconciliation, and cutover/recovery gates | [Identity cutover](IDENTITY_CUTOVER.md) |
| Test and CI gates | [Testing](TESTING.md) |
| Current architecture synchronization and verification snapshot | [Final architecture audit](FINAL_ARCHITECTURE_AUDIT.md) |
| Local development and code map | [Development](DEVELOPMENT.md) |
| Symptom-based help | [Troubleshooting](TROUBLESHOOTING.md) |

Point-in-time validation reports live in [`reports/`](reports/):
[E2E validation](reports/E2E_VALIDATION_REPORT.md),
[production readiness](reports/PRODUCTION_READINESS_REPORT.md) and
[validation](reports/VALIDATION_REPORT.md). Design reference exports are in
`design/stitch-reference/`; the code-complexity baseline is
[`quality/complexity-baseline.txt`](quality/complexity-baseline.txt).

[Changelog](CHANGELOG.md) records implementation history. Historical audits
and superseded guides are catalogued in [the archive](archive/README.md).
