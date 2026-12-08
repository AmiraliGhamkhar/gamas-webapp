# Progressive Web App

Gamas is an installable PWA. This guide is the canonical reference for what
"installable" means here, what works offline, and how caches and updates are
managed. The short version: **the shell and static build output are cached in
versioned caches, the public journal API is cached with a small network-first
policy, and everything else — auth, account data, wallet, payments, rewards,
admin, and the TinyASR model store — is never cached by the service worker.**

## Files

| File | Role |
| --- | --- |
| `miniapp/public/manifest.webmanifest` | Install metadata: Persian RTL, `standalone`, `/` start URL, maskable + any icons. |
| `miniapp/public/sw.js` | The service worker. Source of truth for cache policy. |
| `miniapp/public/offline.html` | Self-contained offline fallback (no external requests). |
| `miniapp/public/icons/` | `icon-192/512`, `icon-maskable-192/512`, `favicon-32.png` |
| `miniapp/public/apple-touch-icon.png` | 180×180 flattened icon for iOS. |
| `miniapp/src/pwa/` | Registration, update toast, offline banner, install offer. |
| `miniapp/scripts/build-sw.mjs` | Post-build validator + SW version stamp (`npm run build`). |

## Build-time guarantees

`npm run build` = `tsc -b && vite build && node scripts/build-sw.mjs`.
The stamper **fails the build** when:

- `dist/index.html`, `dist/offline.html`, `dist/manifest.webmanifest` or `dist/sw.js` is missing;
- the manifest is not installable (name, `start_url`, `scope`, standalone-like
  `display`, 192 + 512 icons, at least one maskable icon);
- any icon the manifest references is missing from dist.

It then hashes every dist file except `sw.js` and stamps that hash into
`dist/sw.js`. Any frontend change therefore changes the worker's bytes, which
is what makes browsers detect deploys.

## Registration and update flow

- The worker registers **only in production builds**, at scope `/`, after the page loads.
- It is installed without `skipWaiting()`; an open tab always runs one coherent build.
- When a deploy lands, the browser installs the new worker in the background.
  `src/pwa/register.ts` detects the waiting worker and the UI shows a
  "نسخهٔ تازهٔ گاماس آماده است" toast. Only after the user taps **به‌روزرسانی**
  does the page post `SKIP_WAITING`; the new worker activates, `activate`
  deletes every `gamas-*` cache from older versions, and the page reloads.
- First-time installers see no toast: nothing calls the update hook while
  `navigator.serviceWorker.controller` is unset.

## Cache policy

| Request | Handling | Written to cache |
| --- | --- | --- |
| Navigations (`mode: navigate`) | Network first with an 8 s timeout; on failure, precached shell (`/`), then `offline.html` | Shell only via install-time precache (never per-URL) |
| `/assets/*` (content-hashed) | Cache first | Yes (`gamas-assets-<v>`); cache is dropped wholesale on deploy |
| Small static files (icons, fonts, manifest, …) | Stale-while-revalidate | `gamas-assets-<v>` |
| `GET /api/v1/blog*` (list, detail, taxonomy) | Network first with an 8 s timeout; cache fallback; 40-entry cap | `gamas-blog-<v>`, **only** if status 200, explicitly `Cache-Control: public`, no `Set-Cookie`, no `no-store`/`private`, and `Vary` excludes `Cookie` |
| Everything else under `/api/` (auth, me, subscription, credits, payments, rewards, admin, jobs, …) | **Network only**, never read from or written to any cache | Never |
| `/tinyasr/*` and model-looking files (`.tzf(.gz)`, `.onnx`, `.wasm`) | **Network only** | Never |
| `Range` requests | Network only | Never |
| Anything cross-origin | Network only | Never |
| Mutations (non-GET) | Network only, never replayed | Never |

Static cache writes require status 200 and no `no-store` directive. Blog API writes additionally require an explicit `public` directive, reject `private`, reject `Set-Cookie`, and reject `Vary: Cookie`; responses that may depend on an authenticated session are never persisted. Old `gamas-*` caches are deleted on `activate`, so storage does not grow across deploys.

### Why TinyASR is excluded

TinyASR models and WASM artifacts are large (tens of MB) and already have a
dedicated, integrity-checked store in OPFS/IndexedDB with resumable,
cancellable, SHA-256-verified downloads ([TinyASR](TINYASR.md)). Duplicating
them into Cache Storage would waste disk and bandwidth for zero gain. The
service worker deliberately bypasses `/tinyasr/*`; model persistence,
resume-after-interruption and offline transcription (inference runs locally)
are entirely unaffected by PWA caching. Transcription works offline once the
model is installed.

### Why private data is excluded

Sessions live in an HttpOnly cookie; the browser may evict Cache Storage at
any time. Authenticated HTML/JSON persisted there would outlive the session
and could leak account data to anyone sharing the device. Payments
(`/api/v1/me/payments*`) and auth routes are always network-only, and
financially sensitive POSTs (`/verify`, `/redeem`, bookings) are never
auto-replayed; idempotency keys on payment/reward endpoints are the
server-side safeguard, not the cache.

