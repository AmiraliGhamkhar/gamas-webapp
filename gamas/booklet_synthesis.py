"""Compatibility shim for :mod:`gamas.booklet.synthesis`.

The bounded, edit-only editorial synthesis pass now lives in the booklet
package. This module aliases that module object, so historical imports and the
``gamas.booklet_synthesis`` logger name keep working unchanged.
"""
from __future__ import annotations

import sys as _sys

from .booklet import synthesis as _canonical

_sys.modules[__name__] = _canonical
