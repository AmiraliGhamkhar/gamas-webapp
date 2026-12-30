"""Transport-neutral, bounded database/file maintenance operations.

Run from the standalone worker/maintenance CLI or an external scheduler; never
from WSGI request handling.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import Settings
from .db import Database
from .explore_seed import seed_explore_questions
from .receipt_files import _is_safe_receipt_path

logger = logging.getLogger(__name__)


async def cleanup_receipts(db: Database, settings: Settings) -> int:
    """Expire unprotected receipt files and clear their DB references."""
    receipt_dir = settings.receipt_dir
    if not receipt_dir.is_dir():
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.receipt_retention_days)
    protected_names: set[str] = set()
    protected_resolved: set[Path] = set()
    for p in await db.pending_payments():
        raw_path = p.get("receipt_path")
        if raw_path:
            protected_names.add(Path(raw_path).name)
            try:
                protected_resolved.add(Path(raw_path).resolve())
            except OSError:
                pass
    deleted: list[str] = []
    for path in receipt_dir.glob("receipt-*.jpg"):
        try:
            resolved = path.resolve()
            if (path.name not in protected_names and resolved not in protected_resolved
                    and _is_safe_receipt_path(receipt_dir, path)
                    and datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) < cutoff):
                path.unlink(missing_ok=True)
                deleted.append(str(path))
        except OSError:
            logger.warning("receipt cleanup failed for %s", path.name)
    return await db.forget_receipts(deleted) if deleted else 0


async def cleanup_retained_data(db: Database, settings: Settings) -> dict[str, int]:
    totals: dict[str, int] = {}
    for kind, days in (("documents", settings.document_retention_days),
                       ("learning", settings.learning_retention_days),
                       ("audit", settings.audit_retention_days),
                       ("holds", settings.holds_retention_days)):
        total = 0
        for _ in range(10):
            count = await db.expire_retained_data(kind, days, batch=500) if days > 0 else 0
            total += count
            if count < 500:
                break
        totals[kind] = total
    return totals


async def cleanup_transcripts(db: Database, days: int, *, batches: int = 25) -> int:
    removed = 0
    if days <= 0:
        return 0
    for _ in range(max(1, batches)):
        count = await db.expire_transcriptions(older_than_days=days)
        removed += count
        if count == 0:
            break
    if removed:
        await db.audit(0, "transcript_expired", f"deleted:{removed} days:{days}")
    return removed


async def initialize_database(db: Database) -> dict[str, Any]:
    """Idempotently populate the curated Explore bank after schema migrations."""
    return await seed_explore_questions(db)


async def run_maintenance(db: Database, settings: Settings, *, optimize: bool = False) -> dict[str, int]:
    """Perform bounded, repository-backed retention and SQLite maintenance."""
    report: dict[str, int] = {}
    retained = await cleanup_retained_data(db, settings)
    report.update({f"retained_{kind}": count for kind, count in retained.items()})
    report["transcripts"] = await cleanup_transcripts(
        db, settings.transcript_retention_days, batches=10
    )

    report["receipts"] = await cleanup_receipts(db, settings)

    report["gateway_payments"] = await db.expire_stale_gateway_payments()
    input_root = (settings.db_path.parent / "job_inputs").resolve()
    input_removed = 0
    for _ in range(10):
        paths = await db.jobs.expired_input_paths(older_than_days=90, batch=500)
        if not paths:
            break
        for raw_path in paths:
            try:
                candidate = Path(raw_path)
                if not candidate.is_absolute():
                    candidate = input_root / candidate
                if candidate.is_symlink():
                    continue
                resolved = candidate.resolve(strict=False)
                if resolved.is_relative_to(input_root) and resolved.is_file():
                    resolved.unlink()
                    input_removed += 1
            except OSError:
                logger.warning("expired job input cleanup failed")
        if len(paths) < 500:
            break
    report["job_inputs"] = input_removed
    for _ in range(10):
        count = await db.jobs.prune_terminal(older_than_days=90, batch=500)
        report["terminal_jobs"] = report.get("terminal_jobs", 0) + count
        if count < 500:
            break
    await db.cleanup_expired_web_state()
    report["web_sessions_otps"] = 1
    await db.maintenance(optimize=optimize)
    report["wal_checkpoint"] = 1
    return report


async def maintenance_cli(settings: Settings, *, seed: bool = False, optimize: bool = True) -> dict[str, Any]:
    db = Database(settings.db_path)
    await db.connect()
    try:
        result: dict[str, Any] = {}
        if seed:
            result["explore"] = await initialize_database(db)
        result["maintenance"] = await run_maintenance(db, settings, optimize=optimize)
        return result
    finally:
        await db.close()
