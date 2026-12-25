"""Backend-neutral names for driver exceptions and rows.

Code outside the db layer catches these names instead of ``sqlite3.*`` so the
driver can change without touching every ``except`` clause. Today they are
plain aliases of the :mod:`sqlite3` classes, so ``isinstance`` checks and
``except`` clauses behave exactly as before.
"""

from __future__ import annotations

import sqlite3

#: Base class of every driver error (``sqlite3.Error``).
DatabaseError = sqlite3.Error
#: Lock/busy contention, missing tables, disk I/O and similar runtime failures.
OperationalError = sqlite3.OperationalError
#: Constraint violations (unique, foreign key, check, not null).
IntegrityError = sqlite3.IntegrityError
#: Row type produced by the configured row factory (index and name access).
Row = sqlite3.Row


def is_transient_lock(exc: BaseException) -> bool:
    """True when *exc* is transient lock/busy contention worth retrying."""
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


__all__ = [
    "DatabaseError",
    "IntegrityError",
    "OperationalError",
    "Row",
    "is_transient_lock",
]
