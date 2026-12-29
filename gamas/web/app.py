"""The composition root: an ordered router pipeline over the domain routes.

This module owns the *order of security-relevant checks* — health/blog/plans/
callback, known-path gate, auth dispatch, session gate, CSRF gate, admin
dispatch, domain routes — and nothing else. Each step is a small function call
so the ordering stays explicit, reviewable, and byte-identical to the historic
if/elif chain.

The public API is preserved by ``gamas.webapp_api.make_wsgi_app``, which is
the only entry point the deployment and the test suite use.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, cast

from gamas import web_admin
from gamas.http.wsgi import json_response

from .context import RequestContext
from .deps import AppDependencies
from .middleware import (
    csrf_check,
    mutating_method,
    resolve_private_session,
    unknown_api_response,
)
from .paths import known_api_path
from .router import Router
from .routes import (
    account,
    auth,
    blog,
    callback,
    editor,
    explore,
    health,
    jobs,
    library,
    media,
    payments,
    plans,
    review,
    rewards,
)
from .spa import serve_spa

logger = logging.getLogger(__name__)


def build_app(deps: AppDependencies) -> Callable[[dict[str, Any], Callable], list[bytes]]:
    """Assemble the ordered middleware stack around the domain routers."""
    public_router = Router()
    auth_router = Router()
    private_router = Router()

    # Public routes first: they never see a session. Registration order is
    # significant (first match wins) and preserves the historic if/elif order.
    health.register(public_router, deps)
    blog.register(public_router, deps)
    plans.register(public_router, deps)
    callback.register(public_router, deps)

    # Auth endpoints: public, but behind the known-path gate.
    auth.register(auth_router, deps)

    # Authenticated domain routes (account → payments → jobs → library →
    # review → explore → rewards), registered in historic dispatch order.
    account.register(private_router, deps)
    payments.register(private_router, deps)
    jobs.register(private_router, deps)
    library.register(private_router, deps)
    review.register(private_router, deps)
    explore.register(private_router, deps)
    rewards.register(private_router, deps)
    # Server-side media transcription: resumable upload + job admission.
    media.register(private_router, deps)
    # Booklet editor, question generation and edited-booklet export (059).
    editor.register(private_router, deps)

    def app(environ: dict[str, Any], start_response: Callable) -> Any:
        ctx = RequestContext.from_environ(environ)
        path = ctx.path

        public_response = public_router.match(ctx, deps, start_response)
        if public_response is not None:
            return public_response

        if path.startswith("/api/"):
            if not known_api_path(path):
                return unknown_api_response(start_response, ctx.method)
            auth_response = auth_router.match(ctx, deps, start_response)
            if auth_response is not None:
                return auth_response
            return _private_dispatch(ctx, deps, private_router, start_response)

        return serve_spa(ctx, start_response, deps)

    return app


def _private_dispatch(
    ctx: RequestContext,
    deps: AppDependencies,
    private_router: Router,
    start_response: Callable,
) -> list[bytes]:
    """The authenticated pipeline: session, CSRF, admin, domain routers."""
    gate = resolve_private_session(ctx, deps, start_response)
    if gate.session is None:
        return gate.response  # type: ignore[return-value]
    session = gate.session
    ctx = ctx.with_session(session)

    if mutating_method(ctx.method):
        csrf_code = csrf_check(ctx, session)
        if csrf_code:
            return json_response(
                start_response,
                "403 Forbidden",
                {"error": csrf_code},
                method=ctx.method,
            )

    admin_response = web_admin.handle(
        ctx.environ,
        start_response,
        deps.settings,
        ctx.method,
        ctx.path,
        int(session.user_id),
        # Run admin callbacks directly on the broker owner loop (zero per-request
        # asyncio.run event-loop churn), while preserving with_db for legacy callers.
        with_db=lambda _cfg, fn: deps._with_db(fn),
        run_db=deps.run_db,
    )
    if admin_response is not None:
        return admin_response

    response = private_router.match(ctx, deps, start_response)
    if response is not None:
        return cast("list[bytes]", response)

    return json_response(
        start_response, "404 Not Found", {"error": "not found"}, method=ctx.method
    )
