"""Route modules for the web surface.

Each module exposes ``register(router, deps)`` and wires the path(s) it owns
into the router. Registration order of the modules in :mod:`gamas.web.app` is
significant (first match wins) and preserves the historic if/elif ordering.
"""

from __future__ import annotations

__all__: list[str] = []
