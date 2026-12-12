"""Explore feed routes: feed, impressions, answers.

Feed ranking, cursor pagination and scoring all live in the recommendation
engine; this module only performs the admission and translation work.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from gamas.explore_recommender import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    recommend_explore_page,
)
from gamas.http.wsgi import json_response

from ..context import RequestContext
from ..deps import AppDependencies
from ..helpers import utc_now_iso
from ..router import Router


def _feed(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    # Cursor-paginated continuous feed. ``limit`` is clamped by the recommender
    # (1..MAX_PAGE_SIZE); ``cursor`` is the opaque token from the previous page.
    params = ctx.query
    try:
        want = int(params.get("limit") or DEFAULT_PAGE_SIZE)
    except (TypeError, ValueError):
        want = DEFAULT_PAGE_SIZE
    limit = max(1, min(MAX_PAGE_SIZE, want))
    cursor_token = str(params.get("cursor") or "")

    async def _payload(db: Any) -> dict[str, Any]:
        page = await recommend_explore_page(
            db, user_id, limit=limit, cursor=cursor_token
        )
        return page.as_payload()

    return json_response(start_response, "200 OK", deps.run_db(_payload))


def _impression(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    body = ctx.body
    impression_qid = body.get("question_id")
    raw_dwell = body.get("dwell_ms")
    # "source_opened" is a real interest signal from the scroll feed: the user
    # expanded the academic citation. It is recorded with a read-level signal so
    # it strengthens the topic affinity without ever awarding points.
    source_opened = bool(body.get("source_opened"))
    if isinstance(raw_dwell, (bool, float)):
        return json_response(start_response, "400 Bad Request", {"error": "invalid payload"})
    try:
        dwell_ms = int(raw_dwell or 0)
    except (TypeError, ValueError):
        return json_response(start_response, "400 Bad Request", {"error": "invalid payload"})
    if isinstance(impression_qid, bool) or not isinstance(impression_qid, int) or dwell_ms < 0:
        return json_response(start_response, "400 Bad Request", {"error": "invalid payload"})
    signal = 2 if dwell_ms > 8000 else (1 if dwell_ms < 3000 else 0)
    if source_opened and signal < 2:
        signal = 2

    recorded = deps.run_db(
        lambda db: db.explore.record_impression(
            user_id,
            impression_qid,
            dwell_ms=dwell_ms,
            signal=signal,
            shown_at=utc_now_iso(),
        )
    )
    if not recorded:
        return json_response(start_response, "404 Not Found", {"error": "not found"})
    return json_response(start_response, "200 OK", {"recorded": True})


def _answer(ctx: RequestContext, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    user_id = int(ctx.session.user_id)
    body = ctx.body
    explore_answer_qid = body.get("question_id")
    chosen = body.get("chosen_index")
    raw_dwell = body.get("dwell_ms")
    if isinstance(raw_dwell, (bool, float)):
        return json_response(start_response, "400 Bad Request", {"error": "invalid payload"})
    try:
        dwell_ms = int(raw_dwell or 0)
    except (TypeError, ValueError):
        return json_response(start_response, "400 Bad Request", {"error": "invalid payload"})
    if (
        isinstance(explore_answer_qid, bool)
        or not isinstance(explore_answer_qid, int)
        or isinstance(chosen, bool)
        or not isinstance(chosen, int)
        or chosen < 0
        or chosen > 3
    ):
        return json_response(start_response, "400 Bad Request", {"error": "invalid payload"})

    res = deps.run_db(
        lambda db: db.explore.answer_question(
            user_id,
            explore_answer_qid,
            chosen,
            dwell_ms,
            shown_at=utc_now_iso(),
        )
    )
    if res is None:
        return json_response(start_response, "404 Not Found", {"error": "not found"})
    return json_response(start_response, "200 OK", res)


def register(router: Router, deps: AppDependencies) -> None:
    router.add("GET", "/api/v1/explore/feed", _feed, name="explore.feed")
    router.add(
        "POST",
        "/api/v1/explore/impressions",
        _impression,
        name="explore.impressions",
    )
    router.add(
        "POST",
        "/api/v1/explore/engagement",
        _impression,
        name="explore.engagement",
    )
    router.add("POST", "/api/v1/explore/answers", _answer, name="explore.answers")
