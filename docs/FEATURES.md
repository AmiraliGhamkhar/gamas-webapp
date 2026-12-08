# Features

This page describes the standalone Gamas web application. The web server exposes same-origin, cookie-authenticated APIs; the booklet worker is supervised separately.

## Study workspaces

- Paste text or upload supported PDF, DOCX or PPTX study documents. Document extraction preserves reusable text and slide/speaker-note content; scanned/image-only PDFs are not OCRed.
- Create source-grounded booklets using the planning and Global Outline pipeline. Generated PDF/DOCX artifacts are private and owner-scoped. Durable jobs retain admission/credit reservations, leases, heartbeats, retries, cancellation and restart recovery.
- Review quiz questions from a Study Pack or legacy library group, track answers, and privately download stored artifacts.
- Use TinyASR through its client-side browser path. Raw audio/video is not sent to the server for transcription, and no server STT queue accepts those uploads.

## Account, billing and rewards

Web accounts authenticate with HttpOnly session cookies and CSRF-protected mutations. The application includes credit/ledger history, plans and payments, manual payment review, referral attribution during registration, reward redemption and user support. Historical account IDs and payment/referral records remain preserved; no destructive identity rewrite is part of removing the old transport.

## Explore, blog and administration

Explore serves curated questions and reward interactions. Public CMS articles render on the public site; role-gated admin routes support blog editing, payment review, users, credits, job monitoring and reports where implemented. Server-side ownership and role checks remain authoritative.

## Document and booklet pipeline

The booklet pipeline routes to Gemini, AvalAI and OpenRouter, preserves configured provider fallback, and uses source-based planning, outline, synthesis and verification stages. PDF/DOCX rendering, terminology normalization, extraction, quiz/review generation and private artifact persistence remain reusable backend services. See [Booklet pipeline](BOOKLET_PIPELINE.md), [Providers](PROVIDERS.md) and [API contract](../API_CONTRACT.md).
