import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { apiClient } from "../services/api";

// jsdom has no layout engine; the shell scrolls to the top on every navigation.
Object.defineProperty(window, "scrollTo", { value: vi.fn(), writable: true });

// GSAP (used by the React Bits FadeContent) reads matchMedia when its plugins
// register at import time; jsdom does not provide it. A static no-match stub
// keeps animations on their plain path.
if (typeof window.matchMedia !== "function") {
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    writable: true,
    value: (query: string): MediaQueryList => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
}

// The shared client fails closed without a CSRF token; integration tests that
// render screens without going through the auth flow prime it here. The auth
// tests exercise adoption/rotation of the real token separately.
apiClient.setCsrfToken("test-csrf-token");

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  apiClient.setCsrfToken("test-csrf-token");
});
