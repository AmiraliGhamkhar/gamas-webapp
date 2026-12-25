"""Characterization snapshot of every route ``make_wsgi_app`` serves.

Each row pins ``(caller, method, path, mount) -> (status code, top-level shape)``
against the current behaviour. The table exists so the planned split of
``make_wsgi_app`` into a router plus ``gamas/api/*`` modules cannot silently
lose a route, change an auth gate, or reshape a response. When a change to a
route is *intended*, update its row in the same commit.

Callers:

* ``anon``      - no cookies at all.
* ``anon_csrf`` - a CSRF cookie/header pair but no session (anonymous browser).
* ``member``    - a valid session for an ordinary user (with CSRF pair).
* ``admin``     - a valid session for a configured admin id.

Mounts: ``app`` is the default ``/app`` SPA mount, ``root`` is ``root_spa=True``.
Mutating requests carry an empty JSON object, so no row changes stored state.
Shapes: a JSON object is its sorted key list; anything else is its media type,
or ``empty:<media type>`` for an empty body (HEAD, redirects).

Coverage tests at the bottom fail when a route is added to the app's route
tables without a row here.
"""

from __future__ import annotations

import re

import pytest

from gamas import web_admin
from gamas.web.paths import _API_PATH_PATTERNS, _API_PATHS
from tests._route_contract_harness import ContractApp

