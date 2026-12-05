/* Central browser transport. This is not an authentication implementation:
 * the backend has not yet specified a web session or CSRF contract. */
export type ApiErrorKind = "unauthorized" | "forbidden" | "not_found" | "http" | "network" | "invalid_response" | "csrf_required";

export class ApiError extends Error {
  constructor(public readonly kind: ApiErrorKind, public readonly status: number | null = null) {
    super(kind);
    this.name = "ApiError";
  }
}

export interface CsrfToken { header: string; value: string; }
export interface ApiOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  csrf?: CsrfToken;
}

function normalizedBase(base: string): string {
  const value = base.trim();
  if (!value) return "";
  // A deployment may use an explicit origin. Paths, credentials, query and
  // fragments are not accepted: they could redirect authenticated requests.
  const url = new URL(value);
  if (!(["https:", "http:"].includes(url.protocol)) || url.username || url.password || url.search || url.hash || url.pathname !== "/") {
    throw new Error("VITE_API_BASE_URL must be an HTTP(S) origin");
  }
  return url.origin;
}

function safeFilename(disposition: string | null): string | null {
  if (!disposition) return null;
  const encoded = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(disposition);
  const basic = /filename\s*=\s*(?:"([^"]*)"|([^;]*))/i.exec(disposition);
  let value = basic ? (basic[1] ?? basic[2]).trim() : "";
  if (encoded) {
    try { value = decodeURIComponent(encoded[1].trim()); } catch { /* use ordinary filename */ }
  }
  value = value.replace(/[\x00-\x1f\x7f/\\]/g, "_").replace(/^\.+/, "").trim().slice(0, 200);
  return value || null;
}

export class ApiClient {
  private readonly base: string;
  constructor(base = "", private readonly onUnauthorized?: () => void) {
    this.base = normalizedBase(base);
  }

  private async request(path: string, options: ApiOptions = {}): Promise<Response> {
    if (!path.startsWith("/") || path.startsWith("//") || path.includes("\\")) throw new Error("Invalid API path");
    const method = options.method ?? "GET";
    const headers = new Headers({ Accept: "application/json" });
    let body: BodyInit | undefined;
    if (options.body !== undefined) {
      if (options.body instanceof FormData) body = options.body;
      else { headers.set("Content-Type", "application/json"); body = JSON.stringify(options.body); }
    }
    if (method !== "GET") {
      // Callers must supply the exact header and value provided by the future
      // session API; do not guess a CSRF endpoint, cookie name, or token.
      if (!options.csrf?.header || !options.csrf.value) throw new ApiError("csrf_required");
      headers.set(options.csrf.header, options.csrf.value);
    }
    let response: Response;
    try {
      response = await fetch(`${this.base}${path}`, { method, headers, body, signal: options.signal, credentials: "include" });
    } catch (error) {
      if (options.signal?.aborted) throw error;
      throw new ApiError("network");
    }
    if (!response.ok) {
      if (response.status === 401) { this.onUnauthorized?.(); throw new ApiError("unauthorized", 401); }
      if (response.status === 403) throw new ApiError("forbidden", 403);
      if (response.status === 404) throw new ApiError("not_found", 404);
      throw new ApiError("http", response.status);
    }
    return response;
  }

  async json<T>(path: string, options: ApiOptions = {}): Promise<T> {
    const response = await this.request(path, options);
    try { return await response.json() as T; } catch (error) {
      if (options.signal?.aborted) throw error;
      throw new ApiError("invalid_response", response.status);
    }
  }

  async download(path: string, signal?: AbortSignal): Promise<{ blob: Blob; filename: string | null }> {
    const response = await this.request(path, { signal });
    return { blob: await response.blob(), filename: safeFilename(response.headers.get("Content-Disposition")) };
  }
}

export const apiClient = new ApiClient(import.meta.env.VITE_API_BASE_URL ?? "");
