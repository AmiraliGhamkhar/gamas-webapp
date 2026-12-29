"""Public blog reads — the only unauthenticated content routes.

Drafts and scheduled articles are filtered in the repository itself on both
paths, and a short public Cache-Control lets the PWA service worker retain
recently viewed pages for offline reading.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from gamas.http.wsgi import json_response, paging

from ..deps import AppDependencies
from ..router import Router

_SLUG_RE = re.compile(r"[0-9a-z\u0600-\u06ff]+(?:-[0-9a-z\u0600-\u06ff]+)*")


def _list(ctx: Any, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    params = ctx.query
    limit, offset = paging(params, default=20, maximum=50)
    category = str(params.get("category") or "").strip() or None
    tag = str(params.get("tag") or "").strip() or None
    payload = deps.run_db_read(
        lambda db: db.blog.list_published(
            limit=limit, offset=offset, category=category, tag=tag
        )
    )
    return json_response(
        start_response,
        "200 OK",
        payload,
        method=ctx.method,
        cache_control="public, max-age=60",
    )


def _taxonomy(ctx: Any, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    payload = deps.run_db_read(lambda db: db.blog.taxonomy())
    return json_response(
        start_response,
        "200 OK",
        payload,
        method=ctx.method,
        cache_control="public, max-age=60",
    )


def _slug(ctx: Any, deps: AppDependencies, start_response: Callable) -> list[bytes]:
    slug = ctx.param("sub")
    # Slugs are generated from titles, so Persian letters are legal; anything
    # outside the slug grammar is an honest 404.
    if len(slug) > 160 or _SLUG_RE.fullmatch(slug) is None:
        return json_response(
            start_response, "404 Not Found", {"error": "not found"}, method=ctx.method
        )
    article = deps.run_db_read(lambda db: db.blog.published_by_slug(slug))
    if article is None:
        return json_response(
            start_response, "404 Not Found", {"error": "not found"}, method=ctx.method
        )
    return json_response(
        start_response,
        "200 OK",
        {"article": article},
        method=ctx.method,
        cache_control="public, max-age=60",
    )


def register(router: Router, deps: AppDependencies) -> None:
    router.add(("GET", "HEAD"), "/api/v1/blog", _list, name="blog.list")
    # The taxonomy is an exact route and must be registered before the slug prefix.
    router.add(("GET", "HEAD"), "/api/v1/blog/taxonomy", _taxonomy, name="blog.taxonomy")
    router.add_prefix(("GET", "HEAD"), "/api/v1/blog/", _slug, name="blog.slug")
