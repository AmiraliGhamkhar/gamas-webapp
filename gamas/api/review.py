"""Review: a Study Pack view over the pack's own questions.

Questions are read through the pack that owns them, grouped by it and titled
with the pack's own title. Questions whose source predates Study Packs are
returned as explicit legacy groups instead of being attached to a pack they
never belonged to.
"""

from __future__ import annotations

from typing import Any

from ..db import Database
from ..http_utils import _paging
from .context import RequestContext
from .http import safe_int64
from .router import route

_INVALID = "invalid payload"


def review_groups(ctx: RequestContext) -> Any:
    limit, offset = _paging(ctx.params)
    user_id = ctx.user_id

    async def _groups(db: Database) -> dict[str, Any]:
        groups, total = await db.review.review_groups(user_id, limit=limit, offset=offset)
        return {"groups": groups, "limit": limit, "offset": offset, "total": total}

    return ctx.json("200 OK", ctx.run(_groups))


def _question_filter(params: dict[str, str]) -> tuple[int | None, int | None]:
    """``(pack_id, legacy_item_id)`` from the query; ``ValueError`` when invalid."""
    pack_id: int | None = None
    legacy_item_id: int | None = None
    if params.get("pack_id"):
        pack_id = int(params["pack_id"])
    group_key = str(params.get("group_key") or "")
    if group_key.startswith("pack:"):
        pack_id = int(group_key[len("pack:"):])
    elif group_key.startswith("legacy:"):
        legacy_item_id = int(group_key[len("legacy:"):])
    elif group_key:
        raise ValueError("unknown group")
    return pack_id, legacy_item_id


def review_questions(ctx: RequestContext) -> Any:
    params = ctx.params
    limit, offset = _paging(params)
    try:
        pack_id, legacy_item_id = _question_filter(params)
    except ValueError:
        return ctx.error("400 Bad Request", "invalid group")
    user_id = ctx.user_id

    async def _questions(db: Database) -> dict[str, Any]:
        questions, total = await db.review.review_questions(
            user_id,
            pack_id=pack_id,
            legacy_item_id=legacy_item_id,
            limit=limit,
            offset=offset,
        )
        return {"questions": questions, "limit": limit, "offset": offset, "total": total}

    return ctx.json("200 OK", ctx.run(_questions))


def review_question(ctx: RequestContext) -> Any:
    qid = safe_int64(ctx.group(1))
    if qid is None:
        return ctx.not_found()
    user_id = ctx.user_id
    res = ctx.run(lambda db: db.review.review_question(user_id, qid))
    if res is None:
        return ctx.not_found()
    return ctx.json("200 OK", {"question": res})


def review_answer(ctx: RequestContext) -> Any:
    body = ctx.body
    raw_qid = body.get("question_id")
    raw_chosen = body.get("chosen_index")
    if not isinstance(raw_qid, int) or not isinstance(raw_chosen, int):
        return ctx.error("400 Bad Request", _INVALID)
    if isinstance(raw_qid, bool) or isinstance(raw_chosen, bool) or not 0 <= raw_chosen <= 3:
        return ctx.error("400 Bad Request", _INVALID)
    user_id = ctx.user_id
    answer_qid: int = raw_qid
    answer_choice: int = raw_chosen
    res = ctx.run(lambda db: db.review.review_answer(user_id, answer_qid, answer_choice))
    if res is None:
        return ctx.not_found()
    return ctx.json("200 OK", res)


def review_share(ctx: RequestContext) -> Any:
    raw_qid = ctx.body.get("question_id")
    if not isinstance(raw_qid, int) or isinstance(raw_qid, bool):
        return ctx.error("400 Bad Request", _INVALID)
    user_id = ctx.user_id
    share_qid: int = raw_qid
    res = ctx.run(lambda db: db.review.review_share(user_id, share_qid))
    if res is None:
        return ctx.not_found()
    return ctx.json("200 OK" if res.get("already_shared") else "201 Created", res)


ROUTES = (
    route("GET", "/api/v1/review/groups", review_groups),
    route("GET", "/api/v1/review/questions", review_questions),
    route("GET", r"^/api/v1/review/questions/(\d+)$", review_question),
    route("POST", "/api/v1/review/answers", review_answer),
    route("POST", "/api/v1/review/share", review_share),
)
