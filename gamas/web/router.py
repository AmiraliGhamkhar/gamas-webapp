"""A small declarative router for the WSGI surface.

The router maps exact paths (with literal ``/`` separated segments and simple
``{param}`` segments) or literal prefixes to a single handler. Route
registration order is significant: the first match wins, which mirrors the
historic if/elif chain exactly. The router knows nothing about auth or the
database — it owns only the path→handler mapping.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable
from typing import Any

Handler = Callable[[Any, Any, Callable], Any]
"""``(ctx, deps, start_response) -> response | None``. ``None`` falls through."""

_SEGMENT_PARAM_RE = re.compile(r"^\{([A-Za-z_][A-Za-z0-9_]*)\}$")


@dataclasses.dataclass(frozen=True)
class Route:
    methods: tuple[str, ...]
    pattern: str
    handler: Handler
    constraints: dict[str, "re.Pattern[str]"]
    name: str = ""

    def matches(self, method: str, path: str) -> dict[str, str] | None:
        if method not in self.methods:
            return None
        pattern_parts = self.pattern.split("/")
        path_parts = path.split("/")
        if len(pattern_parts) != len(path_parts):
            return None
        params: dict[str, str] = {}
        for pattern_part, path_part in zip(pattern_parts, path_parts, strict=True):
            param = _SEGMENT_PARAM_RE.fullmatch(pattern_part)
            if param is None:
                if pattern_part != path_part:
                    return None
                continue
            name = param.group(1)
            regex = self.constraints.get(name)
            if regex is not None and regex.fullmatch(path_part) is None:
                return None
            params[name] = path_part
        return params


@dataclasses.dataclass(frozen=True)
class PrefixRoute:
    methods: tuple[str, ...]
    prefix: str
    handler: Handler
    name: str = ""

    def matches(self, method: str, path: str) -> dict[str, str] | None:
        if method not in self.methods:
            return None
        if not path.startswith(self.prefix):
            return None
        return {"sub": path[len(self.prefix):]}


class Router:
    """Ordered route list; the first matching route wins."""

    def __init__(self) -> None:
        self._routes: list[Route | PrefixRoute] = []

    def add(
        self,
        methods: tuple[str, ...] | str,
        pattern: str,
        handler: Handler,
        *,
        name: str = "",
        constraints: dict[str, str] | None = None,
    ) -> None:
        method_tuple = (methods,) if isinstance(methods, str) else tuple(methods)
        compiled = {param: re.compile(regex) for param, regex in (constraints or {}).items()}
        self._routes.append(Route(method_tuple, pattern, handler, compiled, name))

    def add_prefix(
        self,
        methods: tuple[str, ...] | str,
        prefix: str,
        handler: Handler,
        *,
        name: str = "",
    ) -> None:
        method_tuple = (methods,) if isinstance(methods, str) else tuple(methods)
        self._routes.append(PrefixRoute(method_tuple, prefix, handler, name))

    def route_count(self) -> int:
        return len(self._routes)

    def match(self, ctx: Any, deps: Any, start_response: Callable) -> Any:
        for route in self._routes:
            params = route.matches(ctx.method, ctx.path)
            if params is None:
                continue
            dressed = dataclasses.replace(ctx, params=params)
            response = route.handler(dressed, deps, start_response)
            if response is not None:
                return response
        return None
