"""Public blog reads: the only unauthenticated content routes.

Drafts and scheduled articles are filtered in the repository on every path. A
short public ``Cache-Control`` lets the PWA service worker retain recently
viewed journal pages for offline reading without ever caching private APIs.
"""

from __future__ import annotations

import re
from typing import Any

from .context import RequestContext
from ..http_utils import _paging as paging
from .router import PUBLIC, route

_PUBLIC_CACHE = "public, max-age=60"
#: Slugs are generated from titles, so Persian letters are legal; anything
#: outside the slug grammar is an honest 404.
_SLUG_RE = re.compile(r"[0-9a-z\u0600-\u06ff]+(?:-[0-9a-z\u0600-\u06ff]+)*")


def blog_list(ctx: RequestContext) -> Any:
    params = ctx.params
    limit, offset = paging(params, default=20, maximum=50)
    category = str(params.get("category") or "").strip() or None
    tag = str(params.get("tag") or "").strip() or None
    payload = ctx.run(
        lambda db: db.blog.list_published(
            limit=limit, offset=offset, category=category, tag=tag
        )
    )
    return ctx.json("200 OK", payload, cache_control=_PUBLIC_CACHE)


def blog_taxonomy(ctx: RequestContext) -> Any:
    payload = ctx.run(lambda db: db.blog.taxonomy())
    return ctx.json("200 OK", payload, cache_control=_PUBLIC_CACHE)


def blog_article(ctx: RequestContext) -> Any:
    slug = ctx.group(1)
    if len(slug) > 160 or _SLUG_RE.fullmatch(slug) is None:
        return ctx.not_found()
    article = ctx.run(lambda db: db.blog.published_by_slug(slug))
    if article is None:
        return ctx.not_found()
    return ctx.json("200 OK", {"article": article}, cache_control=_PUBLIC_CACHE)


ROUTES = (
    route("GET HEAD", "/api/v1/blog", blog_list, auth=PUBLIC),
    route("GET HEAD", "/api/v1/blog/taxonomy", blog_taxonomy, auth=PUBLIC),
    # Every /api/v1/blog/* path is a known API path (never the SPA); the
    # handler answers 404 for anything that is not a published slug.
    route("GET HEAD", r"^/api/v1/blog/([\s\S]*)$", blog_article, auth=PUBLIC),
)