## Offline behavior

- **Cold start offline, never visited before:** the browser cannot fetch
  anything; the navigation falls back to the precached `offline.html`
  (or a branded 503 if even that is missing).
- **Cold start offline, previously visited:** the shell, CSS/JS and the
  public journal render from cache; private screens fail their API calls and
  show the existing error states with retry.
- **Offline indicator:** `PwaControls` listens to `online`/`offline` and shows
  a persistent banner while disconnected; nothing about the session is cached,
  so reconnection never shows stale account data — the next request revalidates.
- **Jobs:** job status polling resumes naturally on reconnection; the web
  client never replays a mutation on its own.

## Installation UX

Implemented in `src/pwa/useInstallPrompt.ts` + `PwaControls.tsx`:

| Platform | Behavior |
| --- | --- |
| Android Chrome | `beforeinstallprompt` is captured; an in-app "نصب گاماس" card fires the native prompt. |
| Desktop Chrome / Edge | Same flow; install icon behavior is unchanged. |
| iOS Safari (and Chrome/Firefox/Edge on iOS) | **Never fires `beforeinstallprompt`.** The card shows manual instructions: Share → "Add to Home Screen". iOS ≥ 16.4 is recommended; earlier versions lack full PWA support and may evict site data after ~7 days of disuse (the TinyASR model store in OPFS/IndexedDB is subject to the same eviction — reopen the app periodically). |
| Firefox desktop | No install flow exists; no prompt is shown. |
| Already installed / `display-mode: standalone` | Nothing is shown; `appinstalled` withdraws the card. |

Installation detection reads `display-mode` media queries (with
`navigator.standalone` as the iOS fallback) and never fabricates a prompt the
browser does not offer.

## Deployment checklist

1. `cd miniapp && npm ci && npm run build` — the build must end with
   `[build-sw] service worker stamped with version …`.
2. Deploy `miniapp/dist/` as the root SPA (see [Deployment](DEPLOYMENT.md)).
   The Python layer publishes `sw.js` and `manifest.webmanifest` with
   `Cache-Control: no-store` and the correct content types; hashed assets
   under `/assets/` are immutable.
3. Serve over **HTTPS** — service workers require a secure context (localhost is exempt).
4. Verify: DevTools → Application → Manifest (installable, no errors),
   Application → Service Worker (activated), then Lighthouse → PWA.
5. For TinyASR, either copy `miniapp/public/tinyasr/` into `dist/tinyasr/`
   (served by the SPA layer since the suffix allowlist includes `.wasm`/`.tzf`/`.gz`)
   or point `VITE_TINYASR_MODEL_BASE_URL` / `VITE_TINYASR_WASM_BASE_URL` at an
   HTTPS origin — the origin should send `Accept-Ranges: bytes` so interrupted
   model downloads can resume. Keep models off the SW cache either way.
6. **Cross-origin isolation** (COOP/COEP) for the multi-threaded WASM build is
   an operator concern at the proxy; without it the app uses single-threaded
   TinyASR automatically. The PWA service worker does not add these headers.

## Troubleshooting

- **Update seems stuck:** close all tabs of the site, reopen, or
  DevTools → Application → Service Workers → "Update on reload" / "Unregister".
- **Stale shell after a deploy:** expected only until the new worker activates;
  the toast must be tapped (or all tabs closed) for the switch. `activate`
  removes the old `gamas-*` caches, so a reload always converges.
- **`miniapp_not_built` (503):** `dist/` is missing or not deployed — run the
  build and redeploy; the stamper guarantees manifest/sw consistency or fails loudly.
- **Icons look wrong on Android:** the maskable icons keep the artwork inside
  the 80% safe zone; regenerate them together from the monogram if the brand changes.

## Test coverage

`miniapp/src/test/pwa_*.test.ts(x)`:

- `pwa_manifest.test.ts` — manifest fields, icon dimensions (parsed from PNG bytes), HTML linkage.
- `pwa_service_worker.test.ts` — evaluates the real `public/sw.js` in a vm: precache, `activate` cache eviction, SKIP_WAITING, cross-origin/TinyASR/`Range`/non-GET bypass, private-API passthrough, blog network-first + fallback, private/no-store/Set-Cookie/`Vary: Cookie` cache refusal, offline navigation fallback, hashed-asset reuse.
- `pwa_build_sw.test.ts` — dist validator and version stamp determinism.
- `pwa_register.test.ts` — prod-only registration, waiting-worker detection, update hand-off.
- `pwa_controls.test.tsx` — offline banner, native + iOS install offer, update toast.

`tests/test_pwa_static.py` — the WSGI deployment publishes the manifest
(`application/manifest+json`, `no-store`), `sw.js` (`no-store`), icons, the
offline fallback, and the TinyASR static set, and never degrades the API/static
split ([Testing](TESTING.md)).
