"""Unified base class for every Gamas domain exception.

Phase 7 Part B: all domain exceptions derive from :class:`GamasError`
without renaming or moving, so ``except`` clauses, pickling (``__module__``
stays where the class was defined), retry classification and the stdlib
roots each class already had (``ValueError``, ``RuntimeError``,
``LookupError``) keep working unchanged. Code that wants to catch "any
Gamas error" can now say ``except GamasError``.
"""

from __future__ import annotations


class GamasError(Exception):
    """Base class for all Gamas domain errors.

    Domain roots compose with it as ``class X(GamasError, ValueError)``
    (etc.) so the class remains a ``ValueError``/``RuntimeError`` for
    pre-existing ``except`` clauses while also being a ``GamasError``.
    """
