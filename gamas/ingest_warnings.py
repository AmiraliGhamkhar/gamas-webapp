"""What document/deck ingestion could not read, reported instead of hidden.

Ingestion is text-layer only (no OCR). A page or slide that carries no text
layer contributes nothing to the booklet; rather than skipping it silently, the
worker counts it and the completed job's ``result_reference`` carries a
bounded, client-safe report:

* ``skipped_image_pages`` — ``{"unit", "count", "pages", "message"}``: the exact
  number of image-only pages (``unit="page"``) or slides (``unit="slide"``),
  at most :data:`MAX_REPORTED_PAGES` of their 1-based numbers, and a short
  Persian sentence such as «۳ صفحه فقط تصویر بود و متنی از آن خوانده نشد».
* ``source_warnings`` — a bounded list of ``{"code", "message"}`` entries, one
  per distinct problem (the image-only pages above, embedded media a legacy
  deck converter dropped, ...).

Everything here is pure; the worker persists the report beside the upload so a
retried attempt that reuses the stored source still reports it.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from typing import Any

from .textnorm import to_persian_digits

#: Most page/slide numbers kept in a report; the count is always exact.
MAX_REPORTED_PAGES = 50
#: Most distinct warnings kept on one job.
MAX_WARNINGS = 8
#: Ceiling of a persisted report (it holds only numbers and short sentences).
MAX_REPORT_BYTES = 16 * 1024

SKIPPED_IMAGE_PAGES = "skipped_image_pages"
LEGACY_MEDIA_OMITTED = "legacy_media_omitted"

_UNIT_NOUNS = {"page": "صفحه", "slide": "اسلاید"}
_LEGACY_MEDIA_MESSAGE = (
    "صدا یا ویدیوی جاسازی‌شده در این ارائهٔ قدیمی (ppt) خوانده نشد؛ "
    "برای استفاده از گفتار، ارائه را با قالب pptx ذخیره کنید."
)
#: ppt2pptx diagnostics meaning embedded sound or video was dropped.
LEGACY_MEDIA_CODES = frozenset({"AUDIO_OMITTED", "VIDEO_OMITTED"})


def skipped_pages_message(count: int, unit: str = "page") -> str:
    noun = _UNIT_NOUNS.get(unit, _UNIT_NOUNS["page"])
    return f"{to_persian_digits(int(count))} {noun} فقط تصویر بود و متنی از آن خوانده نشد"


def build_report(
    *,
    image_only_pages: Sequence[int] = (),
    image_only_count: int = 0,
    unit: str = "page",
    legacy_media_omitted: bool = False,
) -> dict[str, Any]:
    """The client-safe report; empty when nothing was skipped."""
    report: dict[str, Any] = {}
    warnings: list[dict[str, str]] = []
    count = max(int(image_only_count), len(image_only_pages))
    if count > 0:
        unit = unit if unit in _UNIT_NOUNS else "page"
        message = skipped_pages_message(count, unit)
        report[SKIPPED_IMAGE_PAGES] = {
            "unit": unit,
            "count": count,
            "pages": sorted({int(page) for page in image_only_pages if int(page) > 0})[
                :MAX_REPORTED_PAGES
            ],
            "message": message,
        }
        warnings.append({"code": SKIPPED_IMAGE_PAGES, "message": message})
    if legacy_media_omitted:
        warnings.append({"code": LEGACY_MEDIA_OMITTED, "message": _LEGACY_MEDIA_MESSAGE})
    if warnings:
        report["source_warnings"] = warnings[:MAX_WARNINGS]
    return report


def image_only_slides(
    slide_count: int, with_text: Iterable[int], with_narration: Iterable[int]
) -> list[int]:
    """1-based slides that contributed neither text, notes nor narration."""
    covered = set(with_text) | set(with_narration)
    return [number for number in range(1, max(0, int(slide_count)) + 1) if number not in covered]


def dumps_report(report: dict[str, Any]) -> bytes:
    data = json.dumps(report, ensure_ascii=False, sort_keys=True).encode("utf-8")
    if len(data) > MAX_REPORT_BYTES:  # pragma: no cover - bounded by construction
        raise ValueError("ingestion report exceeds its size bound")
    return data


def loads_report(data: bytes) -> dict[str, Any]:
    """Parse a persisted report, keeping only the known, well-formed keys."""
    if not data or len(data) > MAX_REPORT_BYTES:
        return {}
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, Any] = {}
    skipped = raw.get(SKIPPED_IMAGE_PAGES)
    if isinstance(skipped, dict) and isinstance(skipped.get("count"), int):
        pages = skipped.get("pages")
        rebuilt = build_report(
            image_only_pages=[
                p for p in (pages if isinstance(pages, list) else [])
                if isinstance(p, int) and not isinstance(p, bool)
            ],
            image_only_count=int(skipped["count"]),
            unit=str(skipped.get("unit") or "page"),
        )
        if SKIPPED_IMAGE_PAGES in rebuilt:
            clean[SKIPPED_IMAGE_PAGES] = rebuilt[SKIPPED_IMAGE_PAGES]
    warnings = raw.get("source_warnings")
    if isinstance(warnings, list):
        kept = [
            {"code": str(item["code"])[:64], "message": str(item["message"])[:300]}
            for item in warnings
            if isinstance(item, dict)
            and isinstance(item.get("code"), str)
            and isinstance(item.get("message"), str)
        ][:MAX_WARNINGS]
        if kept:
            clean["source_warnings"] = kept
    return clean
