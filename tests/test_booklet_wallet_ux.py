"""Regression coverage for wallet credit rounding and conversion."""
from __future__ import annotations

import unittest

from gamas.billing import round_display_credits, seconds_to_credits


class RoundingTests(unittest.TestCase):
    def test_conservative_display_rounding_does_not_modify_conversion(self):
        for original, displayed in [
            (0, 0),
            (1, 1),
            (19, 10),
            (100_000, 100_000),
            (333_334, 300_000),
            (666_667, 600_000),
            (866_667, 800_000),
        ]:
            self.assertEqual(round_display_credits(original), displayed)
        self.assertEqual(seconds_to_credits(10 * 3600), 333_334)


if __name__ == "__main__":
    unittest.main()
