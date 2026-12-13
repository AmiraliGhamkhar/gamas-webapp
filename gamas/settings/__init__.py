"""Per-domain settings objects for the Gamas process configuration.

``gamas.config`` remains the import path every caller uses; this package holds
the implementation. Each domain (storage, limits, payments, notes, ...) owns a
frozen dataclass with one ``from_env`` parser, and
:class:`gamas.config.Settings` composes them while keeping every historical
flat attribute (``settings.db_path``, ``settings.note_concurrency``, ...)
working.

Behaviour is unchanged from the single-``from_env`` version: the same
environment variable names, parsing rules, defaults, clamps, evaluation order
and warning lines. The characterization tests in
``tests/test_settings_characterization.py`` pin that contract.

Layout:

===========================  ==================================================
``primitives.py``            the only readers of ``os.environ``; ``PROJECT_DIR``
``constants.py``             shipped defaults, model ids, provider policy
``resolvers.py``             one raw string -> one validated enum value
``providers.py``             note-provider routing, URL healing, ``NoteRoute``
``views.py``                 ``from_settings`` copier shared by the domains
``domains.py``               ``DOMAINS``/``ALIASES`` and the ``settings.<x>`` views
``auth|storage|limits|...``  one dataclass + ``from_env`` per domain
===========================  ==================================================

:mod:`gamas.config` re-exports every public name defined here.
"""

from __future__ import annotations

from .constants import DEFAULT_NOTE_PROVIDERS
from .domains import ALIASES, DOMAINS, DomainViews
from .primitives import PROJECT_DIR, WEB_ENV, WORKER_ENV, EnvMode, Primitives
from .views import DomainFieldsMixin

__all__ = [
    "ALIASES",
    "DOMAINS",
    "DEFAULT_NOTE_PROVIDERS",
    "DomainFieldsMixin",
    "DomainViews",
    "EnvMode",
    "PROJECT_DIR",
    "Primitives",
    "WEB_ENV",
    "WORKER_ENV",
]
