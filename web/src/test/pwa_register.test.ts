/**
 * Registration lifecycle: production-only registration, update detection and
 * the one-click takeover flow.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  registerServiceWorker,
  requestServiceWorkerUpdate,
  teardownServiceWorkerRegistration,
} from "../pwa/register";

function fakeRegistration() {
  const installingListeners: (() => void)[] = [];
  const registration = {
    installing: {
      state: "installing" as string,
      addEventListener: vi.fn((_type: string, cb: () => void) => {
        installingListeners.push(cb);
      }),
    },
    waiting: null as null | { postMessage: ReturnType<typeof vi.fn> },
    addEventListener: vi.fn(),
  };
  return { registration, installingListeners };
}

function stubServiceWorker({
  registerImpl,
  controller = {} as object,
}: {
  registerImpl: (url: string, options?: { scope?: string }) => Promise<unknown>;
  controller?: object | null;
}) {
  const addEventListener = vi.fn();
  const serviceWorker = {
    register: vi.fn(registerImpl),
    addEventListener,
    controller,
  };
  Object.defineProperty(window.navigator, "serviceWorker", {
    configurable: true,
    value: serviceWorker,
  });
  return serviceWorker;
}

describe("registerServiceWorker", () => {
  beforeEach(() => {
    vi.unstubAllGlobals();
    // Registration state is cached module-side; every test starts clean.
    teardownServiceWorkerRegistration();
  });

  afterEach(() => {
    // Remove the test double; other suites need a clean navigator.
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    delete (window.navigator as any).serviceWorker;
  });

  it("does not register outside production unless forced", async () => {
    const sw = stubServiceWorker({ registerImpl: vi.fn() });
    const result = await registerServiceWorker();
    expect(result).toBeNull();
    expect(sw.register).not.toHaveBeenCalled();
  });

  it("registers /sw.js at the root scope in production", async () => {
    const { registration } = fakeRegistration();
    const sw = stubServiceWorker({ registerImpl: async () => registration });
    const result = await registerServiceWorker({ force: true });
    expect(sw.register).toHaveBeenCalledWith("/sw.js", { scope: "/" });
    expect(result).toBe(registration);
  });

  it("notifies when an updated worker was already waiting", async () => {
    const { registration } = fakeRegistration();
    registration.waiting = { postMessage: vi.fn() };
    stubServiceWorker({ registerImpl: async () => registration, controller: {} });
    const onUpdateReady = vi.fn();
    await registerServiceWorker({ force: true, onUpdateReady });
    expect(onUpdateReady).toHaveBeenCalledOnce();
  });

  it("notifies once the installing worker reaches installed", async () => {
    const { registration, installingListeners } = fakeRegistration();
    stubServiceWorker({ registerImpl: async () => registration, controller: {} });
    const onUpdateReady = vi.fn();
    await registerServiceWorker({ force: true, onUpdateReady });
    registration.installing.state = "installed";
    for (const cb of installingListeners) cb();
    expect(onUpdateReady).toHaveBeenCalledOnce();
  });

  it("does not report an update during the very first install", async () => {
    const { registration, installingListeners } = fakeRegistration();
    // No controller yet: this browser profile is installing for the first time.
    stubServiceWorker({ registerImpl: async () => registration, controller: null });
    const onUpdateReady = vi.fn();
    await registerServiceWorker({ force: true, onUpdateReady });
    registration.installing.state = "installed";
    for (const cb of installingListeners) cb();
    expect(onUpdateReady).not.toHaveBeenCalled();
  });

  it("swallows registration failures instead of breaking the page", async () => {
    stubServiceWorker({
      registerImpl: async () => {
        throw new Error("blocked by the user agent");
      },
    });
    await expect(registerServiceWorker({ force: true })).resolves.toBeNull();
  });

  it("joins the in-flight registration instead of stacking duplicate watchers", async () => {
    const { registration, installingListeners } = fakeRegistration();
    const sw = stubServiceWorker({ registerImpl: async () => registration, controller: {} });
    const onUpdateReady = vi.fn();
    // Two concurrent calls (strict-mode double effects, HMR…): one register().
    const [first, second] = await Promise.all([
      registerServiceWorker({ force: true, onUpdateReady }),
      registerServiceWorker({ force: true, onUpdateReady }),
    ]);
    expect(sw.register).toHaveBeenCalledTimes(1);
    expect(first).toBe(registration);
    expect(second).toBe(registration);

    // updatefound + the initial watch must not attach two statechange
    // listeners to the same installing worker.
    const updateFoundCall = registration.addEventListener.mock.calls.find(
      ([type]) => type === "updatefound",
    );
    (updateFoundCall?.[1] as (() => void) | undefined)?.();
    registration.installing.state = "installed";
    for (const cb of installingListeners) cb();
    expect(onUpdateReady).toHaveBeenCalledOnce();
  });

  it("teardown clears module state so a fresh registration starts clean", async () => {
    const { registration } = fakeRegistration();
    const sw = stubServiceWorker({ registerImpl: async () => registration, controller: {} });
    await registerServiceWorker({ force: true });
    expect(sw.register).toHaveBeenCalledTimes(1);

    teardownServiceWorkerRegistration();
    const sw2 = stubServiceWorker({ registerImpl: async () => registration, controller: {} });
    const result = await registerServiceWorker({ force: true });
    expect(sw2.register).toHaveBeenCalledTimes(1);
    expect(result).toBe(registration);
  });
});

describe("requestServiceWorkerUpdate", () => {
  beforeEach(() => {
    teardownServiceWorkerRegistration();
  });

  afterEach(() => {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    delete (window.navigator as any).serviceWorker;
  });

  it("posts SKIP_WAITING to the waiting worker", async () => {
    const { registration } = fakeRegistration();
    const postMessage = vi.fn();
    registration.waiting = { postMessage };
    const sw = stubServiceWorker({ registerImpl: async () => registration, controller: {} });
    await registerServiceWorker({ force: true });
    requestServiceWorkerUpdate();
    expect(postMessage).toHaveBeenCalledWith({ type: "SKIP_WAITING" });
    expect(sw.addEventListener).toHaveBeenCalledWith(
      "controllerchange",
      expect.any(Function),
      { once: true },
    );
  });
});
