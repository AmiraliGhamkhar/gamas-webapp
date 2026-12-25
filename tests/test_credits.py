"""The credit unit: one rate, round tariffs, credit packs, no screen arithmetic."""

from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path

from gamas import credits
from gamas.billing import (
    PACK_1000_CODE,
    PACK_10000_CODE,
    format_plan_price,
    plan_catalog,
    plan_row_seconds,
)
from gamas.config import PLAN_ENV_FIELDS
from gamas.job_service import DEFAULT_BOOKLET_CREDIT_SECONDS, booklet_price_seconds
from gamas.question_gen import QUESTION_PRICE_SECONDS, price_seconds


class UnitTests(unittest.TestCase):
    def test_one_credit_is_six_ledger_seconds(self):
        self.assertEqual(credits.SECONDS_PER_CREDIT, 6)
        self.assertEqual(credits.credits_to_seconds(100), 600)
        self.assertEqual(credits.seconds_to_credits(3600), 600)

    def test_existing_balances_convert_at_the_same_rate_without_loss(self):
        # Balances floor (never overstated); costs ceil (never understated).
        self.assertEqual(credits.seconds_to_credits(10_800), 1_800)
        self.assertEqual(credits.seconds_to_credits(10_805), 1_800)
        self.assertEqual(credits.seconds_to_credits_ceil(10_805), 1_801)
        self.assertEqual(credits.seconds_to_credits(5), 0)
        for whole in (0, 1, 5, 100, 1_000, 10_000):
            with self.subTest(credits=whole):
                self.assertEqual(
                    credits.seconds_to_credits(credits.credits_to_seconds(whole)), whole
                )

    def test_signed_movements_never_flatter_the_user(self):
        self.assertEqual(credits.signed_seconds_to_credits(605), 100)
        self.assertEqual(credits.signed_seconds_to_credits(-15), -3)
        self.assertEqual(credits.signed_seconds_to_credits(-600), -100)
        self.assertEqual(credits.signed_seconds_to_credits(None), 0)

    def test_bad_values_degrade_to_zero(self):
        for value in (None, -5, float("nan"), float("inf"), True, "bad"):
            with self.subTest(value=value):
                self.assertEqual(credits.seconds_to_credits(value), 0)  # type: ignore[arg-type]
                self.assertEqual(credits.seconds_to_credits_ceil(value), 0)  # type: ignore[arg-type]
        self.assertEqual(credits.credits_to_seconds(None), 0)
        self.assertEqual(credits.credits_to_seconds(-3), 0)


class TariffTests(unittest.TestCase):
    def test_round_tariffs(self):
        self.assertEqual(credits.BOOKLET_GENERATION_CREDITS, 100)
        self.assertEqual(credits.QUESTION_GENERATION_CREDITS, 5)
        self.assertEqual(credits.EXPORT_CREDITS, 0)

    def test_ledger_reservations_derive_from_the_credit_tariffs(self):
        self.assertEqual(booklet_price_seconds(), 600)
        self.assertEqual(DEFAULT_BOOKLET_CREDIT_SECONDS, 600)
        self.assertEqual(QUESTION_PRICE_SECONDS, 30)
        self.assertEqual(price_seconds(3), 90)
        self.assertEqual(credits.seconds_to_credits_ceil(price_seconds(7)), 35)


class FormatTests(unittest.TestCase):
    def test_unknown_balance_is_not_zero(self):
        self.assertEqual(credits.format_credits(None), "نامشخص")
        self.assertEqual(credits.format_credits(0), "۰ اعتبار")

    def test_persian_digits_and_thousands_separator(self):
        self.assertEqual(credits.format_credits(10_000), "۱۰٬۰۰۰ اعتبار")
        self.assertEqual(credits.format_credits_number(1_000), "۱٬۰۰۰")
        self.assertEqual(credits.format_seconds_as_credits(600), "۱۰۰ اعتبار")


class CatalogueTests(unittest.TestCase):
    def test_two_credit_packs(self):
        paid = [plan for plan in plan_catalog() if not plan.is_free]
        self.assertEqual([plan.code for plan in paid], [PACK_1000_CODE, PACK_10000_CODE])
        self.assertEqual([plan.included_credits for plan in paid], [1_000, 10_000])
        self.assertEqual([plan.included_seconds for plan in paid], [6_000, 60_000])
        self.assertEqual(paid[0].name, "بستهٔ ۱٬۰۰۰ اعتباری")

    def test_packs_are_not_sold_until_the_owner_sets_a_price(self):
        paid = [plan for plan in plan_catalog() if not plan.is_free]
        self.assertTrue(all(plan.price_toman == 0 for plan in paid))
        self.assertFalse(any(plan.purchase_available for plan in paid))

    def test_owner_prices_and_overrides_reach_the_catalogue(self):
        values = {attribute: default for _n, attribute, default in PLAN_ENV_FIELDS}
        values["plan_1000_price_toman"] = 50_000
        values["plan_1000_original_price_toman"] = 70_000
        values["plan_10000_price_toman"] = 400_000
        values["plan_10000_credits"] = 12_000
        small, large = [p for p in plan_catalog(values) if not p.is_free]
        self.assertEqual(
            (small.price_toman, small.original_price_toman, small.purchase_available),
            (50_000, 70_000, True),
        )
        self.assertEqual((large.included_credits, large.original_price_toman), (12_000, None))

    def test_free_grant_is_six_hundred_credits(self):
        free = next(plan for plan in plan_catalog() if plan.is_free)
        self.assertEqual((free.included_credits, free.included_seconds), (600, 3600))

    def test_env_names_are_credit_based(self):
        names = {name for name, _attribute, _default in PLAN_ENV_FIELDS}
        self.assertIn("PLAN_1000_PRICE_TOMAN", names)
        self.assertIn("PLAN_10000_CREDITS", names)
        self.assertIn("FREE_PLAN_CREDITS", names)
        self.assertFalse(any(name.endswith("_HOURS") for name in names))

    def test_plan_rows_prefer_credits_over_legacy_hours(self):
        self.assertEqual(plan_row_seconds(1_000, 99), 6_000)
        self.assertEqual(plan_row_seconds(None, 3), 10_800)
        self.assertEqual(plan_row_seconds(0, 0.5), 1_800)

    def test_checkout_price_label_uses_both_prices_when_discounted(self):
        self.assertEqual(
            format_plan_price(79_000, 160_000),
            "قیمت اصلی: ۱۶۰٬۰۰۰ تومان | قیمت نهایی: ۷۹٬۰۰۰ تومان",
        )
        self.assertEqual(format_plan_price(50_000, 50_000), "مبلغ: ۵۰٬۰۰۰ تومان")


class MigrationBackfillTests(unittest.TestCase):
    def test_existing_plans_get_credits_at_the_same_rate(self):
        sql = (
            Path(__file__).resolve().parents[1] / "migrations" / "v3" / "060_plan_credits.sql"
        ).read_text(encoding="utf-8")
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE TABLE plans (code TEXT PRIMARY KEY, hours REAL NOT NULL)")
            conn.executemany(
                "INSERT INTO plans VALUES (?, ?)",
                [("paid_3h_30d", 3), ("paid_30h_30d", 30), ("custom_half", 0.5)],
            )
            conn.executescript(sql)
            rows = dict(conn.execute("SELECT code, credits FROM plans").fetchall())
        finally:
            conn.close()
        self.assertEqual(
            rows, {"paid_3h_30d": 1_800, "paid_30h_30d": 18_000, "custom_half": 300}
        )


if __name__ == "__main__":
    unittest.main()
