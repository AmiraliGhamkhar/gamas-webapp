"""Canonical credit packs and display helpers.

The user-facing unit is the credit («اعتبار»), defined once in
:mod:`gamas.credits` (one credit = six ledger seconds; the ledger keeps storing
integer seconds). Plans are **credit packs**: the catalogue below states how
many credits each pack grants; its Toman sale price is owner-configured and is
the only Toman amount a user ever sees (on the checkout itself).

The catalogue in this module is the single source of truth used by the database
plan sync, web pricing and wallet flows, and tests, so a pack size cannot
diverge between the promise and the code. An operator configures each pack's
price (and may override its size) through the environment (see
:data:`gamas.config.PLAN_ENV_FIELDS`). A pack without a positive sale price is
not sold. Purchased packs have no time limit: their credits never expire
(``validity_days`` is ``None``), so there is no validity setting to configure. Administrator-managed custom plans live in the same ``plans`` table
and are deliberately outside this catalogue.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .credits import (
    FREE_GRANT_CREDITS,
    PACK_LARGE_CREDITS,
    PACK_SMALL_CREDITS,
    SECONDS_PER_CREDIT,
    credits_to_seconds,
    format_credits,
    format_credits_number,
    format_seconds_as_credits,
    seconds_to_credits,
    seconds_to_credits_ceil,
)
from .textnorm import to_persian_digits

#: Canonical plan codes. ``free_1h`` is the lifetime free grant (code kept for
#: history; it is 600 credits).
FREE_PLAN_CODE = "free_1h"
PACK_1000_CODE = "pack_1000"
PACK_10000_CODE = "pack_10000"

#: Default credits of the lifetime free grant (``FREE_PLAN_CREDITS``).
FREE_PLAN_CREDITS = FREE_GRANT_CREDITS

#: User-facing name of a paid pack, e.g. «بستهٔ ۱٬۰۰۰ اعتباری».
PAID_PLAN_NAME = "بستهٔ {credits} اعتباری"

#: The one free grant; never sold, never renewed.
FREE_PLAN_NAME = "رایگان مادام‌العمر"

SECONDS_PER_HOUR = 3_600


@dataclass(frozen=True, slots=True)
class PlanSpec:
    """One canonical credit pack and its configuration keys.

    ``key`` is the :meth:`gamas.config.Settings.plan_values` prefix (for
    example ``plan_1000``) and ``env`` the environment prefix
    (``PLAN_1000``). Prices default to ``0`` (= not configured, not sold): the
    owner sets them; the code never invents a Toman price.
    """

    code: str
    key: str
    env: str
    credits: int
    original_price_toman: int
    price_toman: int
    sort_order: int


#: The two credit packs, ordered for display. Neither has a validity window:
#: purchased credits never expire.
PAID_PLAN_SPECS: tuple[PlanSpec, ...] = (
    PlanSpec(PACK_1000_CODE, "plan_1000", "PLAN_1000", PACK_SMALL_CREDITS, 0, 0, 1),
    PlanSpec(PACK_10000_CODE, "plan_10000", "PLAN_10000", PACK_LARGE_CREDITS, 0, 0, 2),
)

#: Codes of the canonical, sold credit packs.
PACK_CODES: frozenset[str] = frozenset(spec.code for spec in PAID_PLAN_SPECS)

#: Validity of a purchased pack: ``None`` = no time limit (never expires).
PACK_VALIDITY_DAYS: int | None = None


@dataclass(frozen=True, slots=True)
class Plan:
    code: str
    name: str
    included_credits: int
    price_toman: int
    validity_days: int | None
    sort_order: int
    is_free: bool = False
    original_price_toman: int | None = None
    purchase_available: bool = True

    @property
    def included_seconds(self) -> int:
        """Exact ledger seconds the pack grants."""
        return credits_to_seconds(self.included_credits)


def _resolved(values: Mapping[str, int] | None, key: str, default: int) -> int:
    """Read one integer override, ignoring invalid non-positive values."""
    if not values:
        return default
    try:
        candidate = int(values.get(key, default))
    except (TypeError, ValueError):
        return default
    return candidate if candidate > 0 else default


def plan_catalog(values: Mapping[str, int] | None = None) -> tuple[Plan, ...]:
    """Return the authoritative catalog used by plan sync and the wallet.

    ``values`` accepts the resolved settings mapping (see
    :meth:`gamas.config.Settings.plan_values`). The free grant is present
    for display and account logic but is never synchronized as a purchase plan.
    """
    free_credits = _resolved(values, "free_plan_credits", FREE_PLAN_CREDITS)
    plans: list[Plan] = [
        Plan(
            FREE_PLAN_CODE,
            FREE_PLAN_NAME,
            free_credits,
            0,
            None,
            0,
            is_free=True,
            original_price_toman=None,
            purchase_available=False,
        ),
    ]
    for spec in PAID_PLAN_SPECS:
        credits = _resolved(values, f"{spec.key}_credits", spec.credits)
        original_price = _resolved(
            values, f"{spec.key}_original_price_toman", spec.original_price_toman
        )
        price = _resolved(values, f"{spec.key}_price_toman", spec.price_toman)
        plans.append(
            Plan(
                spec.code,
                PAID_PLAN_NAME.format(credits=format_credits_number(credits)),
                credits,
                price,
                PACK_VALIDITY_DAYS,
                spec.sort_order,
                original_price_toman=original_price if original_price > price > 0 else None,
                purchase_available=price > 0,
            )
        )
    return tuple(plans)


def purchase_validity_days(plan_code: object, snapshot: object) -> int | None:
    """Validity (days) a purchase of ``plan_code`` grants, ``None`` = never expires.

    A canonical credit pack never expires, whatever an older order snapshot
    says; any other plan (an administrator's custom plan) keeps its snapshot.
    """
    if str(plan_code) in PACK_CODES or snapshot in (None, ""):
        return None
    try:
        days = int(snapshot)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None
    return days if days > 0 else None


def plan_row_seconds(credits: object, hours: object) -> int:
    """Ledger seconds of a ``plans`` row: ``credits`` wins, legacy ``hours`` falls back."""
    if credits is not None:
        try:
            value = int(credits)  # type: ignore[call-overload]
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return credits_to_seconds(value)
    try:
        return int(round(float(hours) * SECONDS_PER_HOUR))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def format_duration(seconds: int | float | None) -> str:
    """Format billable time without rounding up or losing integer precision."""
    if seconds is None:
        return "نامشخص"
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours and minutes:
        value = f"{hours} ساعت و {minutes} دقیقه"
    elif hours:
        value = f"{hours} ساعت"
    elif minutes and secs:
        value = f"{minutes} دقیقه و {secs} ثانیه"
    elif minutes:
        value = f"{minutes} دقیقه"
    else:
        value = f"{secs} ثانیه"
    return to_persian_digits(value)


def format_toman(amount: int) -> str:
    grouped = f"{int(amount):,}".replace(",", "٬")
    return f"{to_persian_digits(grouped)} تومان"


def format_plan_price(sale_price: int, original_price: int | None = None) -> str:
    """Render the list price and final sale price without implying a tariff rule."""
    sale = format_toman(sale_price)
    if original_price is not None and original_price > sale_price > 0:
        return (
            f"قیمت اصلی: {format_toman(original_price)} | "
            f"قیمت نهایی: {sale}"
        )
    return f"مبلغ: {sale}"


#: How a non-expiring pack's validity is shown («no time limit»).
NO_TIME_LIMIT_LABEL = "بدون محدودیت زمانی"


def format_validity(days: int | None) -> str:
    """Render a plan's validity the way the plan screens show it."""
    if days is None:
        return NO_TIME_LIMIT_LABEL
    return to_persian_digits(f"{int(days)} روز")


__all__ = [
    "FREE_PLAN_CODE",
    "FREE_PLAN_CREDITS",
    "FREE_PLAN_NAME",
    "NO_TIME_LIMIT_LABEL",
    "PACK_VALIDITY_DAYS",
    "PACK_10000_CODE",
    "PACK_1000_CODE",
    "PACK_CODES",
    "PAID_PLAN_NAME",
    "PAID_PLAN_SPECS",
    "Plan",
    "PlanSpec",
    "SECONDS_PER_CREDIT",
    "SECONDS_PER_HOUR",
    "credits_to_seconds",
    "format_credits",
    "format_credits_number",
    "format_duration",
    "format_plan_price",
    "format_seconds_as_credits",
    "format_toman",
    "format_validity",
    "plan_catalog",
    "plan_row_seconds",
    "purchase_validity_days",
    "seconds_to_credits",
    "seconds_to_credits_ceil",
]
