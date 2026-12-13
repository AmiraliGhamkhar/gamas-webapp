"""Review routes: question session groups, questions, answers, share."""

from __future__ import annotations

from typing import Any, Callable

from gamas.http.wsgi import json_response, paging

from ..context import RequestContext
from ..deps import AppDependencies
from ..errors import error_response
from ..helpers import safe_int64
from ..router import Router


def _groups(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    params = ctx.query
    limit, offset = paging(params)

    async def _payload(db: Any) -> dict[str, Any]:
        groups, total = await db.review.review_groups(
            user_id, limit=limit, offset=offset
        )
        return {"groups": groups, "limit": limit, "offset": offset, "total": total}

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def _questions(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    params = ctx.query
    limit, offset = paging(params)
    review_pack_id: int | None = None
    review_legacy_item_id: int | None = None
    try:
        if params.get("pack_id"):
            review_pack_id = int(params["pack_id"])
        group_key = str(params.get("group_key") or "")
        if group_key.startswith("pack:"):
            review_pack_id = int(group_key[len("pack:"):])
        elif group_key.startswith("legacy:"):
            review_legacy_item_id = int(group_key[len("legacy:"):])
        elif group_key:
            raise ValueError("unknown group")
    except ValueError as exc:
        return error_response("review.questions", exc, start_response)

    async def _payload(db: Any) -> dict[str, Any]:
        questions, total = await db.review.review_questions(
            user_id,
            pack_id=review_pack_id,
            legacy_item_id=review_legacy_item_id,
            limit=limit,
            offset=offset,
        )
        return {
            "questions": questions,
            "limit": limit,
            "offset": offset,
            "total": total,
        }

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def _question(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    qid = safe_int64(ctx.param("question_id"))
    if qid is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})

    res = deps.run_db(lambda db: db.review.review_question(user_id, qid))
    if res is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})
    return json_response(start_response, "200 OK", {"question": res})


def _answer(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    body = ctx.body
    raw_qid = body.get("question_id")
    raw_chosen = body.get("chosen_index")
    if not isinstance(raw_qid, int) or not isinstance(raw_chosen, int):
        return json_response(start_response, "400 Bad Request", {"error": "invalid payload"})
    answer_qid: int = raw_qid
    answer_choice: int = raw_chosen
    if (
        isinstance(raw_qid, bool)
        or isinstance(raw_chosen, bool)
        or not 0 <= answer_choice <= 3
    ):
        return json_response(start_response, "400 Bad Request", {"error": "invalid payload"})

    res = deps.run_db(lambda db: db.review.review_answer(user_id, answer_qid, answer_choice))
    if res is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})
    return json_response(start_response, "200 OK", res)


def _share(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    body = ctx.body
    raw_share_qid = body.get("question_id")
    if not isinstance(raw_share_qid, int) or isinstance(raw_share_qid, bool):
        return json_response(start_response, "400 Bad Request", {"error": "invalid payload"})
    share_qid: int = raw_share_qid

    res = deps.run_db(lambda db: db.review.review_share(user_id, share_qid))
    if res is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})
    return json_response(
        start_response,
        "200 OK" if res.get("already_shared") else "201 Created",
        res,
    )


def register(router: Router, deps: AppDependencies) -> None:
    router.add("GET", "/api/v1/review/groups", _groups, name="review.groups")
    router.add("GET", "/api/v1/review/questions", _questions, name="review.questions")
    router.add(
        "GET",
        "/api/v1/review/questions/{question_id}",
        _question,
        name="review.question",
        constraints={"question_id": r"\d+"},
    )
    router.add("POST", "/api/v1/review/answers", _answer, name="review.answer")
    router.add("POST", "/api/v1/review/share", _share, name="review.share")
