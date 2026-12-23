# Troubleshooting

## Startup and deployment

| Symptom | Check |
| --- | --- |
| WSGI shows a 500 page or the SPA fails on a deep link | Confirm `web/dist` exists, the host mounts `passenger_wsgi.py` at `/`, and rewrite/fallback rules preserve same-origin `/api/v1/*` requests. |
| Private API returns `401` | Sign in again; confirm the browser sends the `gamas_session` cookie and requests use the same HTTPS origin. |
| Mutations return `403 csrf` | Refresh the web session endpoint and send the current `gamas_csrf` cookie value in `X-CSRF-Token`. Avoid cross-origin API hosting unless cookies/CSRF are deliberately configured. |
| Admin routes return `403` | Grant an appropriate role using an existing super-admin account, or configure the web account's internal ID in `ADMIN_IDS`. Do not use legacy Telegram IDs. |
| Worker service exits immediately | Inspect worker logs, `.env`, database path/permissions and the worker lock. Use `python -m gamas.job_worker --once` with an isolated test DB for a non-production smoke test. |
| Jobs remain queued | Confirm the standalone worker is running against the same `DB_PATH` and private storage roots as WSGI; inspect queue capacity, provider health and expired leases. |
| Job fails with provider error | Check configured Gemini/AvalAI/OpenRouter routes, credentials, provider limits and network reachability. Raw audio/video is not accepted by this queue. |
| A client gets `404` from `/api/v1/media/*` | Server transcription was removed. Rebuild and redeploy the frontend; transcription runs in the browser. |
| Audio file fails to decode or is too large | TinyASR depends on browser codecs and limits files to 64 MiB / one hour. See [TinyASR](TINYASR.md#media-bounds-and-codec-compatibility). |
| OTP verification/recovery returns `delivery_unavailable` | Configure `GAMAS_OTP_PROVIDER` and its SMTP/HTTP settings; development outbox is not accepted in production. |
| Payment status is unresolved | Use the authenticated payment history/details and retry verification through the supported flow; callback query parameters alone are never proof of payment. |

Run `python scripts/cpanel_preflight.py --offline` for runtime/configuration diagnostics. The preflight does not contact Telegram services.
