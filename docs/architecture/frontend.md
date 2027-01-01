# Frontend architecture

Updated: 2027-01-01 (post PR #56). Source root: `web/src/` (React 18, TypeScript,
Vite).

## Component and module tree

```text
web/public/theme-init.js (pre-paint theme bootstrap, CSP-safe)
main.tsx -> App.tsx -> app/WebApp.tsx
├── auth/ (AuthContext, RequireAuth)
├── layouts/ (PublicLayout)
├── pages/
│   ├── public: HomePage, InformationPages, BlogPages, CheckoutPage,
│   │           MaintenancePage, NotFoundPage
│   ├── app: AppLayout, DashboardPage, AiPage, ProfilePage, ReferralsPage,
│   │        RewardsPage, StudyPages (LibraryPage, BookletStudioPage,
│   │        BookletEditorPage, ExplorePage), WalletPage
│   ├── auth: AuthPages
│   └── admin: AdminLayout and Admin* pages
├── components/ (SiteFooter, GamasFeatureCarousel, features-section-demo-3,
│                ascii-art-demo-blocks, ui/* interactive & motion primitives)
├── features/ (editor, explore, library, media, payments, review, studio,
│              tinyasr, wallet)
├── hooks/ (use-outside-click)
├── ui/ (primitives, ToastProvider, navigation, command palette, hero3d, states)
├── services/ (apiClient, API operations, contracts, job contract, blog)
├── lib/ (formatting, markdown, navigation, SEO, sharing, utils, async/countdown hooks)
├── pwa/ (registration, install/online hooks and controls)
└── tinyasr/ (browser-local model/runtime, download, worker, persistence, media)
```

`WebApp` is the route and composition boundary, mounting public routes
(`/`, `/en`, `/features`, `/pricing`, `/faq`, `/blog`, `/blog/:slug`,
`/transcribe`, `/transcribe/models`, `/checkout`, `/maintenance`, `*` ->
`NotFoundPage`), auth routes (`/login`, `/register`, `/recovery`), the
authenticated workspace (`/app/*`, including `/app/booklets/:packId` for
`BookletStudioPage` and `/app/booklets/:packId/edit` for `BookletEditorPage`),
and admin routes (`/admin/*`). `AuthContext` supplies session state and
login/logout actions; `RequireAuth` enforces authenticated and admin-only
boundaries.

## Theme and visual bootstrap

- `web/public/theme-init.js` runs before first paint as an external script (so
  the CSP needs no `'unsafe-inline'`), reading `localStorage("gamas-theme")` and
  defaulting to dark (`Obsidian & Tangerine`).
- `components/ui/animated-theme-toggler.tsx` toggles between dark and light
  modes at runtime.
- `ui/ToastProvider.tsx` and `components/ui/alert-toast.tsx` provide global
  non-blocking feedback across pages.
- Visual tokens live in `web/src/index.css`, with hero-specific styling in
  `web/src/styles/hero-obsidian.css` and page stylesheets (`checkout.css`,
  `maintenance.css`, `not-found.css`). See `web/DESIGN.md` for the full token
  and contrast rules.

## Largest source files

Measured with `wc -l` on 2027-01-01 (excluding `web/src/test/`); values include
comments and whitespace.

| File | Lines | Main responsibilities |
|---|---:|---|
| `services/contracts.ts` | 1139 | shared API request/response wire shapes |
| `components/ui/GradientASCII.tsx` | 873 | procedural gradient ASCII canvas renderer |
| `components/ui/LiquidDrag.tsx` | 814 | interactive draggable showcase surface |
| `tinyasr/session.ts` | 680 | browser-local transcription session lifecycle |
| `features/library/LibraryTab.tsx` | 677 | library fetches, filtering, polling, actions, list UI |
| `components/features-section-demo-3.tsx` | 632 | public feature showcase section |
| `pages/app/WalletPage.tsx` | 572 | wallet balance/history, plan catalog, payment status |
| `ui/hero3d/gamasHeroScene.ts` | 568 | WebGL/3D hero scene controller |
| `features/media/MediaPage.tsx` | 565 | server-side audio/video/document ingestion UI |
| `services/api.ts` | 539 | typed API client wrappers |

## State and data access

- Server/session identity is provided by `auth/AuthContext.tsx`; API-level
  unauthorized responses notify the session through the central client.
- Page-local state uses React state/effects; reusable local async state and
  timers live in `lib/useAsync.ts` and `lib/useCountdown.ts`. TinyASR uses
  IndexedDB/browser APIs, worker messaging, and dedicated runtime/session
  modules rather than server API calls.
- HTTP API calls go through `services/apiClient.ts` and typed wrappers in
  `services/api.ts`, `services/blog.ts`, and feature modules. The client
  centralizes credentials, CSRF headers, timeout/abort forwarding, HTTP error
  classification, and downloads. The only direct `fetch` in application source
  is the transport in `apiClient.ts`; `tinyasr/download.ts` accepts a fetch
  implementation for browser-local model downloads and stays separate from the
  authenticated Gamas API transport.
- `services/contracts.ts` defines shared wire interfaces; `jobContract`
  describes job payload constraints. Backend route compatibility is guarded by
  route-contract snapshot tests.

## Tooling and quality gates

- `web/tsconfig.json` enables TypeScript `strict: true`.
- ESLint (`web/eslint.config.js`), `tsc -b`, Vitest (32 test files under
  `web/src/test/`, including `palette_contrast.test.ts`, `design_lint.test.ts`,
  `booklet_editor_completeness.test.tsx`, and `card_to_card.test.tsx`), and the
  Vite production build run in CI.
- Marketing and brand imagery ship as 2K WebP assets under `web/src/assets/`
  (documented in `web/src/assets/ASSETS.md`).
