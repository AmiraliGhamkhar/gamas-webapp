# Features

This page describes the standalone Gamas web application. The web server exposes same-origin, cookie-authenticated APIs; the booklet worker is supervised separately.

## Study workspaces

- Paste study text and queue a booklet. The web app has no document (PDF/DOCX/PPTX) upload.
- Create source-grounded booklets using the planning and Global Outline pipeline. Generated PDF/DOCX artifacts are private and owner-scoped. Durable jobs retain admission/credit reservations, leases, heartbeats, retries, cancellation and restart recovery.
- Review quiz questions from a Study Pack or legacy library group, track answers, and privately download stored artifacts.
- Transcribe an audio/video file (up to 64 MiB and one hour) or the microphone with TinyASR in the browser, edit the transcript, and optionally submit that text for a booklet. Audio/video is never uploaded; the submitted text, its title (which can default to the file name) and the settings are. See [Media, privacy and retention](../ARCHITECTURE.md#media-privacy-and-retention) and [TinyASR](TINYASR.md).

## Account, billing and rewards

Web accounts authenticate with HttpOnly session cookies and CSRF-protected mutations. The application includes credit/ledger history, plans and payments, manual payment review, referral attribution during registration, reward redemption and user support. Historical account IDs and payment/referral records remain preserved; no destructive identity rewrite is part of removing the old transport.

## Explore, blog and administration

Explore serves curated questions and reward interactions. Public CMS articles render on the public site; role-gated admin routes support blog editing, payment review, users, credits, job monitoring and reports where implemented. Server-side ownership and role checks remain authoritative.

## Document and booklet pipeline

The booklet pipeline routes to Gemini, AvalAI and OpenRouter, preserves configured provider fallback, and uses source-based planning, outline, synthesis and verification stages. PDF/DOCX rendering, terminology normalization, quiz/review generation and private artifact persistence remain reusable backend services. See [Booklet pipeline](BOOKLET_PIPELINE.md), [Providers](PROVIDERS.md) and [API contract](../API_CONTRACT.md).
