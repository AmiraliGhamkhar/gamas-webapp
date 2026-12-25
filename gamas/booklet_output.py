"""Web output adapter for the existing booklet engine and private Library stores."""
from __future__ import annotations

import hashlib
from typing import Any

from .artifact_validation import validate_docx_artifact, validate_pdf_artifact
from .cpu_pool import run_cpu_bound
from .docx_export import DocumentMeta, build_notes_docx, notes_docx_filename
from .fileio import run_file_io
from .notes_pdf import build_notes_pdf, notes_pdf_filename


async def render_booklet_file(
    notes: Any, fmt: str, *, meta: DocumentMeta, pdf_engine: str,
) -> tuple[str, str, str, bytes]:
    """Render and validate one format: ``(artifact_kind, mime, filename, bytes)``."""
    if fmt == "pdf":
        content = await run_cpu_bound(build_notes_pdf, notes, meta=meta, engine=pdf_engine)
        await run_file_io(validate_pdf_artifact, content)
        return "booklet", "application/pdf", notes_pdf_filename(notes, meta.reference), content
    if fmt == "docx":
        content = await run_cpu_bound(build_notes_docx, notes, meta=meta)
        await run_file_io(validate_docx_artifact, content)
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        return "docx", mime, notes_docx_filename(notes, meta.reference), content
    raise ValueError("unsupported booklet output format")


async def persist_booklet_outputs(
    ctx: Any, notes: Any, *, submission_id: int, title: str,
    file_name: str, output_formats: tuple[str, ...], pdf_engine: str,
) -> dict[str, Any]:
    """Render required files before publishing readiness; retries upsert references.

    Bytes live in the existing private SQLite BLOB store, not a temporary path.
    A crash can leave pending assets, but never a ready pack with missing outputs.
    """
    submission = await ctx.db.submission(submission_id)
    if submission is None or submission.user_id != ctx.user_id:
        raise ValueError("submission ownership mismatch")
    pack_id = await ctx.db.study_packs.study_pack_ensure(
        ctx.user_id, title=title or notes.title, source_type="text",
        submission_id=submission_id, source_filename=file_name,
    )
    await ctx.db.study_packs.study_pack_update_status(ctx.user_id, pack_id, "processing")
    reference = f"GMS-{submission_id}"
    meta = DocumentMeta(reference=reference, source_name=file_name)
    assets = []
    try:
        for fmt in output_formats:
            ctx.ensure_active()
            kind, mime, filename, content = await render_booklet_file(
                notes, fmt, meta=meta, pdf_engine=pdf_engine,
            )
            ctx.ensure_active()
            await ctx.db.binary_artifact_upsert(
                submission_id, ctx.user_id, kind,
                filename=filename, content_type=mime, content=content,
            )
            asset_id = await ctx.db.study_packs.study_asset_add(
                pack_id, ctx.user_id, kind=fmt, title=filename, storage_path="",
                mime_type=mime, byte_size=len(content), sha256=hashlib.sha256(content).hexdigest(),
                source_kind="artifact", source_ref=f"{submission_id}:{kind}",
            )
            assets.append(asset_id)
    except Exception:
        await ctx.db.study_packs.study_pack_finalize(
            ctx.user_id, pack_id, status="failed",
            error="document output did not complete", error_kind="document_output",
        )
        raise
    return {"pack_id": pack_id, "asset_ids": assets}
