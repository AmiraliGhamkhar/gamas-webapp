"""Compatibility shim for :mod:`gamas.booklet.planning`.

Extractive content planning now lives in the booklet package. This module
aliases that module object, so historical imports keep working and
``patch("gamas.note_planning.<name>")`` still patches the same namespace
the planner uses.
"""
from __future__ import annotations

import sys as _sys

from .booklet import planning as _canonical

_sys.modules[__name__] = _canonical
