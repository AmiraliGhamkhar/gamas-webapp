# Changelog

A short record of documentation and release-level changes. Detailed technical
behavior belongs in its canonical guide; historical implementation notes are
preserved in [the archived changelog](archive/CHANGELOG_HISTORY.md).

## Unreleased

- Added local browser-based TinyASR Persian/English speech recognition. The
  model and WASM runtime are fetched once into OPFS/IndexedDB with SHA-256
  verification and resumable, cancellable downloads; audio/video is decoded and
  resampled in the browser and recognized in a Web Worker, so media never
  leaves the device. Includes a local model manager, transcript editor, local
  drafts and an honest booklet-generation state (no web job API exists). The
  GPL-3.0-or-later TinyASR artifacts are fetched at deploy time and never
  committed. See [TinyASR](TINYASR.md).
- Integrated the React frontend with the independent web backend. Browser
  sessions (register, login, logout, email OTP verification, password
  recovery, CSRF-protected mutations) replace Telegram `initData` as the
  web identity; historical Telegram account identities are unchanged. Every
  feature surface (dashboard, credits/plans, payments, referrals, study packs
  and downloads, review, explore, rewards redemption, jobs, blog, admin) is
  wired to the typed web API with loading/empty/error/unauthorized/expired
  states and server-authoritative values throughout.
- Added a blog article table and public published-only listing/detail API;
  authenticated authoring and administration remain unimplemented.
- Extracted transcript booklet generation/finalization into a transport-neutral
  service used by the bot. A durable web worker and jobs API are not yet available.
- Added internal identity mapping groundwork and backfilled legacy Telegram
  identities without changing existing ownership. Linking an existing Telegram
  account to a web account remains unimplemented.
- Mini App support/purchase links now route through the configured bot username;
  referral URLs use the bot's stable referral code so `/start ref_…` attribution
  works. Non-audio booklet builds reserve 600 seconds and refund the hold on
  failed delivery; their edited progress updates use the same milestones as
  audio booklets.
- Consolidated documentation ownership and navigation. Deployment now covers
  installation and first setup; operations owns updates, backups, monitoring,
  retention and host sizing. Provider routing and settings are explained in
  their respective canonical guides, with `.env.example` as the environment
  variable inventory.
