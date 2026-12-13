"""Role-based access control for administrative operations (web and bot ids).

Three roles exist, ordered ``user < admin < super_admin``:

* **user** — an ordinary account. No administrative endpoint is reachable.
* **admin** — every day-to-day management surface: users (ban/unban), jobs,
  payments review, credit events, blog authoring, explore moderation,
  reports, operational status and the audit trail.
* **super_admin** — everything an admin can do plus role management, credit
  grants and article deletion.

Two sources feed :func:`effective_role` and the higher rank always wins:

1. the ``role`` column on ``internal_users`` (migration 051), written only by
   :func:`set_user_role` after the escalation rules below pass;
2. membership of the request's ownership key in ``Settings.admin_ids`` — the
   pre-existing ``ADMIN_IDS`` configuration, preserved so today's
   administrators keep every permission they already have. Configuration is
   treated as ``super_admin`` because those ids could already grant credits,
   ban accounts and review payments through the bot.

Authorization happens on the server for every administrative operation.
Hiding a control in React is convenience, never enforcement.
"""

from __future__ import annotations
from .errors import GamasError

from typing import Any

from .db_core import _rows, iso

ROLE_USER = "user"
ROLE_ADMIN = "admin"
ROLE_SUPER = "super_admin"
ROLES: tuple[str, ...] = (ROLE_USER, ROLE_ADMIN, ROLE_SUPER)

ROLE_RANK: dict[str, int] = {ROLE_USER: 0, ROLE_ADMIN: 1, ROLE_SUPER: 2}

#: Minimum role for each administrative capability. Documented in
#: docs/PERMISSIONS.md; the handler for every endpoint consults this map.
PERMISSIONS: dict[str, str] = {
    "admin.overview": ROLE_ADMIN,
    "admin.users.read": ROLE_ADMIN,
    "admin.users.ban": ROLE_ADMIN,
    "admin.users.role": ROLE_SUPER,
    "admin.jobs.read": ROLE_ADMIN,
    "admin.payments.read": ROLE_ADMIN,
    "admin.payments.review": ROLE_ADMIN,
    "admin.credits.read": ROLE_ADMIN,
    "admin.credits.grant": ROLE_SUPER,
    "admin.blog.read": ROLE_ADMIN,
    "admin.blog.write": ROLE_ADMIN,
    "admin.blog.publish": ROLE_ADMIN,
    "admin.blog.delete": ROLE_SUPER,
    "admin.categories.manage": ROLE_ADMIN,
    "admin.explore.moderate": ROLE_ADMIN,
    "admin.reports.read": ROLE_ADMIN,
    "admin.status.read": ROLE_ADMIN,
    "admin.audit.read": ROLE_ADMIN,
}


class RbacError(GamasError):
    """A stable machine code plus the HTTP status the route should answer."""

    def __init__(self, code: str, status: int = 403) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def normalize_role(value: Any) -> str:
    """Validated role name or :class:`RbacError` (400 ``invalid_role``)."""
    role = str(value or "").strip()
    if role not in ROLES:
        raise RbacError("invalid_role", 400)
    return role


def role_rank(role: str) -> int:
    return ROLE_RANK.get(str(role or ROLE_USER), 0)


def has_role(role: str, minimum: str) -> bool:
    """Whether ``role`` meets the ``minimum`` requirement."""
    return role_rank(role) >= role_rank(minimum)


def permission_denied(permission: str, role: str) -> bool:
    """True when ``role`` may not exercise ``permission``."""
    required = PERMISSIONS.get(permission, ROLE_SUPER)
    return not has_role(role, required)


async def stored_role(db: Any, user_id: int) -> str:
    """The persisted role of one ownership key; ``user`` when absent."""
    rows = await _rows(
        db.read_db,
        "SELECT role FROM internal_users WHERE legacy_user_id = ?",
        (int(user_id),),
    )
    if not rows or rows[0][0] not in ROLES:
        return ROLE_USER
    return str(rows[0][0])


