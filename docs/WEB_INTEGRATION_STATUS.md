# Standalone web integration status

> Describes the browser-local path only. Server transcription at `/app/media` was added later; see [data flows](../ARCHITECTURE.md#media-privacy-and-retention).

The React/Vite frontend and the Python WSGI API form an independent web application. `API_CONTRACT.md` describes the same-origin routes. Private API requests authenticate only through opaque web-session cookies and CSRF-protected mutations. There is no Telegram WebApp SDK, `initData` header, bot runtime or Telegram-backed login path.

## Connected features

- **Account and identity:** registration, login/logout, session restoration, email OTP verification, password recovery/change, role-based admin access and web referral attribution. Legacy identity rows are preserved as historical ownership metadata; see [Identity preservation](IDENTITY_TRANSITION.md).
- **Study:** browser TinyASR plus edited transcript submission to the durable booklet queue; source-grounded generation, PDF/DOCX artifacts and owner-scoped Library downloads. The backend queue receives text/settings, never raw audio/video.
- **Learning:** private quiz/review, Explore feed and rewards.
- **Billing:** server-priced plans, payment history, payment callbacks, idempotent ledger/credit operations and admin payment review.
- **Content/admin:** public CMS articles and authenticated admin screens for the capabilities exposed by the web API.
- **Backend:** `gamas.webapp_api` is the HTTP boundary; persistence remains in `db_*` repositories; `job_service` and `job_worker` are independent of WSGI request handling.

## TinyASR boundary

`web/src/tinyasr/` and `web/src/features/tinyasr/` implement local browser recognition. Media decoding/resampling and inference happen in browser workers; model storage and integrity checks are client-side. Raw audio/video is not uploaded to the server for transcription, and no server STT queue is exposed. Details and licensing notes are in [TinyASR](TINYASR.md).

The automated suite covers client-side storage, download/integrity handling and UI contracts. Real-browser OPFS, AudioWorklet, WASM, threading, resumption and transcription-accuracy checks still require desktop/mobile deployment verification.

## Operational boundary

Build the frontend with `cd web && npm ci && npm run build`. Serve `passenger_wsgi.py` under a WSGI host and run `python -m gamas.job_worker` as a separate supervised service. WSGI does not execute queued work. Configure OTP, LLM and payment providers according to [Configuration](CONFIGURATION.md) and [Deployment](DEPLOYMENT.md).

Legacy audit/status documents in `docs/archive/` and older migration notes are historical snapshots; the source code, `API_CONTRACT.md` and current deployment guides define current behavior.
