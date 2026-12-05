import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { apiClient } from "../services/api";

// jsdom has no layout engine; the shell scrolls to the top on every navigation.
Object.defineProperty(window, "scrollTo", { value: vi.fn(), writable: true });

// The shared client fails closed without a CSRF token; integration tests that
// render screens without going through the auth flow prime it here. The auth
// tests exercise adoption/rotation of the real token separately.
apiClient.setCsrfToken("test-csrf-token");

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  apiClient.setCsrfToken("test-csrf-token");
});