async def effective_role(db: Any, user_id: int, *, admin_ids: Any = ()) -> str:
    """Highest of the stored role and the ``ADMIN_IDS`` configuration.

    This is the single authorization primitive: every administrative handler
    resolves the caller through it and compares against the permission map.
    """
    role = await stored_role(db, user_id)
    if int(user_id) in {int(x) for x in admin_ids}:
        if role_rank(ROLE_SUPER) > role_rank(role):
            return ROLE_SUPER
    return role


async def remaining_super_admins(
    db: Any, *, excluding: int | None, admin_ids: Any
) -> int:
    """Super admins left after removing ``excluding`` (config counted once)."""
    rows = await _rows(
        db.read_db,
        "SELECT legacy_user_id FROM internal_users WHERE role = ?",
        (ROLE_SUPER,),
    )
    stored = {int(row[0]) for row in rows}
    config = {int(x) for x in admin_ids}
    survivors = (stored | config) - ({int(excluding)} if excluding is not None else set())
    return len(survivors)


def role_change_error(
    *,
    actor_id: int,
    actor_role: str,
    target_id: int,
    target_current: str,
    target_new: str,
) -> str | None:
    """Escalation rules for one role change; ``None`` when allowed.

    * only a super admin may change any role (an admin gets ``forbidden``),
    * nobody may change their own role (self-demotion or self-escalation),
    * only valid role names are accepted.

    The last-survivor and configuration-managed checks need the database and
    live in :func:`set_user_role`.
    """
    if not has_role(actor_role, ROLE_SUPER):
        return "forbidden"
    if target_new not in ROLES:
        return "invalid_role"
    if int(actor_id) == int(target_id):
        return "self_role_change"
    return None


async def set_user_role(
    db: Any,
    *,
    target_id: int,
    new_role: str,
    actor_id: int,
    actor_role: str,
    admin_ids: Any = (),
) -> dict[str, Any]:
    """Persist one role change with escalation guards and an audit row.

    Raises :class:`RbacError` with a stable code: ``forbidden``,
    ``invalid_role``, ``self_role_change``, ``last_super_admin`` or
    ``config_managed_role``.
    """
    new_role = normalize_role(new_role)
    current = await stored_role(db, int(target_id))
    rule = role_change_error(
        actor_id=int(actor_id),
        actor_role=actor_role,
        target_id=int(target_id),
        target_current=current,
        target_new=new_role,
    )
    if rule is not None:
        raise RbacError(rule, 403 if rule != "invalid_role" else 400)

    effective_now = await effective_role(db, int(target_id), admin_ids=admin_ids)
    if (
        has_role(effective_now, ROLE_SUPER)
        and role_rank(new_role) < ROLE_RANK[ROLE_SUPER]
        and int(target_id) in {int(x) for x in admin_ids}
    ):
        # ADMIN_IDS owns this account's rank; a DB write cannot demote it.
        raise RbacError("config_managed_role", 403)
    if (
        has_role(effective_now, ROLE_SUPER)
        and role_rank(new_role) < ROLE_RANK[ROLE_SUPER]
        and await remaining_super_admins(db, excluding=int(target_id), admin_ids=admin_ids) < 1
    ):
        raise RbacError("last_super_admin", 403)

    now = iso(db._now())
    async with db._transaction():
        await db.db.execute(
            "INSERT INTO internal_users(legacy_user_id, created_at, role) "
            "VALUES (?, ?, ?) ON CONFLICT(legacy_user_id) DO UPDATE SET role = excluded.role",
            (int(target_id), now, new_role),
        )
        await db.db.execute(
            "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
            "VALUES (?, 'role_change', ?, ?, ?)",
            (int(actor_id), f"{current} -> {new_role}", int(target_id), now),
        )
    return {"user_id": int(target_id), "role": new_role, "previous_role": current}
