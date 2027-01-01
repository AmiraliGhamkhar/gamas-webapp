# Features

Gamas is a standalone web application and installable PWA. The Python WSGI
server exposes same-origin, cookie-authenticated APIs, and the durable booklet
and media worker (`python -m gamas.job_worker`) runs as a separately supervised
process.

## Study workspaces and ingestion

- **Any input to booklet**: queue source-grounded study booklets from pasted
  text, uploaded documents (`PDF`, `DOCX`, `PPTX`, including narrated decks),
  or audio and video recordings.
- **Server-side media transcription (`/app/media`)**: upload audio or video for
  server-side ASR (`gamas/asr/`) with retention and privacy controls, then edit
  the transcript or send it straight into the booklet pipeline. See
  [Media, privacy and retention](../ARCHITECTURE.md#media-privacy-and-retention).
- **Browser-local transcription (TinyASR at `/transcribe` and `/app/tinyasr`)**:
  transcribe audio, video, or microphone input directly in the browser with
  client-side model storage and integrity checks. Raw audio/video never leaves
  the device on this path; only the edited text and booklet settings are
  submitted if the user queues a booklet. See [TinyASR](TINYASR.md).
- **Booklet pipeline, Studio, and Editor**: generates source-grounded booklets
  via the planning, Global Outline, and verification pipeline, producing
  private owner-scoped PDF and DOCX artifacts. Durable jobs track credit
  reservations, leases, heartbeats, retries, cancellation, and restart
  recovery. Users can read and inspect packs in **Booklet Studio**
  (`/app/booklets/:packId`) and make lossless, versioned edits in **Booklet
  Editor** (`/app/booklets/:packId/edit`).
- **Quiz and review**: practice quiz questions from a Study Pack or legacy
  library group, track answers, highlight sections, and privately download
  stored artifacts.

## Account, billing, and rewards

Web accounts authenticate with `HttpOnly` session cookies and CSRF-protected
mutations, with email OTP verification and password recovery. The application
includes a credit ledger, server-priced plans, dedicated checkout (`/checkout`)
including card-to-card receipt submission and admin payment review, referral
attribution during registration, and reward redemption. Historical account IDs
and payment/referral records remain preserved through the canonical identity
bridge.

## Public site, Explore, blog, and administration

- **Public site and PWA**: marketing pages, pricing, FAQ, public blog/journal
  CMS, dedicated maintenance (`/maintenance`) and 404 screens, offline fallback
  support, and the **Obsidian & Tangerine** dark-first UI with a runtime
  dark/light toggle.
- **Explore**: continuous academic question feed with reward interactions.
- **Administration (`/admin`)**: role-gated screens for overview metrics,
  users, jobs, payment review, credits, blog editing, Explore moderation,
  reports, system status, and audit logs. Server-side ownership and role checks
  remain authoritative.
