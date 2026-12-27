# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Existing codebase. React 18 + Vite + TypeScript + Tailwind CSS in `web/`,
served by a Python WSGI API (`gamas/`) with SQLite persistence and a separately
supervised booklet worker. The frontend is the surface being designed; visual
work never touches `web/src/services` or the API contract.

## Users

University students across many fields, not only medicine. They arrive with
material they already have — a lecture PDF, a slide deck, a recorded lecture, a
chapter of notes — and they are usually working through it under time pressure,
on a laptop, with a syllabus deadline or an exam date somewhere behind it.

Secondary audience: teachers and study groups who want the same material turned
into review questions, and the small set of community members who publish
questions into Explore.

## Product Purpose

Gamas is one study workspace where many different kinds of source material
collapse into the same two outputs: a **source-grounded study booklet** and
**review questions**. The user brings a PDF, a slide deck, an audio or video
lecture, an image, or plain text; Gamas reads it, plans it, writes a booklet
whose claims are traceable to the source, and generates questions for review.

Success means the user leaves with material they can actually revise from —
not a generic summary — and can see, for every answer, where it came from.

## Positioning

**One workspace, many inputs.** Every input type converges on one study
pipeline and one review loop, so the workspace is chosen once and then reused
for the whole course. Competitors typically own one format each (PDF here,
audio there) and break the loop between "read my material" and "test myself".

Two supporting positions, confirmed but not the headline:

- **Privacy-first.** TinyASR transcribes Persian and English speech entirely in
  the browser; the audio never leaves the device unless the user explicitly
  uploads it through the separate `/app/media` flow.
- **Provenance over polish.** Every booklet claim and every generated answer
  cites the source it came from. This is the product's proof, and the interface
  has to make that visible rather than bury it.

## Operating Context

- Desktop is the primary surface; mobile matters for the "review on the go" and
  "record a lecture in class" moments. The app is a PWA and installs.
- The interface is Persian-first and right-to-left, with an English variant of
  the public site at `/en`.
- Study material is dense: PDFs, slide decks, transcripts, long booklets and
  question lists. Reading comfort and scanability beat decoration.
- The user is often mid-flow with a job already running — a booklet is queued,
  a transcription is decoding, a job is progressing. Progress and failure states
  are part of the normal screen, not edge cases.
- Money is in "credits" (اعتبار), an integer-second, lot-aware ledger. The
  wallet, pricing, rewards and referral surfaces are part of the product, not
  an afterthought.

## Capabilities and Constraints

Confirmed capabilities:

- Text booklet jobs, and any-input upload jobs (audio, video, presentations,
  documents with a text layer). Scanned PDFs are refused: there is no OCR.
- In-browser TinyASR transcription for microphone and local media files.
- Source-grounded booklet generation with a Global Outline pipeline, provider
  routing (Gemini, AvalAI, OpenRouter, generic OpenAI-compatible) and fallback.
- Review questions with answer tracking; private PDF/DOCX artifact download.
- Explore — a curated, scroll-snapped academic question feed with rewards.
- Credits, plans, payments, reward redemption, referrals, profile, support.
- Role-gated admin: blog editor, payment review, users, credits, job
  monitoring, reports.
- PWA install, offline shell, service-worker caching.

Constraints that shape design work:

- **Service and API contracts are frozen for visual work.** `web/src/services`
  and the API contract are not changed by a redesign.
- **RTL correctness is a correctness requirement, not a preference.** Persian
  numerals, Jalali dates, `bdi`/`dir="ltr"` for file names, emails and amounts,
  and mirrored directional icons.
- **No fabricated claims.** No invented user counts, testimonials, citations,
  benchmarks, results or university logos. Demonstration data must be labelled
  synthetic.
- **Privacy is stated plainly.** Copy explains what stays on device and what is
  uploaded, without hedging.
- Credit tariff is server-side and authoritative; client-supplied price or
  billing fields are never trusted.
- The app is Persian-first. Any visual system must survive RTL mirroring and
  Persian script, not be retrofitted to it.

## Brand Commitments

- The name **گاماس / Gamas** and the Persian-first product framing stay.
- The current visual identity — cream paper ground, brown-black ink, one
  burnt-orange accent, Lalezar display over Vazirmatn text, the ECG pulse
  motif, the warm-paper/beams/glass/key/paper registers — is **not** a binding
  commitment. It is the incumbent look and the explicit anti-reference for the
  current redesign.
- No other brand commitment is confirmed. Typography, palette, illustration
  language, icon set, logo treatment and asset family are all open to replace.
- Existing generated assets (3D icon, emblem set, marketing photography) are
  reusable material, not sacred objects. They may be restyled, replaced or
  retired as the new world requires.

## Evidence on Hand

- Live application code and real Persian UI copy in `web/src` — the actual
  product surface, the most reliable evidence of what the product does.
- `web/DESIGN.md` — the incumbent visual law, its tokens, registers and
  anti-slop checklist. This is the anti-reference, not the target.
- `docs/redesign/*.jpg` — before/after screenshots of the previous redesign
  round, plus `docs/redesign/PLAN.md` describing it.
- `web/src/assets/ASSETS.md` — the exact prompts behind every generated brand
  asset, with regeneration-ready specifications.
- `docs/FEATURES.md`, `docs/BILLING.md`, `docs/TINYASR.md`, `docs/BOOKLET_DESIGN.md`,
  `ARCHITECTURE.md`, `API_CONTRACT.md` — product and system truth.
- No real user testimonials, usage analytics, or third-party press exist in the
  repository. None may be invented.

## Product Principles

1. **One workspace, many inputs.** Every input type must arrive at the same
   study material and the same review loop. The interface should make that
   convergence visible.
2. **Show the source.** Provenance is the product. If a user cannot see where an
   answer came from, the product failed.
3. **Dense is a feature.** This is a working surface, not a brochure. Respect
   the user's material and their screen real estate.
4. **Honest about state and cost.** Jobs take time and credits. Progress,
   failure and balance are stated plainly and early.
5. **Persian first, not translated.** The RTL layout is the native form; Latin
   text is the guest.

## Accessibility & Inclusion

- Body text at or above 4.5:1 contrast, large display text at or above 3:1, on
  every surface they appear on.
- 44px minimum interactive targets, visible focus on every control, full
  keyboard reachability, correct dialog semantics.
- `prefers-reduced-motion` respected by every animation.
- Persian numerals and Jalali dates throughout user-facing numbers and dates.
