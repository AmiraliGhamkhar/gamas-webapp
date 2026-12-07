"""Transport-neutral user-facing messages for shared domain workflows."""

from __future__ import annotations

from typing import Final

REVIEW_STAGE_PLANNING: Final = "طراحی جزوهٔ مرور تعاملی"
REVIEW_STAGE_RENDERING: Final = "ساخت فایل HTML"
REVIEW_STAGE_VALIDATING: Final = "بررسی ساختار و امنیت HTML"
DOCUMENT_SCANNED_NOTICE: Final = (
    "PDF اسکن‌شده یا عکس سند قابل‌خواندن نیست؛ "
    "لطفاً نسخهٔ متنی PDF یا فایل Word بفرستید."
)
DOCUMENT_WORD_NO_TEXT: Final = (
    "متن قابل‌استخراجی در این Word پیدا نشد؛ نسخهٔ دارای متن بفرستید."
)
DOCUMENT_PRESENTATION_NO_TEXT: Final = (
    "متن قابل‌استخراجی در اسلایدها پیدا نشد."
)
