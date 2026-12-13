"""Administrative API mount: every ``/api/v1/admin/*`` path goes to :mod:`gamas.web_admin`.

The router has already enforced the session and CSRF gates when this runs;
:func:`gamas.web_admin.handle` resolves the caller's role first and answers
``403`` for non-admins before any handler runs (``404`` for an unknown path
only once the caller is an admin) — React hiding a button is never
authorization. ``web_admin`` keeps its own permission-aware route table.
"""

from __future__ import annotations

from typing import Any

from .context import RequestContext, with_db
from .router import route


def admin_dispatch(ctx: RequestContext) -> Any:
    from .. import web_admin  # noqa: PLC0415 - keeps web_admin off the import path of the API package

    return web_admin.handle(
        ctx.environ,
        ctx.start_response,
        ctx.cfg,
        ctx.method,
        ctx.path,
        int(ctx.user_id),
        with_db=with_db,
    )


ROUTES = (
    route("*", r"^/api/v1/admin/[\s\S]*$", admin_dispatch),
)
