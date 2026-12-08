# Administration

The web administration dashboard is mounted under `/admin`; server-side authorization is enforced on every `/api/v1/admin/*` route. Roles are `user`, `admin` and `super_admin`; configure the initial super-admin using the internal web account ID in `ADMIN_IDS`, then manage roles through the admin UI. See [Permissions](PERMISSIONS.md) for the complete capability matrix.

Available web operations include user lookup/moderation, credit grants, payment review, Explore moderation, job/queue monitoring, reports, audit history and CMS authoring/publishing where enabled. Destructive or privileged operations are independently gated by role on the server; hiding a control in the browser is not authorization.

Support ticket persistence remains in the database layer. Telegram notifications were removed; no transport fallback is used where a web-delivered notification flow is not implemented.

Administrative mutations are audited and should be performed through the API. Do not edit ledger, payment, job or ownership rows directly in SQLite to force a desired state. Preserve audit history and business records when making operational corrections.
