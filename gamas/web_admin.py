"""Administrative JSON API: users, jobs, payments, credits, blog CMS, reports.

Every route under ``/api/v1/admin/`` is dispatched through :func:`handle`,
which resolves the caller's effective role (:mod:`gamas.web_rbac`) before
any handler runs and checks the route's declared permission against the
capability map. Hiding a control in React is never authorization: a non-admin
session reaches this dispatcher and receives ``403`` before its handler can
touch the database.

Sensitive actions (role changes, article lifecycle, credit grants, payment
reviews, moderation) write their audit rows inside the same repository call as
the change, so the trail is attributable to the acting session and cannot be
observed half-applied. The blog half lives in :mod:`gamas.db_blog`; this
module owns HTTP shape, validation and authorization only.
"""

from __future__ import annotations
from .errors import GamasError

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from . import web_rbac
from .credits import SECONDS_PER_CREDIT, credits_to_seconds, seconds_to_credits
from .db import Database
from .db_blog import BlogError
from .db_core import PaymentSnapshotError, _rows
from .db_jobs import DURABLE_JOB_STATUSES
from .http.wsgi import json_response, paging, query_params, read_json_body
from .web.errors import decide

_PREFIX = "/api/v1/admin/"

Handler = Callable[["_Context", Database], Awaitable[tuple[str, "dict[str, Any] | AdminFile"]]]


@dataclass(frozen=True)
class AdminFile:
    """A private binary body (a payment receipt) for an authorized admin.

    It is never cached, never sniffed and rendered inertly: the sandbox CSP
    keeps an image URL opened directly from executing anything.
    """

    body: bytes
    content_type: str
    filename: str


class _RouteError(GamasError):
    """Stable machine code plus HTTP status for handler-level failures."""

    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class _Route:
    method: str
    pattern: re.Pattern[str]
    permission: str
    handler: Handler


@dataclass
class _Context:
    user_id: int
    role: str
    cfg: Any
    body: dict[str, Any]
    params: dict[str, str]
    groups: tuple[str, ...]


def _int(value: Any, code: str = "invalid_payload") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        try:
            value = int(str(value))
        except (TypeError, ValueError):
            raise _RouteError(code) from None
    result = int(value)
    if result < -(1 << 63) or result >= (1 << 63):
        raise _RouteError(code)
    return result


def _period_start(period: Any) -> str | None:
    """ISO start for ``today`` / ``24h`` / ``7d`` / ``30d`` / ``all``."""
    key = str(period or "7d").strip()
    if key in {"all", "*"}:
        return None
    now = datetime.now(timezone.utc)
    if key == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(
            timespec="seconds"
        )
    days = {"24h": 1, "1d": 1, "7d": 7, "30d": 30}.get(key)
    if days is None:
        raise _RouteError("invalid_period")
    return (now - timedelta(days=days)).isoformat(timespec="seconds")


async def _blog_counts(db: Database) -> dict[str, int]:
    rows = await _rows(
        db.read_db, "SELECT status, COUNT(*) FROM blog_articles GROUP BY status"
    )
    counts = {"draft": 0, "published": 0, "archived": 0}
    for row in rows:
        counts[str(row[0])] = int(row[1])
    return counts


async def _actor_display_name(db: Database, user_id: int) -> str:
    rows = await _rows(
        db.read_db,
        "SELECT COALESCE(NULLIF(u.first_name, ''), NULLIF(w.email, '')) "
        "FROM users u LEFT JOIN web_accounts w ON w.user_id = u.telegram_id "
        "WHERE u.telegram_id = ?",
        (int(user_id),),
    )
    return str(rows[0][0] or "") if rows else ""


