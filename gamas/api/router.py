"""Table-driven request router for the Gamas Web API.

Each :class:`Route` is ``(methods, pattern, auth, handler)``, the same shape as
:data:`gamas.web_admin._ROUTES`. :meth:`Router.dispatch` applies the stages in
the order the API has always answered them, which the route-contract snapshot
(``tests/test_api_route_contract.py``) pins:

1. ``PUBLIC`` routes, matched on method *and* path. A method a public route
   does not declare falls through to the private stages below, which is why
   ``HEAD /api/v1/payments/callback`` and ``POST /api/health`` answer ``401``
   to a signed-out caller.
2. A non-``/api/`` path goes to the fallback (SPA/static serving).
3. An ``/api/`` path no route declares is ``404`` before any credential check.
4. Under the form prefix (``/api/v1/auth/``) only ``POST`` exists (``404``
   otherwise, before authentication); the per-IP budget and the anonymous
   double-submit CSRF pair are checked before the ``AUTH_FORM`` handler.
5. Everything else needs a live session (``401``), and a mutating method
   needs the session-bound CSRF pair (``403``); then ``SESSION`` routes are
   tried in table order and an unmatched method is ``404``.

A handler returns the WSGI body, or ``None`` to let the next route try (the
original dispatcher's fall-through, kept for a couple of quirky paths).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from . import gates
from .context import RequestContext

PUBLIC = "public"
AUTH_FORM = "auth_form"
SESSION = "session"

Handler = Callable[[RequestContext], Any]

#: Characters that make a route path a regular expression instead of a literal.
_REGEX_MARK = "^"


@dataclass(frozen=True)
class Route:
    methods: frozenset[str]
    pattern: re.Pattern[str]
    auth: str
    handler: Handler
    #: The plain path for a literal route (``None`` for a pattern route).
    literal: str | None = None
    #: Which per-IP budget guards an ``AUTH_FORM`` route.
    limiter: str = gates.CREDENTIAL_LIMITER

    def match(self, method: str, path: str) -> re.Match[str] | None:
        if self.methods and method not in self.methods:
            return None
        return self.pattern.fullmatch(path)


def route(
    methods: str,
    path: str,
    handler: Handler,
    *,
    auth: str = SESSION,
    limiter: str = gates.CREDENTIAL_LIMITER,
) -> Route:
    """Declare one route.

    ``methods`` is space-separated (``"GET HEAD"``) or ``"*"`` for any method;
    ``path`` is a literal path, or a regular expression when it starts with
    ``^`` (groups are exposed to the handler as ``ctx.match``).
    """
    method_set = frozenset() if methods.strip() == "*" else frozenset(methods.split())
    if path.startswith(_REGEX_MARK):
        return Route(method_set, re.compile(path), auth, handler, None, limiter)
    return Route(method_set, re.compile(re.escape(path)), auth, handler, path, limiter)


class Router:
    def __init__(
        self,
        routes: Iterable[Route],
        *,
        fallback: Handler,
        form_prefix: str,
    ) -> None:
        self.routes: tuple[Route, ...] = tuple(routes)
        self._fallback = fallback
        self._form_prefix = form_prefix
        self._public = tuple(r for r in self.routes if r.auth == PUBLIC)
        self._forms = tuple(r for r in self.routes if r.auth == AUTH_FORM)
        self._session = tuple(r for r in self.routes if r.auth == SESSION)
        self.literal_paths: frozenset[str] = frozenset(
            r.literal for r in self.routes if r.literal is not None
        )
        patterns: list[re.Pattern[str]] = []
        for r in self.routes:
            if r.literal is None and r.pattern not in patterns:
                patterns.append(r.pattern)
        self.patterns: tuple[re.Pattern[str], ...] = tuple(patterns)

    def is_known(self, path: str) -> bool:
        """True when some route declares ``path`` (for any method)."""
        return path in self.literal_paths or any(p.fullmatch(path) for p in self.patterns)

    def dispatch(self, ctx: RequestContext) -> Any:
        response = self.dispatch_public(ctx)
        if response is not None:
            return response
        if not ctx.path.startswith("/api/"):
            return self._fallback(ctx)
        if not self.is_known(ctx.path):
            return ctx.not_found()
        if ctx.path.startswith(self._form_prefix):
            return self._dispatch_form(ctx)
        denied = gates.require_session(ctx)
        if denied is not None:
            return denied
        response = self.dispatch_session(ctx)
        return response if response is not None else ctx.not_found()

    def dispatch_public(self, ctx: RequestContext) -> Any:
        """Stage 1 only: a ``PUBLIC`` route's response, or ``None``."""
        return self._first(ctx, self._public)

    def dispatch_session(self, ctx: RequestContext) -> Any:
        """Stage 5 only (``ctx.session`` already resolved), or ``None``."""
        return self._first(ctx, self._session)

    @staticmethod
    def _first(ctx: RequestContext, routes: tuple[Route, ...]) -> Any:
        for candidate in routes:
            match = candidate.match(ctx.method, ctx.path)
            if match is None:
                continue
            ctx.match = match
            response = candidate.handler(ctx)
            if response is not None:
                return response
        ctx.match = None
        return None

    def _dispatch_form(self, ctx: RequestContext) -> Any:
        if ctx.method != "POST":
            return ctx.not_found()
        found: Route | None = None
        for candidate in self._forms:
            ctx.match = candidate.match(ctx.method, ctx.path)
            if ctx.match is not None:
                found = candidate
                break
        denied = gates.form_gate(ctx, found.limiter if found else gates.CREDENTIAL_LIMITER)
        if denied is not None:
            return denied
        response = found.handler(ctx) if found is not None else None
        return response if response is not None else ctx.not_found()