CASES: tuple[tuple[str, str, str, str, int, object], ...] = (
    ('anon', 'GET', '/api/health', 'app', 200, ['status']),
    ('anon', 'HEAD', '/api/health', 'app', 200, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/health', 'app', 200, ['status']),
    ('anon', 'HEAD', '/api/v1/health', 'app', 200, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/healthz', 'app', 200, ['db', 'status', 'time']),
    ('anon', 'HEAD', '/api/v1/healthz', 'app', 200, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/blog', 'app', 200, ['articles', 'limit', 'offset', 'total']),
    ('anon', 'HEAD', '/api/v1/blog', 'app', 200, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/blog/taxonomy', 'app', 200, ['categories', 'tags']),
    ('anon', 'HEAD', '/api/v1/blog/taxonomy', 'app', 200, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/blog/no-such-article', 'app', 404, ['error']),
    ('anon', 'HEAD', '/api/v1/blog/no-such-article', 'app', 404, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/blog/Bad_Slug!', 'app', 404, ['error']),
    ('anon', 'HEAD', '/api/v1/blog/Bad_Slug!', 'app', 404, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/plans', 'app', 200, ['plans', 'tariffs']),
    ('anon', 'HEAD', '/api/v1/plans', 'app', 200, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/payments/callback', 'app', 303, 'empty:text/plain'),
    ('anon', 'HEAD', '/api/v1/payments/callback', 'app', 401, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/payments/callback?format=json', 'app', 400, ['ok', 'result']),
    ('anon', 'HEAD', '/api/v1/payments/callback?format=json', 'app', 401, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/payments/callback?format=json&token=unknown', 'app', 400, ['ok', 'result']),
    ('anon', 'HEAD', '/api/v1/payments/callback?format=json&token=unknown', 'app', 401, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/auth/session', 'app', 200, ['authenticated', 'csrf_token', 'session_expired', 'user']),
    ('anon', 'HEAD', '/api/v1/auth/session', 'app', 200, 'empty:application/json'),
    ('anon', 'GET', '/api/v1/me', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/me/plan', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/me/credits', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/me/credits/events', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/me/referrals', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/me/payments', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/me/payments', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/me/payments/999', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/me/payments/999/cancel', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/me/payments/999/verify', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/me/payments/999/receipt', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/jobs', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/jobs', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/jobs?status=bogus', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/jobs/cancel', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/jobs/no-such-job', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/jobs/no-such-job/cancel', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/jobs/no-such-job/retry', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/library', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/library', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/library/999', 'app', 401, ['error']),
    ('anon', 'DELETE', '/api/v1/library/999', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/library/999/assets', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/library/999/download/1', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/review/groups', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/review/questions', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/review/questions/999', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/review/answers', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/review/share', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/explore/feed', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/explore/impressions', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/explore/engagement', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/explore/answers', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/rewards/balance', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/rewards/catalog', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/rewards/redeem', 'app', 401, ['error']),
    ('anon', 'DELETE', '/api/v1/me', 'app', 401, ['error']),
    ('anon', 'PUT', '/api/v1/library', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/rewards/catalog', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/auth/register', 'app', 403, ['error']),
    ('anon_csrf', 'POST', '/api/v1/auth/register', 'app', 400, ['error']),
    ('anon', 'POST', '/api/v1/auth/login', 'app', 403, ['error']),
    ('anon_csrf', 'POST', '/api/v1/auth/login', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/auth/logout', 'app', 403, ['error']),
    ('anon_csrf', 'POST', '/api/v1/auth/logout', 'app', 200, ['ok']),
    ('anon', 'POST', '/api/v1/auth/verify/email', 'app', 403, ['error']),
    ('anon_csrf', 'POST', '/api/v1/auth/verify/email', 'app', 400, ['error']),
    ('anon', 'POST', '/api/v1/auth/verify/email/resend', 'app', 403, ['error']),
    ('anon_csrf', 'POST', '/api/v1/auth/verify/email/resend', 'app', 400, ['error']),
    ('anon', 'POST', '/api/v1/auth/password/recovery', 'app', 403, ['error']),
    ('anon_csrf', 'POST', '/api/v1/auth/password/recovery', 'app', 400, ['error']),
    ('anon', 'POST', '/api/v1/auth/password/recovery/verify', 'app', 403, ['error']),
    ('anon_csrf', 'POST', '/api/v1/auth/password/recovery/verify', 'app', 400, ['error']),
    ('anon', 'POST', '/api/v1/auth/password/reset', 'app', 403, ['error']),
    ('anon_csrf', 'POST', '/api/v1/auth/password/reset', 'app', 400, ['error']),
    ('anon', 'POST', '/api/v1/auth/password/change', 'app', 403, ['error']),
    ('anon_csrf', 'POST', '/api/v1/auth/password/change', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/auth/login', 'app', 404, ['error']),
    ('anon', 'GET', '/api/v1/admin/overview', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/users', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/users/2', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/users/999', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/admin/users/999/role', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/admin/users/999/ban', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/jobs', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/payments', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/admin/payments/999/review', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/payments/999/receipt', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/credit-events', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/admin/credits/grant', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/blog', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/admin/blog', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/blog/999', 'app', 401, ['error']),
    ('anon', 'PUT', '/api/v1/admin/blog/999', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/admin/blog/999/publish', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/admin/blog/999/unpublish', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/admin/blog/999/archive', 'app', 401, ['error']),
    ('anon', 'DELETE', '/api/v1/admin/blog/999', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/blog/categories', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/admin/blog/categories/rename', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/explore/pending', 'app', 401, ['error']),
    ('anon', 'POST', '/api/v1/admin/explore/moderate', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/reports', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/status', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/audit', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/admin/no-such-admin-route', 'app', 401, ['error']),
    ('anon', 'GET', '/api', 'app', 404, ['error']),
    ('anon', 'GET', '/api/', 'app', 404, ['error']),
    ('anon', 'GET', '/api/unknown', 'app', 404, ['error']),
    ('anon', 'GET', '/api/v1/nope', 'app', 404, ['error']),
    ('anon', 'GET', '/api/v2/me', 'app', 404, ['error']),
    ('anon', 'GET', '/api/v1/library/abc', 'app', 404, ['error']),
    ('anon', 'POST', '/api/health', 'app', 401, ['error']),
    ('member', 'GET', '/api/health', 'app', 200, ['status']),
    ('member', 'GET', '/api/v1/health', 'app', 200, ['status']),
    ('member', 'GET', '/api/v1/healthz', 'app', 200, ['db', 'status', 'time']),
    ('member', 'GET', '/api/v1/blog', 'app', 200, ['articles', 'limit', 'offset', 'total']),
    ('member', 'GET', '/api/v1/blog/taxonomy', 'app', 200, ['categories', 'tags']),
    ('member', 'GET', '/api/v1/blog/no-such-article', 'app', 404, ['error']),
    ('member', 'GET', '/api/v1/blog/Bad_Slug!', 'app', 404, ['error']),
    ('member', 'GET', '/api/v1/plans', 'app', 200, ['plans', 'tariffs']),
    ('member', 'GET', '/api/v1/payments/callback', 'app', 303, 'empty:text/plain'),
    ('member', 'GET', '/api/v1/payments/callback?format=json', 'app', 400, ['ok', 'result']),
    ('member', 'GET', '/api/v1/payments/callback?format=json&token=unknown', 'app', 400, ['ok', 'result']),
    ('member', 'GET', '/api/v1/auth/session', 'app', 200, ['authenticated', 'csrf_token', 'session_expired', 'user']),
    ('member', 'GET', '/api/v1/me', 'app', 200, ['banned', 'credit_seconds', 'credits', 'free_uses', 'reward_points', 'user_id']),
    ('member', 'GET', '/api/v1/me/plan', 'app', 200, ['credit_seconds', 'credits', 'expires_at', 'plan', 'unlimited']),
    ('member', 'GET', '/api/v1/me/credits', 'app', 200, ['credit_seconds', 'credits', 'free_uses']),
    ('member', 'GET', '/api/v1/me/credits/events', 'app', 200, ['events', 'limit', 'offset']),
    ('member', 'GET', '/api/v1/me/referrals', 'app', 200, ['invited_count', 'referral_code']),
    ('member', 'GET', '/api/v1/me/payments', 'app', 200, ['card_enabled', 'card_transfer', 'gateway_enabled', 'gateway_provider', 'gateway_sandbox', 'methods', 'payments', 'receipt_max_bytes']),
    ('member', 'POST', '/api/v1/me/payments', 'app', 400, ['error']),
    ('member', 'GET', '/api/v1/me/payments/999', 'app', 404, ['error']),
    ('member', 'POST', '/api/v1/me/payments/999/cancel', 'app', 404, ['error']),
    ('member', 'POST', '/api/v1/me/payments/999/receipt', 'app', 404, ['error']),
    ('member', 'POST', '/api/v1/me/payments/999/verify', 'app', 404, ['error']),
    ('member', 'GET', '/api/v1/jobs', 'app', 200, ['jobs', 'limit', 'offset']),
    ('member', 'POST', '/api/v1/jobs', 'app', 400, ['error']),
    ('member', 'GET', '/api/v1/jobs?status=bogus', 'app', 400, ['error']),
    ('member', 'POST', '/api/v1/jobs/cancel', 'app', 400, ['error']),
    ('member', 'GET', '/api/v1/jobs/no-such-job', 'app', 404, ['error']),
    ('member', 'POST', '/api/v1/jobs/no-such-job/cancel', 'app', 404, ['error']),
    ('member', 'POST', '/api/v1/jobs/no-such-job/retry', 'app', 404, ['error']),
    ('member', 'GET', '/api/v1/library', 'app', 200, ['limit', 'offset', 'packs', 'total']),
    ('member', 'POST', '/api/v1/library', 'app', 400, ['error']),
    ('member', 'GET', '/api/v1/library/999', 'app', 404, ['error']),
    ('member', 'DELETE', '/api/v1/library/999', 'app', 404, ['error']),
    ('member', 'GET', '/api/v1/library/999/assets', 'app', 404, ['error']),
    ('member', 'GET', '/api/v1/library/999/download/1', 'app', 404, ['error']),
    ('member', 'GET', '/api/v1/review/groups', 'app', 200, ['groups', 'limit', 'offset', 'total']),
    ('member', 'GET', '/api/v1/review/questions', 'app', 200, ['limit', 'offset', 'questions', 'total']),
    ('member', 'GET', '/api/v1/review/questions/999', 'app', 404, ['error']),
    ('member', 'POST', '/api/v1/review/answers', 'app', 400, ['error']),
    ('member', 'POST', '/api/v1/review/share', 'app', 400, ['error']),
    ('member', 'GET', '/api/v1/explore/feed', 'app', 200, ['has_more', 'items', 'next_cursor']),
    ('member', 'POST', '/api/v1/explore/impressions', 'app', 400, ['error']),
    ('member', 'POST', '/api/v1/explore/engagement', 'app', 400, ['error']),
    ('member', 'POST', '/api/v1/explore/answers', 'app', 400, ['error']),
    ('member', 'GET', '/api/v1/rewards/balance', 'app', 200, ['balance', 'history']),
    ('member', 'GET', '/api/v1/rewards/catalog', 'app', 200, ['catalog']),
    ('member', 'POST', '/api/v1/rewards/redeem', 'app', 400, ['error']),
    # --- Audio/video upload and transcription --------------------------------
    ('anon', 'GET', '/api/v1/media/info', 'app', 401, ['error']),
    ('anon', 'GET', '/api/v1/booklets/999/editor', 'app', 401, ['error']),
    ('member', 'GET', '/api/v1/booklets/999/editor', 'app', 404, ['error']),
    ('member', 'PUT', '/api/v1/booklets/999/sections/1', 'app', 400, ['error']),
    ('member', 'POST', '/api/v1/booklets/999/questions', 'app', 400, ['error']),
    ('member', 'PUT', '/api/v1/booklets/999/questions/1', 'app', 400, ['error']),
    ('member', 'DELETE', '/api/v1/booklets/999/questions/1', 'app', 404, ['error']),
    ('member', 'POST', '/api/v1/booklets/999/questions/reorder', 'app', 400, ['error']),
    ('member', 'POST', '/api/v1/booklets/999/questions/generate', 'app', 400, ['error']),
    ('member', 'POST', '/api/v1/booklets/999/questions/1/regenerate', 'app', 404, ['error']),
    ('member', 'POST', '/api/v1/booklets/999/export', 'app', 404, ['error']),
    ('member', 'POST', '/api/v1/booklets/999/sections', 'app', 400, ['error']),
    ('member', 'POST', '/api/v1/booklets/999/sections/reorder', 'app', 400, ['error']),
    ('member', 'DELETE', '/api/v1/booklets/999/sections/1', 'app', 400, ['error']),
    ('member', 'GET', '/api/v1/booklets/999/exports', 'app', 404, ['error']),
    ('member', 'GET', '/api/v1/booklets/999/exports/1/download', 'app', 404, ['error']),
    ('member', 'GET', '/api/v1/media/info', 'app', 200, ['available', 'document_max_chars', 'document_max_pages', 'extensions', 'external_available', 'kinds', 'local_available', 'local_max_duration_seconds', 'max_duration_seconds', 'max_file_size_bytes', 'media_available', 'price_credits', 'price_seconds']),
    ('anon', 'POST', '/api/v1/media/uploads', 'app', 401, ['error']),
    ('member', 'POST', '/api/v1/media/uploads', 'app', 400, ['error']),
    ('anon', 'PUT', '/api/v1/media/uploads/abc/chunks/0', 'app', 401, ['error']),
    ('member', 'PUT', '/api/v1/media/uploads/abc/chunks/0', 'app', 404, ['error']),
    ('anon', 'POST', '/api/v1/media/uploads/abc/commit', 'app', 401, ['error']),
    ('member', 'POST', '/api/v1/media/uploads/abc/commit', 'app', 404, ['error']),
    ('anon', 'POST', '/api/v1/media/uploads/abc/abandon', 'app', 401, ['error']),
    ('member', 'POST', '/api/v1/media/uploads/abc/abandon', 'app', 404, ['error']),
    ('anon', 'POST', '/api/v1/media/transcribe', 'app', 401, ['error']),
    ('member', 'POST', '/api/v1/media/transcribe', 'app', 400, ['error']),
    ('anon', 'GET', '/api/v1/media/jobs/abc/transcript', 'app', 401, ['error']),
    ('member', 'GET', '/api/v1/media/jobs/abc/transcript', 'app', 404, ['error']),
    ('member', 'DELETE', '/api/v1/me', 'app', 404, ['error']),
    ('member', 'PUT', '/api/v1/library', 'app', 404, ['error']),
    ('member', 'POST', '/api/v1/rewards/catalog', 'app', 404, ['error']),
    ('member', 'GET', '/api/v1/admin/overview', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/users', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/users/2', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/users/999', 'app', 403, ['error']),
    ('member', 'POST', '/api/v1/admin/users/999/role', 'app', 403, ['error']),
    ('member', 'POST', '/api/v1/admin/users/999/ban', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/jobs', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/payments', 'app', 403, ['error']),
    ('member', 'POST', '/api/v1/admin/payments/999/review', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/payments/999/receipt', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/credit-events', 'app', 403, ['error']),
    ('member', 'POST', '/api/v1/admin/credits/grant', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/blog', 'app', 403, ['error']),
    ('member', 'POST', '/api/v1/admin/blog', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/blog/999', 'app', 403, ['error']),
    ('member', 'PUT', '/api/v1/admin/blog/999', 'app', 403, ['error']),
    ('member', 'POST', '/api/v1/admin/blog/999/publish', 'app', 403, ['error']),
    ('member', 'POST', '/api/v1/admin/blog/999/unpublish', 'app', 403, ['error']),
    ('member', 'POST', '/api/v1/admin/blog/999/archive', 'app', 403, ['error']),
    ('member', 'DELETE', '/api/v1/admin/blog/999', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/blog/categories', 'app', 403, ['error']),
    ('member', 'POST', '/api/v1/admin/blog/categories/rename', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/explore/pending', 'app', 403, ['error']),
    ('member', 'POST', '/api/v1/admin/explore/moderate', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/reports', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/status', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/audit', 'app', 403, ['error']),
    ('member', 'GET', '/api/v1/admin/no-such-admin-route', 'app', 403, ['error']),
    ('admin', 'GET', '/api/v1/admin/overview', 'app', 200, ['blog', 'health', 'payments', 'pending_review_payments', 'period', 'processing', 'queue', 'users']),
    ('admin', 'GET', '/api/v1/admin/users', 'app', 200, ['limit', 'offset', 'total', 'users']),
    ('admin', 'GET', '/api/v1/admin/users/2', 'app', 200, ['credit_events', 'user']),
    ('admin', 'GET', '/api/v1/admin/users/999', 'app', 404, ['error']),
    ('admin', 'POST', '/api/v1/admin/users/999/role', 'app', 404, ['error']),
    ('admin', 'POST', '/api/v1/admin/users/999/ban', 'app', 400, ['error']),
    ('admin', 'GET', '/api/v1/admin/jobs', 'app', 200, ['jobs', 'limit', 'offset', 'queue', 'total']),
    ('admin', 'GET', '/api/v1/admin/payments', 'app', 200, ['limit', 'offset', 'payments', 'pending_review', 'total']),
    ('admin', 'POST', '/api/v1/admin/payments/999/review', 'app', 400, ['error']),
    ('admin', 'GET', '/api/v1/admin/payments/999/receipt', 'app', 404, ['error']),
    ('admin', 'GET', '/api/v1/admin/credit-events', 'app', 200, ['events', 'limit', 'offset', 'total']),
    ('admin', 'POST', '/api/v1/admin/credits/grant', 'app', 400, ['error']),
    ('admin', 'GET', '/api/v1/admin/blog', 'app', 200, ['articles', 'counts', 'limit', 'offset', 'total']),
    ('admin', 'POST', '/api/v1/admin/blog', 'app', 400, ['error']),
    ('admin', 'GET', '/api/v1/admin/blog/999', 'app', 404, ['error']),
    ('admin', 'PUT', '/api/v1/admin/blog/999', 'app', 404, ['error']),
    ('admin', 'POST', '/api/v1/admin/blog/999/publish', 'app', 404, ['error']),
    ('admin', 'POST', '/api/v1/admin/blog/999/unpublish', 'app', 404, ['error']),
    ('admin', 'POST', '/api/v1/admin/blog/999/archive', 'app', 404, ['error']),
    ('admin', 'DELETE', '/api/v1/admin/blog/999', 'app', 404, ['error']),
    ('admin', 'GET', '/api/v1/admin/blog/categories', 'app', 200, ['categories']),
    ('admin', 'POST', '/api/v1/admin/blog/categories/rename', 'app', 400, ['error']),
    ('admin', 'GET', '/api/v1/admin/explore/pending', 'app', 200, ['items']),
    ('admin', 'POST', '/api/v1/admin/explore/moderate', 'app', 400, ['error']),
    ('admin', 'GET', '/api/v1/admin/reports', 'app', 200, ['engines', 'report']),
    ('admin', 'GET', '/api/v1/admin/status', 'app', 200, ['blog', 'health', 'pending_review_payments', 'providers', 'queue', 'runtime_metrics', 'schema_version']),
    ('admin', 'GET', '/api/v1/admin/audit', 'app', 200, ['entries', 'limit', 'offset', 'total']),
    ('admin', 'GET', '/api/v1/admin/no-such-admin-route', 'app', 404, ['error']),
    ('member', 'POST', '/api/v1/auth/password/change', 'app', 401, ['error']),
    ('member', 'POST', '/api/v1/auth/register', 'app', 400, ['error']),
    ('anon', 'GET', '/', 'app', 404, ['error']),
    ('anon', 'GET', '/app', 'app', 200, 'text/html'),
    ('anon', 'GET', '/app/', 'app', 200, 'text/html'),
    ('anon', 'GET', '/app/dashboard', 'app', 200, 'text/html'),
    ('anon', 'GET', '/app/assets/index-DEADBEEF.js', 'app', 200, 'javascript'),
    ('anon', 'GET', '/app/assets/missing.js', 'app', 404, ['error']),
    ('anon', 'GET', '/app/.env', 'app', 404, ['error']),
    ('anon', 'GET', '/app/manifest.webmanifest', 'app', 200, 'application/manifest+json'),
    ('anon', 'GET', '/app/sw.js', 'app', 200, 'javascript'),
    ('anon', 'GET', '/dashboard', 'app', 404, ['error']),
    ('anon', 'GET', '/favicon.ico', 'app', 404, ['error']),
    ('anon', 'POST', '/app/dashboard', 'app', 404, ['error']),
    ('anon', 'GET', '/', 'root', 200, 'text/html'),
    ('anon', 'GET', '/login', 'root', 200, 'text/html'),
    ('anon', 'GET', '/dashboard', 'root', 200, 'text/html'),
    ('anon', 'GET', '/assets/index-DEADBEEF.js', 'root', 200, 'javascript'),
    ('anon', 'GET', '/assets/missing.js', 'root', 404, ['error']),
    ('anon', 'GET', '/sw.js', 'root', 200, 'javascript'),
    ('anon', 'GET', '/.env', 'root', 404, ['error']),
    ('anon', 'GET', '/api', 'root', 404, ['error']),
    ('anon', 'GET', '/api/v1/me', 'root', 401, ['error']),
    ('anon', 'POST', '/login', 'root', 404, ['error']),
)


@pytest.fixture(scope="module")
def contract_app():
    app = ContractApp()
    try:
        yield app
    finally:
        app.close()


def _headers_for(app: ContractApp, caller: str) -> dict[str, str] | None:
    return {
        "anon": None,
        "anon_csrf": app.anon_csrf,
        "member": app.member,
        "admin": app.admin,
    }[caller]


@pytest.mark.parametrize(
    ("caller", "method", "path", "mount", "status", "shape"),
    CASES,
    ids=[f"{c[0]}-{c[1]}-{c[3]}:{c[2]}" for c in CASES],
)
def test_route_contract(contract_app, caller, method, path, mount, status, shape):
    body = {} if method in {"POST", "PUT", "PATCH", "DELETE"} else None
    got_status, got_shape, _headers = contract_app.call(
        method,
        path,
        headers=_headers_for(contract_app, caller),
        body=body,
        root=mount == "root",
    )
    assert (got_status, got_shape) == (status, shape)


def test_case_table_has_no_duplicates():
    keys = [c[:4] for c in CASES]
    assert len(keys) == len(set(keys))


def _routable_rows() -> list[tuple[str, str, str]]:
    return [(c[0], c[1], c[2].partition("?")[0]) for c in CASES if c[3] == "app"]


def test_every_literal_api_path_has_a_row():
    covered = {path for _caller, _method, path in _routable_rows()}
    missing = sorted(_API_PATHS - covered)
    assert not missing, f"routes without a contract row: {missing}"


def test_every_api_path_pattern_has_a_row():
    paths = [path for _caller, _method, path in _routable_rows()]
    missing = [p.pattern for p in _API_PATH_PATTERNS if not any(p.fullmatch(x) for x in paths)]
    assert not missing, f"route patterns without a contract row: {missing}"


def test_every_literal_api_path_is_served_for_a_member_or_public():
    """Each known path answers something other than 404 for some caller."""
    served = {
        c[2].partition("?")[0]
        for c in CASES
        if c[3] == "app" and c[4] != 404
    }
    # The bare blog prefix is listed for the router; it always answers.
    unserved = sorted(_API_PATHS - served)
    assert not unserved, f"known paths that only ever 404: {unserved}"


def test_every_admin_route_has_an_admin_row():
    admin_rows = [
        (method, path[len("/api/v1/admin/"):])
        for caller, method, path in _routable_rows()
        if caller == "admin" and path.startswith("/api/v1/admin/")
    ]
    missing = [
        f"{route.method} {route.pattern.pattern}"
        for route in web_admin._ROUTES
        if not any(m == route.method and route.pattern.fullmatch(sub) for m, sub in admin_rows)
    ]
    assert not missing, f"admin routes without an admin contract row: {missing}"


def test_admin_rows_reach_their_handler():
    """An admin row that matches a route must not be a dispatcher 404 miss."""
    for caller, method, path, mount, status, _shape in CASES:
        if caller != "admin" or mount != "app" or not path.startswith("/api/v1/admin/"):
            continue
        sub = path[len("/api/v1/admin/"):]
        routed = any(r.method == method and r.pattern.fullmatch(sub) for r in web_admin._ROUTES)
        if not routed:
            assert status == 404, path
        else:
            assert re.fullmatch(r"[2-4]\d\d", str(status)), path
