"""Print the active plan catalog and optionally inspect a database read-only.

Plans are credit packs (one credit = 6 ledger seconds, see gamas.credits).
Original/list and final/sale Toman prices are owner-configured values. This command makes
no writes.

Usage::

    python -m scripts.plan_catalog_preview
    python -m scripts.plan_catalog_preview --db /path/to/gamas.sqlite3
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any

from gamas.billing import plan_catalog
from gamas.credits import SECONDS_PER_CREDIT


def live_plans(db_path: str | None) -> list[dict[str, Any]] | None:
    """Read existing plan rows without modifying the database."""
    if not db_path:
        return None
    path = Path(db_path)
    if not path.is_file():
        return None
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(plans)").fetchall()
        }
        if not columns:
            return None
        original_expr = "original_price" if "original_price" in columns else "price"
        credits_expr = "credits" if "credits" in columns else "NULL"
        rows = connection.execute(
            f"SELECT code, hours, {credits_expr} AS credits, price, "
            f"{original_expr} AS original_price, is_custom, active "
            "FROM plans ORDER BY code"
        ).fetchall()
    finally:
        connection.close()
    return [
        {
            "code": str(row[0]),
            "hours": float(row[1]),
            "credits": None if row[2] is None else int(row[2]),
            "sale_price_toman": int(row[3]),
            "original_price_toman": int(row[4]),
            "is_custom": bool(row[5]),
            "active": bool(row[6]),
        }
        for row in rows
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db", default="", help="optional read-only database to inspect"
    )
    args = parser.parse_args(argv)

    catalogue = [
        {
            "code": plan.code,
            "name": plan.name,
            "credits": plan.included_credits,
            "original_price_toman": plan.original_price_toman,
            "sale_price_toman": plan.price_toman,
            "validity_days": plan.validity_days,
            "is_free": plan.is_free,
            "purchase_available": plan.purchase_available,
        }
        for plan in plan_catalog()
    ]
    output = {
        "usage_unit": {
            "seconds_per_credit": SECONDS_PER_CREDIT,
            "price_rule": None,
        },
        "catalogue": catalogue,
        "live_plans": live_plans(args.db),
        "writes_performed": False,
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
