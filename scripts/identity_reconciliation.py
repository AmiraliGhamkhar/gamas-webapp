"""Read-only canonical-identity reconciliation and SQLite backup verification.

Usage::

    python -m scripts.identity_reconciliation --db /path/to/gamas.sqlite
    python -m scripts.identity_reconciliation --db gamas.sqlite --backup /safe/gamas-precutover.sqlite

This does not rewrite ownership, merge accounts, or infer identity from email.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any

# Table and owner-column pairs represented by migration 052. This inventory is
# checked against the live schema so new ownership tables cannot be omitted
# silently from an operational report.
_DIRECT_OWNER_TABLES = (
    "documents", "explore_impressions", "flashcard_decks", "free_uses",
    "balance_dirty", "holds", "jobs", "learning_charges", "ledger", "ledger_refunds",
    "library_file_blobs", "library_items", "payments", "pending_gate_actions",
    "quiz_sessions", "reward_points_ledger", "reward_redemptions", "study_assets",
    "study_packs", "submission_artifacts", "submission_binary_artifacts",
    "submissions", "support_tickets", "user_balances", "user_topic_preferences",
    "web_accounts", "web_sessions",
)
OWNER_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = dict.fromkeys(
    _DIRECT_OWNER_TABLES, (("user_id", "canonical_user_id"),)
)
OWNER_COLUMNS["referrals"] = (
    ("referred_user_id", "canonical_user_id"),
    ("referrer_id", "canonical_referrer_id"),
)
OWNER_COLUMNS["referral_rewards"] = OWNER_COLUMNS["referrals"]


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f'PRAGMA table_info("{table}")')}


def _scalar(conn: sqlite3.Connection, sql: str) -> int:
    row = conn.execute(sql).fetchone()
    return int(row[0] or 0) if row else 0


def build_report(conn: sqlite3.Connection) -> dict[str, Any]:
    tables = _tables(conn)
    absent = sorted(set(OWNER_COLUMNS) - tables)
    if absent:
        raise RuntimeError(f"expected ownership tables missing: {', '.join(absent)}")
    identity_cols = _columns(conn, "internal_users")
    if not {"id", "legacy_user_id"}.issubset(identity_cols):
        raise RuntimeError("canonical identity foundation (migration 045) is missing")

    owners: dict[str, Any] = {}
    unmapped_total = 0
    for table, owner_columns in OWNER_COLUMNS.items():
        actual_cols = _columns(conn, table)
        for source_col, _canonical_col in owner_columns:
            if source_col not in actual_cols:
                raise RuntimeError(f"{table}.{source_col} is missing")
        has_canonical = all(
            canonical_col in actual_cols for _, canonical_col in owner_columns
        )
        nrows = _scalar(conn, f'SELECT COUNT(*) FROM "{table}"')
        legacy_owners: set[int] = set()
        mapped_owners: set[int] = set()
        unmapped = 0
        for source_col, canonical_col in owner_columns:
            if has_canonical:
                rows = conn.execute(
                    f'''SELECT DISTINCT t."{source_col}", t."{canonical_col}",
                               i.id AS expected_id
                        FROM "{table}" t
                        LEFT JOIN internal_users i ON i.legacy_user_id = t."{source_col}"
                        WHERE t."{source_col}" IS NOT NULL'''
                )
                for legacy, canonical, expected in rows:
                    if legacy is not None:
                        legacy_owners.add(int(legacy))
                    if expected is None:
                        unmapped += 1
                    elif canonical is None or int(canonical) != int(expected):
                        unmapped += 1
                    else:
                        mapped_owners.add(int(canonical))
            else:
                values = [
                    int(row[0])
                    for row in conn.execute(
                        f'SELECT DISTINCT "{source_col}" FROM "{table}" WHERE "{source_col}" IS NOT NULL'
                    )
                ]
                legacy_owners.update(values)
                unmapped += len(values)
        unmapped_total += unmapped
        owners[table] = {
            "rows": nrows,
            "legacy_owner_count_before": len(legacy_owners),
            "canonical_owner_count_after": len(mapped_owners),
            "unmapped_or_mismatched_references": unmapped,
        }

    accounting: dict[str, Any] = {}
    for table in ("ledger", "payments", "holds", "user_balances"):
        if table not in tables:
            continue
        accounting[table] = {"rows": _scalar(conn, f'SELECT COUNT(*) FROM "{table}"')}
        cols = _columns(conn, table)
        if table == "ledger" and {"seconds", "kind"}.issubset(cols):
            accounting[table]["seconds_by_kind"] = {
                str(kind): int(total or 0)
                for kind, total in conn.execute(
                    "SELECT kind, SUM(seconds) FROM ledger GROUP BY kind ORDER BY kind"
                )
            }
        if table == "user_balances" and "available_seconds" in cols:
            accounting[table]["available_seconds_total"] = _scalar(
                conn, "SELECT COALESCE(SUM(available_seconds), 0) FROM user_balances"
            )

    actor_links: dict[str, Any] = {}
    actor_mismatch_count = 0
    for table, old_col, canonical_col, ignore_zero in (
        ("audit", "admin_id", "canonical_actor_id", False),
        ("audit", "subject_user", "canonical_subject_id", False),
        ("payments", "reviewed_by", "canonical_reviewer_id", False),
        ("blog_articles", "author_user_id", "canonical_author_id", False),
        ("broadcast_runs", "admin_id", "canonical_actor_id", False),
        ("broadcast_runs", "last_telegram_id", "canonical_recipient_id", True),
    ):
        if table not in tables or not {old_col, canonical_col}.issubset(_columns(conn, table)):
            actor_links[f"{table}.{old_col}"] = {"canonical_column_present": False}
            actor_mismatch_count += 1
            continue
        active = f't."{old_col}" IS NOT NULL'
        if ignore_zero:
            active += f' AND t."{old_col}" != 0'
        missing = _scalar(
            conn,
            f'''SELECT COUNT(*) FROM "{table}" t
                LEFT JOIN internal_users i ON i.legacy_user_id = t."{old_col}"
                WHERE {active}
                  AND (i.id IS NULL OR t."{canonical_col}" IS NULL OR t."{canonical_col}" != i.id)''',
        )
        actor_mismatch_count += missing
        actor_links[f"{table}.{old_col}"] = {
            "references": _scalar(conn, f'SELECT COUNT(*) FROM "{table}" t WHERE {active}'),
            "unmapped_or_mismatched": missing,
        }

    violations = [tuple(row) for row in conn.execute("PRAGMA foreign_key_check")]
    identity_mismatches = _scalar(
        conn,
        """SELECT COUNT(*) FROM user_identities ui
           LEFT JOIN internal_users i ON i.id = ui.user_id
           WHERE i.id IS NULL""",
    ) if "user_identities" in tables else 0
    return {
        "database": "read-only reconciliation; no ownership was changed",
        "identity_mapping": {
            "canonical_users": _scalar(conn, "SELECT COUNT(*) FROM internal_users"),
            "legacy_links": _scalar(conn, "SELECT COUNT(legacy_user_id) FROM internal_users"),
            "identity_link_orphans": identity_mismatches,
            "canonical_columns_present": all(
                "canonical_user_id" in _columns(conn, table)
                for table in OWNER_COLUMNS
            ),
        },
        "ownership": owners,
        "ownership_references_unmapped_or_mismatched": unmapped_total,
        "actor_and_reviewer_references": actor_links,
        "actor_or_reviewer_references_unmapped_or_mismatched": actor_mismatch_count,
        "accounting_preservation_fingerprint": accounting,
        "foreign_key_violations": [list(row) for row in violations],
        "safe_to_consider_next_cutover_phase": bool(
            unmapped_total == 0
            and actor_mismatch_count == 0
            and not violations
            and identity_mismatches == 0
        ),
        "warning": (
            "This report verifies exact legacy-to-canonical links and accounting totals. "
            "It does not authorize destructive migration or resolve ambiguous identities."
        ),
    }


def verified_backup(source: Path, destination: Path) -> dict[str, Any]:
    """Use SQLite's online backup API, then integrity/FK-check an isolated restore."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() == destination.resolve():
        raise ValueError("backup destination must differ from source database")
    with sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True) as src:
        src_report = build_report(src)
        with sqlite3.connect(destination) as dst:
            src.backup(dst)
            integrity = str(dst.execute("PRAGMA integrity_check").fetchone()[0])
            fk_errors = list(dst.execute("PRAGMA foreign_key_check"))
            dst_report = build_report(dst)
    if integrity != "ok" or fk_errors:
        raise RuntimeError(f"backup verification failed: integrity={integrity}; foreign_keys={fk_errors[:5]}")
    if src_report["accounting_preservation_fingerprint"] != dst_report["accounting_preservation_fingerprint"]:
        raise RuntimeError("backup verification failed: accounting fingerprint differs")
    # A second, disposable restore tests that the produced backup itself can be
    # opened and queried without touching the live database.
    with sqlite3.connect(f"file:{destination.resolve()}?mode=ro", uri=True) as restored:
        if str(restored.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
            raise RuntimeError("isolated restore failed integrity_check")
        restored_report = build_report(restored)
    if restored_report["ownership"] != src_report["ownership"]:
        raise RuntimeError("isolated restore ownership report differs from source")
    return {"backup_path": str(destination), "integrity_check": integrity, "foreign_key_violations": 0, "isolated_restore_verified": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path, help="SQLite database to inspect (read-only)")
    parser.add_argument("--backup", type=Path, help="optional verified backup destination")
    parser.add_argument("--output", type=Path, help="write JSON report here instead of stdout")
    args = parser.parse_args(argv)
    try:
        with sqlite3.connect(f"file:{args.db.resolve()}?mode=ro", uri=True) as conn:
            report = build_report(conn)
        if args.backup:
            report["backup_verification"] = verified_backup(args.db, args.backup)
        text = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if args.output:
            args.output.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 0 if report["safe_to_consider_next_cutover_phase"] else 2
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
        print(f"identity reconciliation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
