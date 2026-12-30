# Frontend architecture audit

Audit date: 2026-12-14. Source root: `web/src/` (React 18, TypeScript, Vite).

## Component and module tree

```text
main.tsx → App.tsx → app/WebApp.tsx
├── auth/ (AuthContext, RequireAuth)
├── layouts/ (PublicLayout)
├── pages/
│   ├── public: HomePage, InformationPages, BlogPages
│   ├── app: AppLayout, DashboardPage, ProfilePage, ReferralsPage,
│   │        RewardsPage, StudyPages, WalletPage
│   ├── auth: AuthPages
│   └── admin: AdminLayout and Admin* pages
├── features/ (editor, explore, library, media, payments, review, tinyasr, wallet)
├── ui/ (shared primitives, navigation, command palette, visual primitives)
├── services/ (apiClient, API operations, contracts, job contract, blog)
├── lib/ (formatting, markdown, navigation, SEO, sharing, async/countdown hooks)
├── pwa/ (registration, install/online hooks and controls)
└── tinyasr/ (browser-local model/runtime, download, worker, persistence, media)
```

`WebApp` is the route/composition boundary. Auth context supplies the current
session and login/logout actions; route guards handle protected views. Pages
and feature components own most view-specific state. Reusable asynchronous
state is occasionally centralized through hooks, while several data-heavy pages
still implement loading, cancellation/polling, mutation and rendering together.

## Largest source files

Measured with `wc -l` on 2026-12-14; values include comments and whitespace.

| File | Lines | Main responsibilities |
|---|---:|---|
| `pages/app/WalletPage.tsx` | 767 | wallet balance/history, checkout selection, payment status and UI |
| `services/contracts.ts` | 720 | shared response/request data shapes |
| `tinyasr/session.ts` | 680 | browser-local transcription session lifecycle |
| `features/library/LibraryTab.tsx` | 662 | library fetches, filtering, polling, actions and list rendering |
| `features/tinyasr/TinyAsrTranscribePage.tsx` | 504 | transcription workflow state and page UI |
| `ui/primitives.tsx` | 486 | shared reusable UI primitives |
| `features/review/ReviewTab.tsx` | 468 | review data and interaction workflow |
| `pages/admin/AdminBlogEditorPage.tsx` | 443 | blog editor state, persistence and rendering |
| `pages/auth/AuthPages.tsx` | 438 | login/registration/recovery views and forms |

The first refactoring candidates are the wallet, library, transcription,
review, and blog editor pages: they combine substantial state and rendering.
A split should be preceded by behaviour-characterization tests, then performed
one component per isolated change. This audit does not itself change them.

## State and data access

- Server/session identity is provided by `auth/AuthContext.tsx`; API-level
  unauthorized responses can notify the session through the central client.
- Page-local state uses React state/effects; reusable local async state and
  timers live in `lib/useAsync.ts` and `lib/useCountdown.ts`. TinyASR uses
  IndexedDB/browser APIs, worker messaging and dedicated runtime/session
  modules; it is not server API data fetching.
- HTTP API calls are mediated by `services/apiClient.ts` and higher-level
  wrappers in `services/api.ts`, `services/blog.ts`, and feature code. The
  client centralizes credentials, CSRF attachment, timeout/abort forwarding,
  HTTP error classification and downloads. The only direct `fetch` in the
  application source is the transport in `apiClient.ts`; `tinyasr/download.ts`
  accepts a fetch implementation for browser-local model downloads and should
  remain distinct from the authenticated GAMAS API transport.
- `services/contracts.ts` contains broad shared wire interfaces; `jobContract`
  separately describes job payload constraints. Backend route compatibility is
  guarded by the route-contract snapshot tests in the repository.

## Duplication and type/tooling observations

Likely extraction targets for future characterized refactors include repeated
loading/error/mutation presentation, list polling/cancellation, and locale-aware
Persian/RTL formatting. `lib/format.ts` is the existing shared formatting
boundary. Auth/session transport behavior is already centralized in
`ApiClient` and `AuthContext`; preserve their current callback, cookie, CSRF,
credentials and error semantics. Avoid broad extraction based only on textual
similarity because endpoint-specific status and user feedback differ.

`web/tsconfig.json` already enables TypeScript `strict: true`; it currently has
no additional explicit flags such as `noUncheckedIndexedAccess` or
`exactOptionalPropertyTypes`. A source scan found no `any`, `@ts-ignore`, or
`@ts-nocheck` usages under `src/` (two `any` assertions remain in service-worker
tests). ESLint is configured in `web/eslint.config.js` and runs in CI alongside
`tsc -b`, Vitest, and Vite build. Existing image asset
handling, including WebP and the generated asset pipeline, is outside the scope
of structural changes.

## Baseline

Before Phase 9 edits: `npm ci` succeeded; `npx tsc -b` succeeded; Vitest reported
23 files and **215 passing tests**; `npm run build` succeeded. `du -sh dist`
reported **2.1M** (the prior Phase 8 log rounds this build to 2.0 MB). npm reported
6 existing audit findings (3 moderate, 1 high, 2 critical); dependencies were
not changed during this audit.
