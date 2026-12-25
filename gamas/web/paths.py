"""Known API path gatekeeper — the 404-vs-401-vs-serve decision boundary.

Anything under ``/api/`` that is not in this set (or an equivalent pattern) is
rejected with a plain 404 *before* session resolution. Keep in sync with the
route registrations: the set is deliberately identical to the historic list.
"""

from __future__ import annotations

import re

_V1_LIB_PACK_RE = re.compile(r"^/api/v1/library/(\d+)$")
_V1_LIB_ASSETS_RE = re.compile(r"^/api/v1/library/(\d+)/assets$")
_V1_LIB_DL_RE = re.compile(r"^/api/v1/library/(\d+)/download/(\d+)$")
_V1_REVIEW_Q_RE = re.compile(r"^/api/v1/review/questions/(\d+)$")
_V1_JOB_ACTION_RE = re.compile(r"^/api/v1/jobs/([A-Za-z0-9-]{1,64})/(cancel|retry)$")
_V1_JOB_RE = re.compile(r"^/api/v1/jobs/([A-Za-z0-9-]{1,64})$")
_V1_PAYMENT_ITEM_RE = re.compile(r"^/api/v1/me/payments/(\d+)$")
_V1_PAYMENT_ACTION_RE = re.compile(r"^/api/v1/me/payments/(\d+)/(cancel|verify|receipt)$")
_V1_MEDIA_UPLOAD_OP_RE = re.compile(
    r"^/api/v1/media/uploads/([A-Za-z0-9]{1,64})/(chunks/\d{1,9}|commit|abandon)$"
)
_V1_MEDIA_TRANSCRIPT_RE = re.compile(r"^/api/v1/media/jobs/([A-Za-z0-9-]{1,64})/transcript$")

_V1_BOOKLET_EDITOR_RE = re.compile(
    r"^/api/v1/booklets/(\d{1,18})/(editor|export|exports|exports/\d{1,18}/download"
    r"|sections|sections/reorder|questions|questions/reorder|questions/generate"
    r"|sections/\d{1,18}|questions/\d{1,18}|questions/\d{1,18}/regenerate)$"
)

_API_PATHS = frozenset({
    "/api/health", "/api/v1/health", "/api/v1/healthz", "/api/v1/me",
    "/api/v1/me/plan", "/api/v1/plans",
    "/api/v1/me/credits", "/api/v1/me/referrals", "/api/v1/me/payments",
    "/api/v1/me/credits/events", "/api/v1/payments/callback",
    "/api/v1/jobs", "/api/v1/jobs/cancel",
    "/api/v1/library", "/api/v1/review/groups",
    "/api/v1/review/questions", "/api/v1/review/answers", "/api/v1/review/share",
    "/api/v1/explore/feed", "/api/v1/explore/impressions",
    "/api/v1/explore/engagement", "/api/v1/explore/answers",
    "/api/v1/rewards/balance", "/api/v1/rewards/catalog", "/api/v1/rewards/redeem",
    "/api/v1/blog",
    "/api/v1/auth/session", "/api/v1/auth/register", "/api/v1/auth/login",
    "/api/v1/auth/logout", "/api/v1/auth/password/recovery",
    "/api/v1/auth/password/recovery/verify", "/api/v1/auth/password/reset",
    "/api/v1/auth/password/change", "/api/v1/auth/verify/email",
    "/api/v1/auth/verify/email/resend",
    "/api/v1/media/uploads", "/api/v1/media/transcribe", "/api/v1/media/info",
})
_API_PATH_PATTERNS = (
    _V1_LIB_PACK_RE, _V1_LIB_ASSETS_RE, _V1_LIB_DL_RE, _V1_REVIEW_Q_RE,
    _V1_JOB_RE, _V1_JOB_ACTION_RE, _V1_PAYMENT_ITEM_RE, _V1_PAYMENT_ACTION_RE,
    _V1_MEDIA_UPLOAD_OP_RE, _V1_MEDIA_TRANSCRIPT_RE, _V1_BOOKLET_EDITOR_RE,
)


def known_api_path(path: str) -> bool:
    return (
        path in _API_PATHS
        or any(pattern.fullmatch(path) for pattern in _API_PATH_PATTERNS)
        or path.startswith("/api/v1/blog/")
        # The administrative dispatcher answers every /api/v1/admin/* subpath
        # itself (404 for unknown ones), so the whole prefix is a known API path.
        or path.startswith("/api/v1/admin/")
    )