async def _user_rows(
    db: Database,
    where: str,
    params: tuple[Any, ...],
    limit: int,
    offset: int,
    *,
    admin_ids: Any = (),
) -> list[dict[str, Any]]:
    admin_set = {int(uid) for uid in (admin_ids or ())}
    rows = await _rows(
        db.read_db,
        "SELECT u.telegram_id, u.joined_at, u.last_seen_at, u.banned, "
        "u.is_unlimited, COALESCE(u.username, ''), COALESCE(u.first_name, ''), "
        "COALESCE(u.last_name, ''), COALESCE(w.email, ''), "
        "COALESCE(i.role, 'user'), COALESCE(b.available_seconds, 0) "
        "FROM users u "
        "LEFT JOIN web_accounts w ON w.user_id = u.telegram_id "
        "LEFT JOIN internal_users i ON i.legacy_user_id = u.telegram_id "
        "LEFT JOIN user_balances b ON b.user_id = u.telegram_id "
        f"WHERE {where} "
        "ORDER BY u.joined_at DESC, u.telegram_id DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )
    return [
        {
            "user_id": int(row[0]),
            "joined_at": row[1],
            "last_seen_at": row[2],
            "banned": bool(row[3]),
            "is_unlimited": bool(row[4]),
            "username": str(row[5]),
            "display_name": str(row[6]),
            "last_name": str(row[7]),
            "email": str(row[8]),
            "role": (
                web_rbac.ROLE_SUPER
                if int(row[0]) in admin_set
                else (str(row[9]) if row[9] in web_rbac.ROLES else web_rbac.ROLE_USER)
            ),
            "available_credits": seconds_to_credits(int(row[10] or 0)),
            "available_seconds": int(row[10] or 0),
        }
        for row in rows
    ]


async def _user_total(db: Database, where: str, params: tuple[Any, ...]) -> int:
    rows = await _rows(
        db.read_db,
        "SELECT COUNT(*) FROM users u "
        "LEFT JOIN web_accounts w ON w.user_id = u.telegram_id "
        f"WHERE {where}",
        params,
    )
    return int(rows[0][0]) if rows else 0


def _payment_projection(row: dict[str, Any]) -> dict[str, Any]:
    """Client-safe payment fields; receipt paths and gateway secrets stay."""
    return {
        "payment_id": int(row.get("payment_id") or 0),
        "user_id": int(row.get("user_id") or 0),
        "plan_code": str(row.get("plan_code") or ""),
        "status": str(row.get("status") or ""),
        "payment_channel": str(row.get("payment_channel") or "manual"),
        "purchased_credits": seconds_to_credits(int(row.get("purchased_seconds") or 0)),
        "purchased_seconds": int(row.get("purchased_seconds") or 0),
        "purchased_price": int(row.get("purchased_price") or 0),
        "currency": str(row.get("currency") or ""),
        "created_at": row.get("created_at"),
        "reviewed_at": row.get("reviewed_at"),
        "reviewed_by": row.get("reviewed_by"),
        "review_reason": row.get("review_reason"),
        "expires_at": row.get("expires_at"),
        "gateway_provider": row.get("gateway_provider"),
        "has_receipt": bool(row.get("receipt_path")),
        "credit_ledger_id": row.get("credit_ledger_id"),
        "amount_rial": int(row.get("purchased_price") or 0) * 10,
        "receipt_submitted_at": row.get("receipt_submitted_at"),
        "receipt_reference": row.get("receipt_reference"),
        "receipt_card_last4": row.get("receipt_card_last4"),
        "receipt_paid_at": row.get("receipt_paid_at"),
        "resubmission_of": row.get("resubmission_of"),
    }


# --------------------------------------------------------------------- routes
async def _h_overview(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    period_start = _period_start(ctx.params.get("period", "7d"))
    report = await db.admin_report(period_start=period_start, with_timings=False)
    queue = await db.jobs.queue_stats()
    blog = await _blog_counts(db)
    pending_payments = await db.count_pending_review_payments()
    return "200 OK", {
        "period": report["period"],
        "users": report["users"],
        "processing": {
            key: report["processing"][key]
            for key in (
                "by_status", "by_kind", "delivered", "completed", "partial",
                "undelivered", "terminal", "success_rate",
            )
        },
        "payments": report["payments"],
        "health": report["health"],
        "queue": queue,
        "blog": blog,
        "pending_review_payments": pending_payments,
    }


async def _h_users(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    limit, offset = paging(ctx.params, default=20, maximum=100)
    query = str(ctx.params.get("q") or "").strip()
    if query:
        token = query.lower().lstrip("@")
        escaped = token.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        like = f"%{escaped}%"
        where = (
            "u.telegram_id = ? OR LOWER(COALESCE(u.username, '')) LIKE ? ESCAPE '\\' "
            "OR LOWER(COALESCE(u.first_name, '')) LIKE ? ESCAPE '\\' "
            "OR LOWER(COALESCE(w.email, '')) LIKE ? ESCAPE '\\'"
        )
        try:
            parsed_q = int(query)
            if parsed_q < -(1 << 63) or parsed_q >= (1 << 63):
                params: tuple[Any, ...] = (query, like, like, like)
            else:
                params = (parsed_q, like, like, like)
        except ValueError:
            params = (query, like, like, like)
    else:
        where, params = "1 = 1", ()
    users = await _user_rows(
        db, where, params, limit, offset, admin_ids=ctx.cfg.admin_ids
    )
    total = await _user_total(db, where, params)
    return "200 OK", {"users": users, "limit": limit, "offset": offset, "total": total}


async def _h_user_detail(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    target = _int(ctx.groups[0])
    users = await _user_rows(
        db, "u.telegram_id = ?", (target,), 1, 0, admin_ids=ctx.cfg.admin_ids
    )
    if not users:
        return "404 Not Found", {"error": "not_found"}
    events = await db.financial_events(target, limit=20, offset=0)
    return "200 OK", {"user": users[0], "credit_events": events}


async def _h_user_role(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    target = _int(ctx.groups[0])
    if not await db.user_exists(target):
        return "404 Not Found", {"error": "not_found"}
    raw_role = ctx.body.get("role")
    if not isinstance(raw_role, str):
        raise _RouteError("invalid_role")
    result = await web_rbac.set_user_role(
        db,
        target_id=target,
        new_role=raw_role,
        actor_id=ctx.user_id,
        actor_role=ctx.role,
        admin_ids=ctx.cfg.admin_ids,
    )
    return "200 OK", result


async def _h_user_ban(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    raw_banned = ctx.body.get("banned")
    if not isinstance(raw_banned, bool):
        raise _RouteError("invalid_payload")
    target = _int(ctx.groups[0])
    banned = raw_banned
    if target == int(ctx.user_id):
        raise _RouteError("self_ban", 403)
    users = await _user_rows(db, "u.telegram_id = ?", (target,), 1, 0)
    if not users:
        return "404 Not Found", {"error": "not_found"}
    target_role = await web_rbac.effective_role(
        db, target, admin_ids=ctx.cfg.admin_ids
    )
    # An account may only be banned below the actor's own rank: admins cannot
    # ban admins or supers, and supers cannot lock each other (or the
    # configuration-managed ids) out of the deployment.
    if web_rbac.role_rank(target_role) >= web_rbac.role_rank(ctx.role):
        raise _RouteError("forbidden", 403)
    await db.set_banned(target, banned, admin_id=int(ctx.user_id))
    return "200 OK", {"user_id": target, "banned": banned}


async def _h_jobs(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    limit, offset = paging(ctx.params, default=25, maximum=100)
    where, params = "1 = 1", []
    status = str(ctx.params.get("status") or "").strip()
    if status:
        if status not in DURABLE_JOB_STATUSES:
            raise _RouteError("invalid_status")
        where = "status = ?"
        params.append(status)
    rows = await _rows(
        db.read_db,
        "SELECT job_id, user_id, job_type, source, status, stage, progress, "
        "attempts, max_attempts, error_code, safe_error_message, created_at, "
        "started_at, finished_at FROM jobs "
        f"WHERE {where} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )
    totals = await _rows(
        db.read_db, f"SELECT COUNT(*) FROM jobs WHERE {where}", params
    )
    queue = await db.jobs.queue_stats()
    jobs = [dict(row) for row in rows]
    for job in jobs:
        job["user_id"] = int(job["user_id"])
        job["progress"] = int(job["progress"])
    return "200 OK", {
        "jobs": jobs,
        "limit": limit,
        "offset": offset,
        "total": int(totals[0][0]) if totals else 0,
        "queue": queue,
    }


async def _h_payments(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    limit, offset = paging(ctx.params, default=25, maximum=100)
    status = str(ctx.params.get("status") or "").strip() or None
    rows = await db.all_payments(limit=limit, offset=offset, status=status)
    where, params = ("status = ?", (status,)) if status else ("1 = 1", ())
    totals = await _rows(
        db.read_db, f"SELECT COUNT(*) FROM payments WHERE {where}", params
    )
    return "200 OK", {
        "payments": [_payment_projection(row) for row in rows],
        "limit": limit,
        "offset": offset,
        "total": int(totals[0][0]) if totals else 0,
        "pending_review": await db.count_pending_review_payments(),
    }


async def _h_payment_review(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    payment_id = _int(ctx.groups[0])
    approved = ctx.body.get("approved")
    if not isinstance(approved, bool):
        raise _RouteError("invalid_payload")
    reason = " ".join(str(ctx.body.get("reason") or "").split())
    if not approved and not reason:
        raise _RouteError("invalid_reason")
    order = await db.payment(payment_id)
    if order is None:
        return "404 Not Found", {"error": "not_found"}
    channel = str(order.get("payment_channel") or "manual")
    state = str(order.get("status") or "")
    decision = "approved" if approved else "rejected"
    if channel == "manual" and state == decision:
        # A repeated identical decision (double click, retried request) is a
        # replay: the first review already committed credit and audit once.
        return "200 OK", {"payment_id": payment_id, "status": state, "replayed": True}
    if channel != "manual" or state not in {"pending_review", "pending"} or not order.get("receipt_path"):
        raise _RouteError("invalid_state", 409)
    try:
        reviewed = await db.review_payment(
            payment_id, approved, int(ctx.user_id), reason=reason
        )
    except ValueError:
        raise _RouteError("invalid_reason") from None
    except PaymentSnapshotError:
        raise _RouteError("payment_snapshot_invalid", 409) from None
    if not reviewed:
        raise _RouteError("invalid_state", 409)
    return "200 OK", {
        "payment_id": payment_id,
        "status": "approved" if approved else "rejected",
    }


async def _h_payment_receipt(ctx: _Context, db: Database) -> tuple[str, dict[str, Any] | AdminFile]:
    """The stored receipt image of a manual payment, for reviewers only."""
    from .receipt_files import read_receipt_for_review

    payment_id = _int(ctx.groups[0])
    order = await db.payment(payment_id)
    if order is None or str(order.get("payment_channel") or "manual") != "manual":
        return "404 Not Found", {"error": "not_found"}
    data = await asyncio.to_thread(
        read_receipt_for_review,
        ctx.cfg.receipt_dir,
        order.get("receipt_path"),
        max_bytes=int(ctx.cfg.max_payment_receipt_bytes),
    )
    if data is None:
        return "404 Not Found", {"error": "receipt_not_found"}
    return "200 OK", AdminFile(data, "image/jpeg", f"receipt-{payment_id}.jpg")


async def _h_credit_events(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    limit, offset = paging(ctx.params, default=50, maximum=200)
    where, params = "1 = 1", []
    raw_user = ctx.params.get("user_id")
    if raw_user:
        target = _int(raw_user, "invalid_payload")
        where = "user_id = ?"
        params.append(target)
    events = await db.admin_financial_events(
        where=where, params=tuple(params), limit=limit, offset=offset
    )
    totals = await _rows(
        db.read_db, f"SELECT COUNT(*) FROM financial_events WHERE {where}", params
    )
    return "200 OK", {
        "events": events,
        "limit": limit,
        "offset": offset,
        "total": int(totals[0][0]) if totals else 0,
    }


#: Upper bound of one manual grant: the old one-year-of-seconds ceiling.
MAX_MANUAL_GRANT_CREDITS = (86_400 * 365) // SECONDS_PER_CREDIT


def _grant_seconds(body: dict[str, Any]) -> int:
    """Ledger seconds of a manual grant given in ``credits``.

    The deprecated ``seconds`` field is still accepted from older admin
    clients, but only when it is a whole number of credits.
    """
    if body.get("credits") not in (None, ""):
        credits = _int(body.get("credits"), "invalid_credits")
        if not 1 <= credits <= MAX_MANUAL_GRANT_CREDITS:
            raise _RouteError("invalid_credits")
        return credits_to_seconds(credits)
    seconds = _int(body.get("seconds"), "invalid_credits")
    if not 1 <= seconds <= 86_400 * 365 or seconds % SECONDS_PER_CREDIT:
        raise _RouteError("invalid_credits")
    return seconds


async def _h_credit_grant(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    target = _int(ctx.body.get("user_id"))
    seconds = _grant_seconds(ctx.body)
    note = " ".join(str(ctx.body.get("note") or "").split())
    validity: int | None = None
    if ctx.body.get("validity_days") not in (None, ""):
        validity = _int(ctx.body.get("validity_days"))
    if not note or len(note) > 200:
        raise _RouteError("invalid_note")
    if validity is not None and not 1 <= validity <= 3650:
        raise _RouteError("invalid_validity")
    if not await db.user_exists(target):
        return "404 Not Found", {"error": "not_found"}
    await db.add_credit(
        target, seconds, note=note, validity_days=validity, admin_id=int(ctx.user_id)
    )
    available = int(await db.available_seconds(target))
    return "200 OK", {
        "user_id": target,
        "credits": seconds_to_credits(seconds),
        "available_credits": seconds_to_credits(available),
        "seconds": seconds,
        "available_seconds": available,
    }


# ------------------------------------------------------------------ blog CMS
async def _h_blog_list(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    limit, offset = paging(ctx.params, default=25, maximum=100)
    status = str(ctx.params.get("status") or "").strip() or None
    query = str(ctx.params.get("q") or "").strip() or None
    payload = await db.blog.admin_list(
        status=status, query=query, limit=limit, offset=offset
    )
    return "200 OK", payload


async def _h_blog_create(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    author = await _actor_display_name(db, ctx.user_id)
    article = await db.blog.create(ctx.body, actor_id=int(ctx.user_id), author_name=author)
    return "201 Created", {"article": article}


async def _h_blog_get(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    article = await db.blog.admin_get(_int(ctx.groups[0]))
    if article is None:
        return "404 Not Found", {"error": "not_found"}
    return "200 OK", {"article": article}


async def _h_blog_update(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    article = await db.blog.update(
        _int(ctx.groups[0]), ctx.body, actor_id=int(ctx.user_id)
    )
    if article is None:
        return "404 Not Found", {"error": "not_found"}
    return "200 OK", {"article": article}


#: URL action -> repository publication status.
_STATUS_ACTION = {"publish": "published", "unpublish": "draft", "archive": "archived"}


async def _h_blog_status(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    status = _STATUS_ACTION[str(ctx.groups[1])]
    article = await db.blog.set_status(
        int(ctx.groups[0]), status, actor_id=int(ctx.user_id)
    )
    if article is None:
        return "404 Not Found", {"error": "not_found"}
    return "200 OK", {"article": article}


async def _h_blog_delete(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    deleted = await db.blog.delete(_int(ctx.groups[0]), actor_id=int(ctx.user_id))
    if not deleted:
        return "404 Not Found", {"error": "not_found"}
    return "200 OK", {"deleted": True}


async def _h_categories(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    return "200 OK", {"categories": await db.blog.categories_admin()}


async def _h_category_rename(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    changed = await db.blog.rename_category(
        str(ctx.body.get("from") or ""),
        str(ctx.body.get("to") or ""),
        actor_id=int(ctx.user_id),
    )
    if changed == 0:
        return "404 Not Found", {"error": "not_found"}
    return "200 OK", {"renamed": changed}


# ------------------------------------------------------- explore moderation
async def _h_explore_pending(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    rows = await db.db.execute_fetchall(
        """
        SELECT question_id, topic, difficulty, question_text, options_json,
               correct_index, explanation, status, created_at
        FROM explore_questions
        WHERE status = 'pending'
        ORDER BY question_id ASC LIMIT 50
        """
    )
    items: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        raw_options = item.get("options_json")
        try:
            options = json.loads(raw_options) if isinstance(raw_options, str) else raw_options
        except Exception:  # noqa: BLE001 - a corrupt blob renders as empty
            options = []
        if not isinstance(options, list):
            options = []
        item["options"] = options
        items.append(item)
    return "200 OK", {"items": items}


async def _h_explore_moderate(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    question_id = _int(ctx.body.get("question_id"))
    action = str(ctx.body.get("action") or "").strip()
    if action not in {"approve", "reject"}:
        raise _RouteError("invalid_payload")
    new_status = "approved" if action == "approve" else "rejected"
    async with db._transaction():
        cursor = await db.db.execute(
            "UPDATE explore_questions SET status = ? WHERE question_id = ?",
            (new_status, question_id),
        )
        if cursor.rowcount < 1:
            raise _RouteError("not_found", 404)
        await db.db.execute(
            "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
            "VALUES (?, 'explore_moderate', ?, NULL, ?)",
            (int(ctx.user_id), f"question:{question_id} {new_status}", _utc_now()),
        )
    return "200 OK", {"question_id": question_id, "status": new_status}


# ----------------------------------------------------------- reports/status
async def _h_reports(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    period_start = _period_start(ctx.params.get("period", "7d"))
    report = await db.admin_report(period_start=period_start, with_timings=False)
    engines = await db.admin_stt_engines(period_start=period_start)
    return "200 OK", {"report": report, "engines": engines}


async def _provider_overview(cfg: Any, db: Database) -> dict[str, Any] | None:
    """Credential-free LLM/ASR provider view; ``None`` when unavailable."""
    from .asr.db import AsrRepository
    from .provider_status import provider_overview

    if not hasattr(cfg, "asr_providers"):
        return None
    try:
        asr_health = await AsrRepository(db).all_health()
    except Exception:  # noqa: BLE001 - health is advisory; the view still renders
        asr_health = {}
    return provider_overview(cfg, asr_health)


async def _h_status(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    health = await db.admin_health(with_probe=True, with_schema=True)
    queue = await db.jobs.queue_stats()
    metrics = await db.load_runtime_metrics()
    blog = await _blog_counts(db)
    return "200 OK", {
        "providers": await _provider_overview(ctx.cfg, db),
        "health": health,
        "queue": queue,
        "runtime_metrics": metrics,
        "blog": blog,
        "pending_review_payments": await db.count_pending_review_payments(),
        "schema_version": health.get("schema_version"),
    }


async def _h_audit(ctx: _Context, db: Database) -> tuple[str, dict[str, Any]]:
    limit, offset = paging(ctx.params, default=50, maximum=200)
    entries = await db.recent_audit(limit=limit, offset=offset)
    totals = await _rows(db.read_db, "SELECT COUNT(*) FROM audit")
    return "200 OK", {
        "entries": entries,
        "limit": limit,
        "offset": offset,
        "total": int(totals[0][0]) if totals else 0,
    }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_ROUTES: tuple[_Route, ...] = (
    _Route("GET", re.compile(r"^overview$"), "admin.overview", _h_overview),
    _Route("GET", re.compile(r"^users$"), "admin.users.read", _h_users),
    _Route("GET", re.compile(r"^users/(-?\d+)$"), "admin.users.read", _h_user_detail),
    _Route("POST", re.compile(r"^users/(-?\d+)/role$"), "admin.users.role", _h_user_role),
    _Route("POST", re.compile(r"^users/(-?\d+)/ban$"), "admin.users.ban", _h_user_ban),
    _Route("GET", re.compile(r"^jobs$"), "admin.jobs.read", _h_jobs),
    _Route("GET", re.compile(r"^payments$"), "admin.payments.read", _h_payments),
    _Route(
        "POST",
        re.compile(r"^payments/(\d+)/review$"),
        "admin.payments.review",
        _h_payment_review,
    ),
    _Route(
        "GET",
        re.compile(r"^payments/(\d+)/receipt$"),
        "admin.payments.review",
        _h_payment_receipt,
    ),
    _Route("GET", re.compile(r"^credit-events$"), "admin.credits.read", _h_credit_events),
    _Route("POST", re.compile(r"^credits/grant$"), "admin.credits.grant", _h_credit_grant),
    _Route("GET", re.compile(r"^blog$"), "admin.blog.read", _h_blog_list),
    _Route("POST", re.compile(r"^blog$"), "admin.blog.write", _h_blog_create),
    _Route("GET", re.compile(r"^blog/(\d+)$"), "admin.blog.read", _h_blog_get),
    _Route("PUT", re.compile(r"^blog/(\d+)$"), "admin.blog.write", _h_blog_update),
    _Route(
        "POST",
        re.compile(r"^blog/(\d+)/(publish|unpublish|archive)$"),
        "admin.blog.publish",
        _h_blog_status,
    ),
    _Route("DELETE", re.compile(r"^blog/(\d+)$"), "admin.blog.delete", _h_blog_delete),
    _Route("GET", re.compile(r"^blog/categories$"), "admin.blog.read", _h_categories),
    _Route(
        "POST",
        re.compile(r"^blog/categories/rename$"),
        "admin.categories.manage",
        _h_category_rename,
    ),
    _Route("GET", re.compile(r"^explore/pending$"), "admin.explore.moderate", _h_explore_pending),
    _Route(
        "POST",
        re.compile(r"^explore/moderate$"),
        "admin.explore.moderate",
        _h_explore_moderate,
    ),
    _Route("GET", re.compile(r"^reports$"), "admin.reports.read", _h_reports),
    _Route("GET", re.compile(r"^status$"), "admin.status.read", _h_status),
    _Route("GET", re.compile(r"^audit$"), "admin.audit.read", _h_audit),
)


def handle(
    environ: dict[str, Any],
    start_response: Any,
    cfg: Any,
    method: str,
    path: str,
    user_id: int,
    *,
    with_db: Any,
) -> list[bytes] | None:
    """Dispatch one ``/api/v1/admin/*`` request; ``None`` when not one.

    ``with_db`` is the host app's shared-connection runner. The role is
    resolved first: a non-admin caller receives ``403`` for every path,
    known or unknown, so route probing cannot enumerate the surface.
    """
    if not path.startswith(_PREFIX):
        return None
    sub = path[len(_PREFIX):]
    body = read_json_body(environ) if method in {"POST", "PUT", "PATCH", "DELETE"} else {}
    params = query_params(environ)

    async def _dispatch(db: Database) -> tuple[str, dict[str, Any] | AdminFile]:
        if await db.is_banned(int(user_id)):
            return "403 Forbidden", {"error": "user_banned"}
        role = await web_rbac.effective_role(db, user_id, admin_ids=cfg.admin_ids)
        if not web_rbac.has_role(role, web_rbac.ROLE_ADMIN):
            return "403 Forbidden", {"error": "forbidden"}
        route: _Route | None = None
        groups: tuple[str, ...] = ()
        for candidate in _ROUTES:
            if candidate.method != method:
                continue
            match = candidate.pattern.fullmatch(sub)
            if match:
                route = candidate
                groups = match.groups()
                break
        if route is None:
            return "404 Not Found", {"error": "not found"}
        if web_rbac.permission_denied(route.permission, role):
            return "403 Forbidden", {"error": "forbidden"}
        ctx = _Context(
            user_id=int(user_id),
            role=role,
            cfg=cfg,
            body=body,
            params=params,
            groups=groups,
        )
        try:
            return await route.handler(ctx, db)
        except (_RouteError, BlogError, web_rbac.RbacError) as exc:
            # Status line and payload come from the central web-layer table.
            return decide("admin", exc)

    status, payload = asyncio.run(with_db(cfg, _dispatch))
    if isinstance(payload, AdminFile):
        return _file_response(start_response, status, payload, method=method)
    return json_response(start_response, status, payload, method=method)


def _file_response(
    start_response: Any, status: str, payload: AdminFile, *, method: str
) -> list[bytes]:
    start_response(
        status,
        [
            ("Content-Type", payload.content_type),
            ("Content-Length", str(len(payload.body))),
            ("Cache-Control", "private, no-store"),
            ("Content-Disposition", f'inline; filename="{payload.filename}"'),
            ("Content-Security-Policy", "default-src 'none'; img-src 'self'; sandbox"),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            ("Cross-Origin-Resource-Policy", "same-origin"),
        ],
    )
    return [b"" if method == "HEAD" else payload.body]
