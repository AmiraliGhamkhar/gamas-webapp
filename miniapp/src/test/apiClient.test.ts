import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiClient, ApiError } from "../services/apiClient";

afterEach(() => vi.unstubAllGlobals());

describe("browser API client", () => {
  it("uses credentials and passes abort signals on JSON reads", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ articles: [] }), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    const controller = new AbortController();
    const data = await new ApiClient().json<{ articles: unknown[] }>("/api/v1/blog", { signal: controller.signal });
    expect(data.articles).toEqual([]);
    expect(fetcher).toHaveBeenCalledWith("/api/v1/blog", expect.objectContaining({ credentials: "include", signal: controller.signal }));
    expect((fetcher.mock.calls[0][1].headers as Headers).has("X-Telegram-Init-Data")).toBe(false);
  });

  it("blocks writes without a CSRF token and serializes JSON with the supplied token", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response("{}", { status: 200 })); vi.stubGlobal("fetch", fetcher);
    const client = new ApiClient();
    await expect(client.json("/api/write", { method: "POST", body: {} })).rejects.toMatchObject({ kind: "csrf_required" });
    expect(fetcher).not.toHaveBeenCalled();
    await client.json("/api/write", { method: "POST", body: { x: 1 }, csrf: { header: "X-CSRF-Token", value: "test-token" } });
    const options = fetcher.mock.calls[0][1];
    expect(options.body).toBe('{"x":1}');
    expect(options.headers.get("Content-Type")).toBe("application/json");
    expect(options.headers.get("X-CSRF-Token")).toBe("test-token");
  });

  it("lets the browser set multipart boundaries", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response("{}", { status: 200 })); vi.stubGlobal("fetch", fetcher);
    const form = new FormData(); form.append("test", "value");
    await new ApiClient().json("/api/write", { method: "POST", body: form, csrf: { header: "X-CSRF-Token", value: "test" } });
    expect(fetcher.mock.calls[0][1].body).toBe(form);
    expect(fetcher.mock.calls[0][1].headers.has("Content-Type")).toBe(false);
  });

  it("reports unauthorized responses through the caller's session hook", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 401 })));
    const expired = vi.fn();
    await expect(new ApiClient("", expired).json("/api/v1/me")).rejects.toMatchObject({ kind: "unauthorized", status: 401 });
    expect(expired).toHaveBeenCalledOnce();
  });

  it("distinguishes network errors and preserves cancellation", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    await expect(new ApiClient().json("/api/v1/blog")).rejects.toMatchObject({ kind: "network" });
    const controller = new AbortController(); controller.abort();
    const abort = new DOMException("Aborted", "AbortError"); vi.stubGlobal("fetch", vi.fn().mockRejectedValue(abort));
    await expect(new ApiClient().json("/api/v1/blog", { signal: controller.signal })).rejects.toBe(abort);
  });

  it("reads binary files and sanitizes a supplied download name", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("payload", { status: 200, headers: { "Content-Disposition": "attachment; filename=\"../../secret.pdf\"" } })));
    const file = await new ApiClient().download("/api/file");
    expect(file.filename).toBe("_.._secret.pdf");
    expect(file.blob.size).toBe(7);
  });

  it("rejects unsafe base URLs and paths", async () => {
    expect(() => new ApiClient("https://user:pass@example.com")).toThrow();
    expect(() => new ApiClient("https://example.com/prefix")).toThrow();
    const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
    await expect(new ApiClient().json("//example.com/api")).rejects.toThrow();
    expect(fetcher).not.toHaveBeenCalled();
    expect(new ApiError("http", 500).status).toBe(500);
  });
});
