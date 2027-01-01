/*
 * Gamas service worker.
 *
 * Cache policy (see docs/PWA.md):
 *   - Shell + static build output: versioned caches, cache-first for hashed
 *     assets, network-first for navigations with an offline fallback.
 *   - Public blog JSON (`GET /api/v1/blog*`): network-first with a small,
 *     bounded cache. Updates flow to users; a brief offline window still
 *     renders the journal.
 *   - Everything else under /api/ (auth, private account data, payments,
 *     rewards, admin): strictly network-only. Never written to any cache.
 *   - TinyASR models/WASM (`/tinyasr/*`): network-only. The dedicated
 *     OPFS/IndexedDB model store remains the single source of truth and is
 *     never duplicated into Cache Storage.
 *   - Cross-origin responses: never cached (passthrough).
 *
 * Versioning: the build stamps the SW_VERSION placeholder below with a
 * content hash of dist (see web/scripts/build-sw.mjs), so every deploy
 * that changes the
 * frontend also changes this file's bytes, browsers detect the update, and
 * `activate` drops caches from older builds.
 *
 * Safety: the new worker never takes control until the page posts
 * "SKIP_WAITING" (the user confirmed the update toast), so a tab always runs
 * one coherent build.
 */
const SW_VERSION = "__GAMAS_SW_VERSION__";
const BUILD_ASSET_URLS = JSON.parse("__GAMAS_SW_ASSET_URLS__");
const SHELL_CACHE = `gamas-shell-${SW_VERSION}`;
const ASSET_CACHE = `gamas-assets-${SW_VERSION}`;
const BLOG_CACHE = `gamas-blog-${SW_VERSION}`;
const CURRENT_CACHES = [SHELL_CACHE, ASSET_CACHE, BLOG_CACHE];

const OFFLINE_URL = "/offline.html";
const SHELL_FALLBACK_URLS = ["/", "/index.html"];
// `/theme-init.js` is loaded by index.html before first paint, so it must be
// part of the offline shell too; otherwise an offline launch paints with the
// wrong theme (or blocks on a script that never arrives).
const PRECACHE_URLS = [
  "/",
  "/index.html",
  OFFLINE_URL,
  "/manifest.webmanifest",
  "/theme-init.js",
];

const STATIC_EXTENSIONS = /\.(?:png|jpe?g|webp|ico|svg|gif|woff2?|ttf|otf|webmanifest)$/i;
const MODEL_FILE = /\.(?:tzf|tpar|onnx|wasm)(?:\.gz)?$/i;
const NETWORK_TIMEOUT_MS = 8000;
const BLOG_CACHE_MAX_ENTRIES = 40;

function isLocalhost(hostname) {
  return hostname === "localhost" || hostname === "127.0.0.1" || hostname === "[::1]";
}

function blogCacheablePath(pathname) {
  return pathname === "/api/v1/blog" || pathname.startsWith("/api/v1/blog/");
}

function isTinyAsrPath(pathname) {
  return pathname.startsWith("/tinyasr/");
}

/** True when a response is safe to persist in Cache Storage. */
function cacheableResponse(response) {
  if (!response || response.status !== 200) return false;
  const cacheControl = (response.headers.get("cache-control") || "").toLowerCase();
  if (cacheControl.includes("no-store")) return false;
  // A response that sets cookies may carry a session — never persist it.
  if (response.headers.get("set-cookie")) return false;
  return true;
}

/** Blog JSON may be cached only when the server explicitly marks it public. */
function cacheablePublicBlogResponse(response) {
  if (!cacheableResponse(response)) return false;
  const directives = (response.headers.get("cache-control") || "")
    .toLowerCase()
    .split(",")
    .map((value) => value.trim());
  if (!directives.includes("public") || directives.includes("private")) return false;
  const vary = (response.headers.get("vary") || "")
    .split(",")
    .map((value) => value.trim().toLowerCase());
  return !vary.includes("cookie");
}

async function trimCache(cacheName, maxEntries) {
  const cache = await caches.open(cacheName);
  const keys = await cache.keys();
  if (keys.length <= maxEntries) return;
  const overflow = keys.slice(0, keys.length - maxEntries);
  await Promise.all(overflow.map((request) => cache.delete(request)));
}

/** Fetch with a bounded timeout (no caching side effects). */
async function fetchWithTimeout(request, timeoutMs) {
  let timer = null;
  try {
    const timeout = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error("network timeout")), timeoutMs);
    });
    return await Promise.race([fetch(request), timeout]);
  } finally {
    if (timer !== null) clearTimeout(timer);
  }
}

