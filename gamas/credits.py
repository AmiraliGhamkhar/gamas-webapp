"""The credit («اعتبار») unit: the one definition every surface uses.

The ledger, holds and payment snapshots keep storing **integer seconds**
exactly as before; nothing on disk is renamed or rewritten. Users never see a
second, minute, hour or Toman amount for a balance or an operation: they see
round credits. This module is the only place that converts between the two.

* One credit is exactly :data:`SECONDS_PER_CREDIT` (6) ledger seconds. Existing
  balances therefore convert at the same fixed rate with no data migration
  (1 hour = 600 credits, the old 600-second booklet = 100 credits).
* Every tariff is defined here in credits and is a whole number of credits, so
  the seconds the ledger reserves are always an exact multiple of the unit.
* :func:`seconds_to_credits` (balances, grants) rounds **down**: a balance is
  never shown higher than what it can actually pay for. A legacy remainder of
  fewer than six seconds stays in the ledger and still counts toward
  affordability; it is simply not displayed.
* :func:`seconds_to_credits_ceil` (amounts *required* or *charged*) rounds
  **up**: a user is never told an operation costs less than it does. Because
  tariffs are whole credits the two agree on every current price.
"""

from __future__ import annotations

from fractions import Fraction

from .textnorm import to_persian_digits

#: The fixed internal rate. Changing it revalues every balance; do not.
SECONDS_PER_CREDIT = 6

# ---------------------------------------------------------------------------
# Tariffs (credits). Server-side only; nothing in a request body can lower them.
# ---------------------------------------------------------------------------

#: One booklet generation (any input; audio/video, documents, text, decks).
BOOKLET_GENERATION_CREDITS = 100
#: One generated review question (reserved per requested, settled per accepted).
QUESTION_GENERATION_CREDITS = 5
#: Exporting an (edited) booklet to PDF/DOCX/... is free.
EXPORT_CREDITS = 0
#: The one lifetime free grant (unchanged value: 3 600 s).
FREE_GRANT_CREDITS = 600

# ---------------------------------------------------------------------------
# Plans are credit packs. Toman prices are owner-configured (see billing.py).
# ---------------------------------------------------------------------------

PACK_SMALL_CREDITS = 1_000
PACK_LARGE_CREDITS = 10_000


def credits_to_seconds(credits: int | None) -> int:
    """Exact ledger seconds for a whole number of credits (never negative)."""
    if credits is None or isinstance(credits, bool):
        return 0
    return max(0, int(credits)) * SECONDS_PER_CREDIT


def _fraction(value: object) -> Fraction | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    try:
        result = Fraction(value) if isinstance(value, int) else Fraction(str(value))
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return result if result > 0 else None


def seconds_to_credits(seconds: int | float | None) -> int:
    """Credits a ledger amount is worth, rounded **down** (balances, grants)."""
    value = _fraction(seconds)
    if value is None:
        return 0
    return int(value.numerator // (value.denominator * SECONDS_PER_CREDIT))


def seconds_to_credits_ceil(seconds: int | float | None) -> int:
    """Credits an amount costs, rounded **up** (prices, required amounts)."""
    value = _fraction(seconds)
    if value is None:
        return 0
    denominator = value.denominator * SECONDS_PER_CREDIT
    return int(-(-value.numerator // denominator))


def signed_seconds_to_credits(seconds: int | None) -> int:
    """A ledger movement in credits: additions floor, deductions ceil in magnitude.

    Neither direction ever overstates what the user gained or understates what
    they spent.
    """
    if seconds is None:
        return 0
    value = int(seconds)
    if value >= 0:
        return seconds_to_credits(value)
    return -seconds_to_credits_ceil(-value)


def booklet_price_seconds() -> int:
    """Ledger seconds reserved for one booklet generation."""
    return credits_to_seconds(BOOKLET_GENERATION_CREDITS)


def question_price_seconds(total_questions: int) -> int:
    """Ledger seconds reserved for ``total_questions`` generated questions."""
    return credits_to_seconds(max(0, int(total_questions)) * QUESTION_GENERATION_CREDITS)


def format_credits_number(credits: int | None) -> str:
    """«۱٬۰۰۰»: grouped Persian digits without the unit word."""
    if credits is None:
        return "نامشخص"
    total = max(0, int(credits))
    return to_persian_digits(f"{total:,}".replace(",", "٬"))


def format_credits(credits: int | None) -> str:
    """«۱٬۰۰۰ اعتبار». ``None`` renders «نامشخص», never a fake zero."""
    if credits is None:
        return "نامشخص"
    return f"{format_credits_number(credits)} اعتبار"


def format_seconds_as_credits(seconds: int | float | None) -> str:
    """:func:`format_credits` for a ledger balance in seconds (floored)."""
    if seconds is None:
        return "نامشخص"
    return format_credits(seconds_to_credits(seconds))


__all__ = [
    "BOOKLET_GENERATION_CREDITS",
    "EXPORT_CREDITS",
    "FREE_GRANT_CREDITS",
    "PACK_LARGE_CREDITS",
    "PACK_SMALL_CREDITS",
    "QUESTION_GENERATION_CREDITS",
    "SECONDS_PER_CREDIT",
    "booklet_price_seconds",
    "credits_to_seconds",
    "format_credits",
    "format_credits_number",
    "format_seconds_as_credits",
    "question_price_seconds",
    "seconds_to_credits",
    "seconds_to_credits_ceil",
    "signed_seconds_to_credits",
]
