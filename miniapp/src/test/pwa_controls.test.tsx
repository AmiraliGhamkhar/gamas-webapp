/**
 * PwaControls: offline notice, install offer (native and iOS guidance) and
 * the update toast. The registration module is mocked so the update path is
 * deterministic; the UI itself is fully exercised.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const { registerServiceWorker, requestServiceWorkerUpdate } = vi.hoisted(() => ({
  registerServiceWorker: vi.fn(
    async (options?: { onUpdateReady?: () => void }) => {
      options?.onUpdateReady?.();
      return {} as ServiceWorkerRegistration;
    },
  ),
  requestServiceWorkerUpdate: vi.fn(),
}));

vi.mock("../pwa/register", () => ({
  registerServiceWorker,
  requestServiceWorkerUpdate,
}));

import { PwaControls } from "../pwa/PwaControls";

const navProps: Record<string, PropertyDescriptor | undefined> = {};

function setNavProp(key: string, value: unknown) {
  navProps[key] = Object.getOwnPropertyDescriptor(window.navigator, key);
  Object.defineProperty(window.navigator, key, { configurable: true, value });
}

beforeEach(() => {
  registerServiceWorker.mockClear();
  requestServiceWorkerUpdate.mockClear();
});

afterEach(() => {
  for (const [key, descriptor] of Object.entries(navProps)) {
    if (descriptor) {
      Object.defineProperty(window.navigator, key, descriptor);
    } else {
      // Property created by the test: delete to restore the prototype's.
      delete (window.navigator as unknown as Record<string, unknown>)[key];
    }
    delete navProps[key];
  }
});

describe("PwaControls offline notice", () => {
  it("is hidden while online", () => {
    render(<PwaControls />);
    expect(screen.queryByText(/اتصال اینترنت برقرار نیست/)).toBeNull();
  });

  it("appears when the browser goes offline and clears when back online", () => {
    setNavProp("onLine", false);
    render(<PwaControls />);
    expect(screen.getByText(/اتصال اینترنت برقرار نیست/)).toBeTruthy();

    act(() => {
      setNavProp("onLine", true);
      window.dispatchEvent(new Event("online"));
    });
    expect(screen.queryByText(/اتصال اینترنت برقرار نیست/)).toBeNull();
  });

  it("reacts to the offline event after mount", () => {
    render(<PwaControls />);
    act(() => {
      setNavProp("onLine", false);
      window.dispatchEvent(new Event("offline"));
    });
    expect(screen.getByText(/اتصال اینترنت برقرار نیست/)).toBeTruthy();
  });
});

describe("PwaControls install offer", () => {
  it("offers the native prompt after beforeinstallprompt and hides after accept", async () => {
    const user = userEvent.setup();
    render(<PwaControls />);
    expect(screen.queryByRole("button", { name: "نصب" })).toBeNull();

    const prompt = vi.fn(async () => undefined);
    const event = new Event("beforeinstallprompt") as Event & {
      prompt: () => Promise<void>;
      userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
    };
    event.prompt = prompt;
    event.userChoice = Promise.resolve({ outcome: "accepted" });
    act(() => {
      window.dispatchEvent(event);
    });

    const button = await screen.findByRole("button", { name: "نصب" });
    await user.click(button);
    expect(prompt).toHaveBeenCalledOnce();
    // Accepted install: the offer is withdrawn.
    expect(await screen.findByText("نسخهٔ تازهٔ گاماس آماده است.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "نصب" })).toBeNull();
  });

  it("shows manual guidance on iOS Safari, dismissible", async () => {
    const user = userEvent.setup();
    setNavProp(
      "userAgent",
      "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
    );
    render(<PwaControls />);
    expect(await screen.findByText(/Add to Home Screen/)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "بستن" }));
    expect(screen.queryByText(/Add to Home Screen/)).toBeNull();
  });

  it("stays hidden when no install flow exists", () => {
    render(<PwaControls />);
    expect(screen.queryByRole("complementary")).toBeNull();
  });
});

describe("PwaControls update toast", () => {
  it("announces a waiting update and applies it on click", async () => {
    const user = userEvent.setup();
    render(<PwaControls />);
    const button = await screen.findByRole("button", { name: "به‌روزرسانی" });
    expect(registerServiceWorker).toHaveBeenCalledOnce();
    await user.click(button);
    expect(requestServiceWorkerUpdate).toHaveBeenCalledOnce();
  });
});
