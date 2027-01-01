# Documentation index

Read current behavior here. All documents listed below reflect the active
codebase.

## Product and system

| Topic | Authoritative document |
| --- | --- |
| User workflows and supported features | [Features](FEATURES.md) |
| Runtime components, entry points and data flow | [Architecture](../ARCHITECTURE.md) |
| Browser application visual and interaction rules | [Web design](../web/DESIGN.md) |
| Visual assets and 2K WebP inventory | [Assets](../web/src/assets/ASSETS.md) |
| Booklet generation, budgets, verification and failure behavior | [Booklet pipeline](BOOKLET_PIPELINE.md) |
| Booklet PDF/DOCX visual system | [Booklet design](BOOKLET_DESIGN.md) |
| HTTP routes and payload contracts | [API contract](../API_CONTRACT.md) |
| Tables, migrations and data integrity | [Database design](../DATABASE_DESIGN.md) |
| Database access layer, boundary rules and backend roadmap | [DB layer](DB_LAYER.md) |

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
| Dependency-audit exceptions (one justified ID per line) | [`quality/pip-audit-ignore.txt`](quality/pip-audit-ignore.txt) |
| Complexity gate baseline | [`quality/complexity-baseline.txt`](quality/complexity-baseline.txt) |
| Roles and permission checks | [Permissions](PERMISSIONS.md) |
| Browser-local speech recognition (TinyASR) | [TinyASR](TINYASR.md) |
| cPanel/Passenger hosting specifics | [cPanel](CPANEL.md) |
| Media, privacy and retention data flows | [Architecture](../ARCHITECTURE.md#media-privacy-and-retention) |
| Local development and code map | [Development](DEVELOPMENT.md) |
| Symptom-based help | [Troubleshooting](TROUBLESHOOTING.md) |

## Reference

| Topic | Document |
| --- | --- |
| Frontend architecture and global state | [Frontend](architecture/frontend.md), [Global state](architecture/global-state.md) |
| Identity transition background | [Identity transition](IDENTITY_TRANSITION.md) |
| Release and implementation changes | [Changelog](CHANGELOG.md) |
| Code audit, bugs and SOLID remediation backlog | [Code audit & SOLID remediation](CODE_AUDIT_AND_SOLID_REMEDIATION.md) |
| License | [LICENSE](../LICENSE) (proprietary, all rights reserved) |