/** Network first with a bounded timeout; falls back to `cacheName`. */
async function networkFirst(request, cacheName, timeoutMs) {
  const cache = await caches.open(cacheName);
  let timer = null;
  try {
    const timeout = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error("network timeout")), timeoutMs);
    });
    const response = await Promise.race([fetch(request), timeout]);
    const cacheable = cacheName === BLOG_CACHE
      ? cacheablePublicBlogResponse(response)
      : cacheableResponse(response);
    if (cacheable) {
      await cache.put(request, response.clone());
      if (cacheName === BLOG_CACHE) {
        await trimCache(BLOG_CACHE, BLOG_CACHE_MAX_ENTRIES);
      }
    }
    return response;
  } catch (error) {
    const cached = await cache.match(request);
    if (cached) return cached;
    throw error;
  } finally {
    if (timer !== null) clearTimeout(timer);
  }
}

/** Cache first; on a miss, fetch and populate. */
async function cacheFirst(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);
  if (cached) return cached;
  const response = await fetch(request);
  if (cacheableResponse(response)) {
    await cache.put(request, response.clone());
  }
  return response;
}

/** Stale-while-revalidate for small, stable public files. */
async function staleWhileRevalidate(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);
  const refreshed = fetch(request)
    .then((response) => {
      if (cacheableResponse(response)) cache.put(request, response.clone());
      return response;
    })
    .catch(() => cached ?? Promise.reject(new Error("offline")));
  return cached ?? refreshed;
}

async function navigationResponse(request) {
  // The shell HTML is served no-store; always try the network first and only
  // fall back to the precached shell when the network cannot answer.
  try {
    return await fetchWithTimeout(request, NETWORK_TIMEOUT_MS);
  } catch {
    const cache = await caches.open(SHELL_CACHE);
    for (const url of [new URL(request.url).pathname, ...SHELL_FALLBACK_URLS]) {
      const cached = await cache.match(url);
      if (cached) return cached;
    }
    const offline = await cache.match(OFFLINE_URL);
    if (offline) return offline;
    return new Response("Offline", {
      status: 503,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const [shellCache, assetCache] = await Promise.all([
        caches.open(SHELL_CACHE),
        caches.open(ASSET_CACHE),
      ]);
      // Best-effort precache: a flaky install network must not wedge the
      // worker forever, but production builds always have these files.
      // Route /assets/* bundles into ASSET_CACHE so fetch() cacheFirst hits them.
      await Promise.allSettled([
        ...PRECACHE_URLS.map((url) => shellCache.add(url)),
        ...BUILD_ASSET_URLS.map((url) => assetCache.add(url)),
      ]);
    })(),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(
        names
          .filter((name) => name.startsWith("gamas-") && !CURRENT_CACHES.includes(name))
          .map((name) => caches.delete(name)),
      );
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("message", (event) => {
  const data = event.data;
  if (data && typeof data === "object" && data.type === "SKIP_WAITING") {
    self.skipWaiting();
  }
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return; // mutations: network only, never replayed

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return; // third-party: untouched

  const pathname = url.pathname;

  // TinyASR artifacts stay in OPFS/IndexedDB; never mirror them here.
  if (isTinyAsrPath(pathname) || MODEL_FILE.test(pathname)) return;

  // Range requests (media streaming) bypass the cache entirely.
  if (request.headers.get("range")) return;

  if (pathname.startsWith("/api/")) {
    // Even nominally public endpoints must not share a cached response when
    // the request carries credentials. This avoids a future auth-aware blog
    // response leaking between users through the origin-wide SW cache.
    // Browsers strip Cookie from Request.headers (so cookie isolation relies on
    // cacheablePublicBlogResponse()), while keeping this check preserves parity
    // with non-browser / mock harnesses.
    const carriesCredentials = request.headers.get("authorization") !== null ||
      request.headers.get("cookie") !== null;
    if (blogCacheablePath(pathname) && !carriesCredentials) {
      event.respondWith(networkFirst(request, BLOG_CACHE, NETWORK_TIMEOUT_MS));
    }
    // Every other API route (auth, account, wallet, payments, rewards,
    // admin) is network-only: no cache read, no cache write.
    return;
  }

  if (pathname === "/sw.js" || pathname === "/service-worker.js") return;

  if (request.mode === "navigate") {
    event.respondWith(navigationResponse(request));
    return;
  }

  if (pathname.startsWith("/assets/")) {
    // Vite content-hashed output: immutable, safe to keep for this version.
    event.respondWith(cacheFirst(request, ASSET_CACHE));
    return;
  }

  if (PRECACHE_URLS.includes(pathname)) {
    // Shell files live in SHELL_CACHE (see install); serve them cache-first so
    // an offline launch still gets the theme bootstrap and the manifest. Match
    // by the install-time URL string so the precached entries are always hit.
    event.respondWith(cacheFirst(pathname, SHELL_CACHE));
    return;
  }

  if (STATIC_EXTENSIONS.test(pathname)) {
    event.respondWith(staleWhileRevalidate(request, ASSET_CACHE));
  }
});
