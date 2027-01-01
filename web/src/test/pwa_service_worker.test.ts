/**
 * Service worker behavior, tested by evaluating the real `public/sw.js` in a
 * vm with a mocked Cache Storage / fetch / registration environment. The
 * artifact is executed, not copied — the test fails if the worker drifts.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { beforeEach, describe, expect, it, vi } from "vitest";

const ORIGIN = "https://gamas.example";
const swSource = readFileSync(path.resolve(__dirname, "../../public/sw.js"), "utf8");

function fakeRequest(
  url: string,
  options: { method?: string; mode?: string; range?: boolean; headers?: Record<string, string> } = {},
) {
  const headers = new Map<string, string>(
    Object.entries(options.headers ?? {}).map(([k, v]) => [k.toLowerCase(), v]),
  );
  if (options.range) headers.set("range", "bytes=0-99");
  return {
    url,
    method: options.method ?? "GET",
    mode: options.mode ?? "cors",
    headers: { get: (name: string) => headers.get(name.toLowerCase()) ?? null },
  };
}

function keyOf(req: unknown): string {
  return typeof req === "string" ? req : (req as { url: string }).url;
}

class FakeCache {
  readonly store = new Map<string, Response>();
  constructor(
    private readonly name: string,
    private readonly env: SwEnv,
  ) {}
  async match(req: unknown): Promise<Response | undefined> {
    const hit = this.store.get(keyOf(req));
    return hit?.clone();
  }
  async put(req: unknown, res: Response): Promise<void> {
    this.store.set(keyOf(req), res.clone());
  }
  async add(url: string): Promise<void> {
    const res = await this.env.fetch(fakeRequest(url));
    if (!res || res.status !== 200) throw new Error(`precache failed for ${url}`);
    this.store.set(url, res.clone());
  }
  async delete(req: unknown): Promise<boolean> {
    return this.store.delete(keyOf(req));
  }
  async keys(): Promise<{ url: string }[]> {
    return [...this.store.keys()].map((url) => ({ url }));
  }
}

interface SwEnv {
  listeners: Map<string, ((event: unknown) => void)[]>;
  cacheStores: Map<string, FakeCache>;
  self: {
    location: { origin: string };
    skipWaiting: ReturnType<typeof vi.fn>;
    clients: { claim: ReturnType<typeof vi.fn> };
  };
  caches: Record<string, unknown>;
  fetch: ReturnType<typeof vi.fn>;
  run(type: string, event: unknown): Promise<void>;
}

function makeSwEnv(fetchImpl: (req: ReturnType<typeof fakeRequest>) => Promise<Response>): SwEnv {
  const listeners = new Map<string, ((event: unknown) => void)[]>();
  const cacheStores = new Map<string, FakeCache>();
  const env = {} as SwEnv;

  const caches = {
    open: async (name: string) => {
      let cache = cacheStores.get(name);
      if (!cache) {
        cache = new FakeCache(name, env);
        cacheStores.set(name, cache);
      }
      return cache;
    },
    keys: async () => [...cacheStores.keys()],
    delete: async (name: string) => cacheStores.delete(name),
  };

  const self = {
    location: { origin: ORIGIN },
    addEventListener: (type: string, cb: (event: unknown) => void) => {
      listeners.set(type, [...(listeners.get(type) ?? []), cb]);
    },
    skipWaiting: vi.fn(async () => undefined),
    clients: { claim: vi.fn(async () => undefined) },
  };

  const fetchMock = vi.fn(fetchImpl);

  const sandbox = {
    self,
    caches,
    fetch: fetchMock,
    URL,
    Response,
    Promise,
    setTimeout,
    clearTimeout,
    console,
  } as Record<string, unknown>;
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  const executableSource = swSource.replace("__GAMAS_SW_ASSET_URLS__", "[]");
  vm.runInContext(executableSource, sandbox, { filename: "sw.js" });

  env.listeners = listeners;
  env.cacheStores = cacheStores;
  env.self = self;
  env.caches = caches;
  env.fetch = fetchMock;
  env.run = async (type: string, event: unknown) => {
    for (const cb of listeners.get(type) ?? []) cb(event);
  };
  return env;
}

function lifecycleEvent() {
  const pending: Promise<unknown>[] = [];
  return {
    event: {
      waitUntil: (promise: Promise<unknown>) => {
        pending.push(promise);
      },
    },
    settle: async () => {
      await Promise.all(pending);
    },
  };
}

function fetchEvent(request: ReturnType<typeof fakeRequest>) {
  let responded: Promise<Response> | undefined;
  const event = {
    request,
    respondWith(promise: Promise<Response>) {
      responded = Promise.resolve(promise);
    },
  };
  return {
    event,
    respondWithCalled: () => responded !== undefined,
    response: async () => responded,
  };
}

const shellResponse = () =>
  new Response("<html>gamas-shell</html>", {
    status: 200,
    headers: { "Content-Type": "text/html", "Cache-Control": "no-store" },
  });

const blogResponse = () =>
  new Response(JSON.stringify({ articles: [], total: 0, limit: 9, offset: 0 }), {
    status: 200,
    headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=60" },
  });

describe("service worker", () => {
  let env: SwEnv;
  beforeEach(() => {
    env = makeSwEnv(async () => new Response("not found", { status: 404 }));
  });

  it("precaches the shell on install without forcing activation", async () => {
    env = makeSwEnv(async (req) =>
      ["/", "/index.html", "/offline.html", "/manifest.webmanifest", "/theme-init.js"].includes(
        keyOf(req),
      )
        ? shellResponse()
        : new Response("nope", { status: 404 }),
    );
    const { event, settle } = lifecycleEvent();
    await env.run("install", event);
    await settle();
    const shell = [...env.cacheStores.keys()].find((k) => k.startsWith("gamas-shell-"));
    expect(shell).toBeDefined();
    expect(env.cacheStores.get(shell!)!.store.has("/index.html")).toBe(true);
    expect(env.cacheStores.get(shell!)!.store.has("/offline.html")).toBe(true);
    expect(env.cacheStores.get(shell!)!.store.has("/manifest.webmanifest")).toBe(true);
    expect(env.cacheStores.get(shell!)!.store.has("/theme-init.js")).toBe(true);
    expect(env.self.skipWaiting).not.toHaveBeenCalled();
  });

  it("serves the precached theme bootstrap offline", async () => {
    env = makeSwEnv(async (req) =>
      keyOf(req) === "/theme-init.js"
        ? new Response("/* theme-init */", {
            status: 200,
            headers: { "Content-Type": "text/javascript" },
          })
        : new Response("nope", { status: 404 }),
    );
    const install = lifecycleEvent();
    await env.run("install", install.event);
    await install.settle();

    // Offline: every network attempt fails; the precached shell entry answers.
    env.fetch.mockImplementation(async () => {
      throw new Error("offline");
    });
    const script = fetchEvent(fakeRequest(`${ORIGIN}/theme-init.js`));
    await env.run("fetch", script.event);
    expect(script.respondWithCalled()).toBe(true);
    const res = await script.response();
    expect(res?.status).toBe(200);
    expect(await res?.text()).toBe("/* theme-init */");
  });

  it("deletes caches from older builds on activate and claims clients", async () => {
    env.cacheStores.set("gamas-shell-oldversion", new FakeCache("gamas-shell-oldversion", env));
    env.cacheStores.set("gamas-assets-oldversion", new FakeCache("gamas-assets-oldversion", env));
    env.cacheStores.set("unrelated-cache", new FakeCache("unrelated-cache", env));
    const { event, settle } = lifecycleEvent();
    await env.run("activate", event);
    await settle();
    const remaining = [...env.cacheStores.keys()];
    expect(remaining).not.toContain("gamas-shell-oldversion");
    expect(remaining).not.toContain("gamas-assets-oldversion");
    expect(remaining).toContain("unrelated-cache");
    expect(env.self.clients.claim).toHaveBeenCalledOnce();
  });

  it("activates only after the page posts SKIP_WAITING", async () => {
    const message = { data: { type: "SKIP_WAITING" } };
    await env.run("message", message);
    expect(env.self.skipWaiting).toHaveBeenCalledOnce();
  });

  it("never intercepts cross-origin requests", async () => {
    const fx = fetchEvent(fakeRequest("https://cdn.example.com/model.tzf.gz"));
    await env.run("fetch", fx.event);
    expect(fx.respondWithCalled()).toBe(false);
  });

  it("never caches TinyASR model artifacts", async () => {
    for (const url of [
      `${ORIGIN}/tinyasr/models/tinyasr-fa.tzf.gz`,
      `${ORIGIN}/tinyasr/wasm/tinyasr.wasm`,
      `${ORIGIN}/models/weights.onnx`,
      `${ORIGIN}/models/weights.onnx.gz`,
      `${ORIGIN}/models/paragraph.tpar.gz`,
    ]) {
      const fx = fetchEvent(fakeRequest(url));
      await env.run("fetch", fx.event);
      expect(fx.respondWithCalled()).toBe(false);
    }
    expect(env.cacheStores.size).toBe(0);
  });

  it("bypasses the cache for Range requests", async () => {
    const fx = fetchEvent(fakeRequest(`${ORIGIN}/assets/app-abc12345.js`, { range: true }));
    await env.run("fetch", fx.event);
    expect(fx.respondWithCalled()).toBe(false);
  });

  it("keeps private API routes strictly network-only", async () => {
    const privatePaths = [
      "/api/v1/me",
      "/api/v1/me/subscription",
      "/api/v1/me/credits",
      "/api/v1/me/payments",
      "/api/v1/me/payments/42/verify",
      "/api/v1/auth/session",
      "/api/v1/auth/login",
      "/api/v1/rewards/balance",
      "/api/v1/admin/overview",
      "/api/v1/jobs",
    ];
    for (const path of privatePaths) {
      const fx = fetchEvent(fakeRequest(ORIGIN + path));
      await env.run("fetch", fx.event);
      expect(fx.respondWithCalled(), path).toBe(false);
    }
    expect(env.cacheStores.size).toBe(0);
    expect(env.fetch).not.toHaveBeenCalled();
  });

  it("never replays or caches mutations, even to cacheable paths", async () => {
    const fx = fetchEvent(
      fakeRequest(`${ORIGIN}/api/v1/blog`, { method: "POST" }),
    );
    await env.run("fetch", fx.event);
    expect(fx.respondWithCalled()).toBe(false);
  });

  it("never shares public-path API responses for credential-bearing requests", async () => {
    for (const header of ["authorization", "cookie"]) {
      env = makeSwEnv(async () => blogResponse());
      const fx = fetchEvent(fakeRequest(`${ORIGIN}/api/v1/blog`, {
        headers: { [header]: header === "authorization" ? "Bearer secret" : "session=private" },
      }));
      await env.run("fetch", fx.event);
      expect(fx.respondWithCalled()).toBe(false);
      expect(env.cacheStores.size).toBe(0);
      expect(env.fetch).not.toHaveBeenCalled();
    }
  });

  it("serves public blog content network-first and caches it", async () => {
    env = makeSwEnv(async (req) => {
      if (keyOf(req).startsWith(`${ORIGIN}/api/v1/blog`)) return blogResponse();
      return new Response("nope", { status: 404 });
    });
    const fx = fetchEvent(fakeRequest(`${ORIGIN}/api/v1/blog?limit=9&offset=0`));
    await env.run("fetch", fx.event);
    expect(fx.respondWithCalled()).toBe(true);
    const res = await fx.response();
    expect(res?.status).toBe(200);
    const blogCache = [...env.cacheStores.keys()].find((k) => k.startsWith("gamas-blog-"));
    expect(blogCache).toBeDefined();
    expect(env.cacheStores.get(blogCache!)!.store.size).toBe(1);
  });

  it("falls back to the cached blog page when the network fails", async () => {
    let online = true;
    env = makeSwEnv(async (req) => {
      if (!online) throw new Error("offline");
      if (keyOf(req).startsWith(`${ORIGIN}/api/v1/blog`)) return blogResponse();
      return new Response("nope", { status: 404 });
    });
    const url = `${ORIGIN}/api/v1/blog`;
    const first = fetchEvent(fakeRequest(url));
    await env.run("fetch", first.event);
    await first.response();

    online = false;
    const second = fetchEvent(fakeRequest(url));
    await env.run("fetch", second.event);
    expect(second.respondWithCalled()).toBe(true);
    const res = await second.response();
    expect(res?.status).toBe(200);
  });

  it("refuses to cache blog responses that are private, vary by cookie, set cookies, or forbid storage", async () => {
    env = makeSwEnv(async (req) => {
      const url = keyOf(req);
      if (url.includes("/cookies")) {
        return new Response("{}", {
          status: 200,
          headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=60", "Set-Cookie": "session=abc; HttpOnly" },
        });
      }
      if (url.includes("/private")) {
        return new Response("{}", {
          status: 200,
          headers: { "Content-Type": "application/json", "Cache-Control": "private, max-age=60" },
        });
      }
      if (url.includes("/vary-cookie")) {
        return new Response("{}", {
          status: 200,
          headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=60", Vary: "Cookie" },
        });
      }
      return new Response("{}", {
        status: 200,
        headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
      });
    });
    for (const url of [`${ORIGIN}/api/v1/blog/cookies`, `${ORIGIN}/api/v1/blog/private`, `${ORIGIN}/api/v1/blog/vary-cookie`, `${ORIGIN}/api/v1/blog/no-store`]) {
      const fx = fetchEvent(fakeRequest(url));
      await env.run("fetch", fx.event);
      await fx.response();
    }
    const blogCacheKeys = [...env.cacheStores.keys()].filter((k) => k.startsWith("gamas-blog-"));
    const size = blogCacheKeys.reduce(
      (total, key) => total + env.cacheStores.get(key)!.store.size,
      0,
    );
    expect(size).toBe(0);
  });

  it("serves navigations network-first and the precached shell when offline", async () => {
    env = makeSwEnv(async (req) =>
      keyOf(req) === "/" ? shellResponse() : new Response("nope", { status: 404 }),
    );
    const install = lifecycleEvent();
    await env.run("install", install.event);
    await install.settle();

    // Network down at navigation time.
    env.fetch.mockImplementation(async () => {
      throw new Error("offline");
    });
    const nav = fetchEvent(fakeRequest(`${ORIGIN}/pricing`, { mode: "navigate" }));
    await env.run("fetch", nav.event);
    const res = await nav.response();
    expect(res?.status).toBe(200);
    expect(await res?.text()).toBe("<html>gamas-shell</html>");
  });

  it("keeps hashed assets cache-first and reuses them without network", async () => {
    env = makeSwEnv(async (req) =>
      keyOf(req).includes("/assets/index-")
        ? new Response("bundle", {
            status: 200,
            headers: { "Content-Type": "text/javascript" },
          })
        : new Response("nope", { status: 404 }),
    );
    const url = `${ORIGIN}/assets/index-CjbD4Aqf.js`;
    const first = fetchEvent(fakeRequest(url));
    await env.run("fetch", first.event);
    expect((await first.response())?.status).toBe(200);
    const second = fetchEvent(fakeRequest(url));
    await env.run("fetch", second.event);
    expect((await second.response())?.status).toBe(200);
    expect(env.fetch).toHaveBeenCalledTimes(1);
  });

  it("stamp placeholder is present exactly once in the source", () => {
    expect(swSource.split("__GAMAS_SW_VERSION__").length - 1).toBe(1);
    expect(swSource).toContain("SKIP_WAITING");
  });
});
