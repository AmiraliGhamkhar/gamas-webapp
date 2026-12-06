import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiClient, ApiError } from "../services/apiClient";

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "gamas_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});

describe("browser API client", () => {
  it("uses credentials and passes abort signals on JSON reads", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ articles: [] }), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    const controller = new AbortController();
    const data = await new ApiClient().json<{ articles: unknown[] }>("/api/v1/blog", { signal: controller.signal });
    expect(data.articles).toEqual([]);
    expect(fetcher).toHaveBeenCalledWith("/api/v1/blog", expect.objectContaining({ credentials: "include", signal: controller.signal }));
    // Session auth is cookie-based; no Telegram or bearer header is ever sent.
    const headers = fetcher.mock.calls[0][1].headers as Headers;
    expect(headers.has("X-Telegram-Init-Data")).toBe(false);
    expect(headers.has("Authorization")).toBe(false);
  });

  it("attaches the managed CSRF token to writes and fails closed without one", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    const client = new ApiClient();
    await expect(client.json("/api/write", { method: "POST", body: {} })).rejects.toMatchObject({ kind: "csrf_required" });
    expect(fetcher).not.toHaveBeenCalled();

    client.setCsrfToken("test-token");
    await client.json("/api/write", { method: "POST", body: { x: 1 } });
    const options = fetcher.mock.calls[0][1];
    expect(options.body).toBe('{"x":1}');
    expect(options.headers.get("Content-Type")).toBe("application/json");
    expect(options.headers.get("X-CSRF-Token")).toBe("test-token");
  });

  it("reads the double-submit cookie when no token was handed over", async () => {
    document.cookie = "gamas_csrf=cookie-token; path=/";
    const fetcher = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    await new ApiClient().json("/api/write", { method: "POST", body: {} });
    expect((fetcher.mock.calls[0][1].headers as Headers).get("X-CSRF-Token")).toBe("cookie-token");
  });

  it("lets the browser set multipart boundaries", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    const form = new FormData();
    form.append("test", "value");
    const client = new ApiClient();
    client.setCsrfToken("t");
    await client.json("/api/write", { method: "POST", body: form });
    expect(fetcher.mock.calls[0][1].body).toBe(form);
    expect(fetcher.mock.calls[0][1].headers.has("Content-Type")).toBe(false);
  });

  it("reports unauthorized responses through the caller's session hook", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: "session_expired" }), { status: 401 })));
    const expired = vi.fn();
    await expect(new ApiClient("", expired).json("/api/v1/me")).rejects.toMatchObject({ kind: "unauthorized", status: 401, code: "session_expired" });
    expect(expired).toHaveBeenCalledOnce();
  });

  it("extracts the server's machine error code", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: "invalid_credentials" }), { status: 401 })));
    const client = new ApiClient();
    client.setCsrfToken("t");
    const error = await client.json("/api/v1/auth/login", { method: "POST", body: {} }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("invalid_credentials");
    // Wrong credentials must not be reported as a dead session.
    const hook = vi.fn();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: "invalid_credentials" }), { status: 401 })));
    await new ApiClient("", hook).json("/api/v1/auth/login", { method: "POST", body: {} }).catch(() => undefined);
    expect(hook).not.toHaveBeenCalled();
  });

  it("distinguishes network errors and preserves cancellation", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    await expect(new ApiClient().json("/api/v1/blog")).rejects.toMatchObject({ kind: "network" });
    const controller = new AbortController();
    controller.abort();
    const abort = new DOMException("Aborted", "AbortError");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(abort));
    await expect(new ApiClient().json("/api/v1/blog", { signal: controller.signal })).rejects.toBe(abort);
  });

  it("reads binary files and sanitizes a supplied download name", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("payload", { status: 200, headers: { "Content-Disposition": 'attachment; filename="../../secret.pdf"' } })));
    const file = await new ApiClient().download("/api/file");
    expect(file.filename).toBe("_.._secret.pdf");
    expect(file.blob.size).toBe(7);
  });

  it("rejects unsafe base URLs and paths", async () => {
    expect(() => new ApiClient("https://user:pass@example.com")).toThrow();
    expect(() => new ApiClient("https://example.com/prefix")).toThrow();
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    await expect(new ApiClient().json("//example.com/api")).rejects.toThrow();
    expect(fetcher).not.toHaveBeenCalled();
    expect(new ApiError("http", 500).status).toBe(500);
  });
});

it("bounds job-style requests with a deadline without confusing caller cancellation", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", vi.fn((_url, options: RequestInit) => new Promise((_resolve, reject) => {
    options.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
  })));
  try {
    const request = new ApiClient().json("/api/v1/jobs/job-test", { timeoutMs: 100 });
    const failed = expect(request).rejects.toMatchObject({ kind: "network" });
    await vi.advanceTimersByTimeAsync(100);
    await failed;
  } finally { vi.useRealTimers(); }
});
