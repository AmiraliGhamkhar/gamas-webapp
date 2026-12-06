# Permission model & capability map

This document is the authoritative list of **who may do what** in the
administrative surface (dashboard + blog CMS), which server module enforces
it, and where the tests prove it. Hiding a control in the UI is never
authorization: every capability below is re-checked on the server for each
request.

## Roles

Roles live in one column: `internal_users.role` (migration 051:
`CHECK (role IN ('user','admin','super_admin'))`, existing rows backfilled to
`admin`). The legacy `internal_users.is_admin` column is no longer written.

| Role | Rank | How it is obtained |
| --- | --- | --- |
| `user` | 0 | Every account by default. |
| `admin` | 1 | A super admin changes the role through `PUT /api/v1/admin/users/{id}/role`. |
| `super_admin` | 2 | (a) the account's ownership key (`user_id`) is listed in `ADMIN_IDS` (web accounts use their negative synthetic id), or (b) a super admin attempts — and is refused; assignment is server-side only. |

**Effective role** = `max(DB role, ADMIN_IDS membership → super_admin)`, so
listing an id in `ADMIN_IDS` grants the strongest role and existing operators
keep every permission they had before this feature existed.
`gamas_bot/web_rbac.py` computes it (`effective_role`), and every
`/api/v1/admin/*` request runs `enforce_admin_role` **before** any handler —
for unmatched paths too — so an unauthorized caller always gets
`403 {"error": "forbidden"}` and never a route-existence oracle.

The session payload exposes `role` (and `admin: role != "user"`) so the UI can
render the right controls. The miniapp mirrors this in `useAuth()`; the mirror
is cosmetic.

## Capability map

Legend: ✓ allowed, ✗ refused (`403`), — not applicable.

| Capability | user | admin | super_admin | Server enforcement |
| --- | --- | --- | --- | --- |
| View dashboard sections (overview, users, jobs, payments, credits, reports, status, audit, blog) | ✗ | ✓ | ✓ | `require_admin` gate on `/api/v1/admin/*` |
| Search / inspect users, their payments, credit events, audit trail | ✗ | ✓ | ✓ | `admin.users` |
| Ban / unban a user | ✗ | ✓ | ✓ | `admin.users.ban` |
| Change a user's role (incl. granting `admin`) | ✗ | ✗ | ✓ | `admin.users.role` + super-only + invariants |
| Grant credit (`POST /admin/credits/grant`) | ✗ | ✗ | ✓ | `admin.credits.grant` |
| List / create / edit articles, drafts, previews | ✗ | ✓ | ✓ | `admin.blog.write` |
| Publish / unpublish / archive / restore an article | ✗ | ✓ | ✓ | `admin.blog.publish` |
| **Delete** an article | ✗ | ✗ | ✓ | `admin.blog.delete` (super-only) |
| Rename blog categories | ✗ | ✓ | ✓ | `admin.blog.write` |
| Moderate explore questions (approve / reject) | ✗ | ✓ | ✓ | `admin.explore.moderate` + per-question status guards |
| Approve / deny a payment | ✗ | ✗ | ✓ | `payments.approve` (`admin.payments.approve`) |
| Read `GET /api/v1/admin/*` | ✗ | ✓ | ✓ | `admin.*.read` |
| Write `POST/PUT/PATCH/DELETE` admin routes | ✗ | ✓ | ✓ | CSRF + the capability above |

Permission constants and their role thresholds live in
`gamas_bot/web_rbac.py::PERMISSIONS`. Refusals always occur **before** the
handler, so no code path can read or mutate state for a caller who lacks the
capability.

## Anti-escalation & integrity rules

All of these are server-side invariants, tested in `tests/test_web_admin.py`
and `tests/test_blog_cms.py`:

1. **No self-escalation path exists.** Only a super admin can change roles, and
   nobody can assign `super_admin` — the caller is already one (or comes from
   `ADMIN_IDS`). A super admin cannot demote themselves either.
2. **The last super admin cannot be demoted** (transaction-guarded
   `AdminStateError` → `409`).
3. **Roles outside the table cannot be written** (`400`), and unknown user ids
   are `404` — no oracle, no phantom rows.
4. **Cross-user manipulation** is impossible on authenticated routes: user id
   comes from the credential (`require_user_id`), never from the payload.
5. **Credit and payment changes** require the super-admin capabilities above
   and are written in the same transaction as their ledger rows; `grant`
   creates the lot, the ledger credit and the audit event atomically.
6. **Audit rows are append-only**: `internal_users_audit_events` has no UPDATE
   path anywhere in the application, `subject_user`/`detail` are captured at
   write time, and financial events reference the audit id.
7. **Blog slugs are globally unique** (partial index + `UNIQUE` re-check inside
   the write transaction), so a publish/delete never affects an article the
   caller did not address.
8. **DELETE is existence-blind for non-super admins**: the super-only check
   runs before the 404, so `403` never confirms whether an id exists.

## What the UI does with this

`miniapp/src/pages/admin/AdminLayout.tsx` renders the section list and gates
entry with `RequireAuth adminOnly`; individual screens additionally:

- show the role selector only when `role === "super_admin"` (`AdminUsersPage`);
- show the credit-grant form only for super admins (`AdminCreditsPage`);
- show article Delete only for super admins (`AdminBlogListPage`);
- show payment Approve/Deny only for super admins (`AdminPaymentsPage`).

If any of these guards were bypassed (crafted request, stolen CSRF token, a
bug), the server would still answer `403` — the tests simulate exactly that.

## Audit trail

Every administrative mutation writes one row to
`internal_users_audit_events` (append-only, `ON DELETE RESTRICT` on the admin
and subject foreign keys):

| Action | Written by |
| --- | --- |
| `article_create`, `article_update`, `article_publish`, `article_unpublish`, `article_archive`, `article_restore`, `article_delete`, `blog_category_rename` | blog CMS (`db_blog.py`) |
| `credit_grant` | credit grant (subject user id + seconds in `detail`) |
| `payment_approve`, `payment_deny` | payment review (linked to `admin_financial_events.id`) |
| `role_change`, `user_ban`, `user_unban` | user administration |
| `explore_moderate` | explore moderation (`question_id=…`, `rejections=N`) |

`GET /api/v1/admin/audit?limit=&offset=` exposes the feed (admin-scoped, newest
first). Financial entries written by the payment ledger carry a NULL
`admin_id` when no session admin is in scope and are cross-referenced by
`admin_financial_events.audit_id`.

## Migration

`migrations/v3/051_rbac_and_blog_cms.sql` (single transaction):

- adds and backfills `internal_users.role`;
- rebuilds `blog_articles` with the CMS columns (`author_user_id`,
  `body_format`, `archived`, `published_at`, unique `slug`, check constraints);
- creates `internal_users_audit_events` and `admin_financial_events`;
- adds the `slug` unique index and the audit FKs.

`tests/test_migration_schema.py::test_m000_upgrades_from_latest` proves the
file is idempotent and self-contained for a fresh and a pre-existing database.
