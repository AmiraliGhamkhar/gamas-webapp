# Changelog

A short record of documentation and release-level changes. Detailed technical
behavior belongs in its canonical guide; historical implementation notes are
preserved in [the archived changelog](archive/CHANGELOG_HISTORY.md).

## Unreleased

- Routed public blog reads through a typed, configurable browser API client.
  Independent sessions and private web APIs remain unimplemented.
- Added a Stitch-inspired public React website and public blog routing; the
  independent application, authentication and administration remain unavailable.
- Passenger now serves the frontend at the domain root and does not start the
  bot; private API authentication remains Telegram-only.
- Added a blog article table and public published-only listing/detail API;
  authenticated authoring and administration remain unimplemented.
- Extracted transcript booklet generation/finalization into a transport-neutral
  service used by the bot. A durable web worker and jobs API are not yet available.
- Added internal identity mapping groundwork and backfilled legacy Telegram
  identities without changing existing ownership. Independent web authentication
  and account linking are not yet implemented.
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
