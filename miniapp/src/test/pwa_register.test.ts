/**
 * Registration lifecycle: production-only registration, update detection and
 * the one-click takeover flow.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { registerServiceWorker, requestServiceWorkerUpdate } from "../pwa/register";

type Message = { type: string };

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
});

describe("requestServiceWorkerUpdate", () => {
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
