/**
 * Central browser transport for the GAMAS API.
 *
 * Session auth is cookie-based (`credentials: "include"`); no token is ever
 * stored in `localStorage` or read from a URL. State-changing requests carry
 * the double-submit CSRF pair automatically. Every failure funnels through
 * one typed `ApiError`, so screens can render consistent loading/error states,
 * and a `401` is reported to the app's session hook exactly once so an expired
 * session degrades to the login screen instead of a broken page.
 */
export type ApiErrorKind =
  | "unauthorized"
  | "forbidden"
  | "not_found"
  | "http"
  | "network"
  | "invalid_response"
  | "csrf_required";

export class ApiError extends Error {
  /** The server's stable machine code (`{"error": "..."}`), when one exists. */
  readonly code: string | null;
  readonly status: number | null;

  constructor(
    public readonly kind: ApiErrorKind,
    status: number | null = null,
    code: string | null = null,
    message?: string,
  ) {
    super(message ?? code ?? kind);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export interface CsrfToken {
  header: string;
  value: string;
}

export interface ApiOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  /** Optional response-header deadline; mutations remain safe to replay by idempotency key. */
  timeoutMs?: number;
  /** Explicit override; otherwise the managed CSRF token is attached. */
  csrf?: CsrfToken;
  /**
   * Let the request outlive the page (`fetch` keepalive) for a last save on
   * `pagehide`/route change. Cookie auth and the CSRF header still apply; the
   * browser caps keepalive bodies at about 64 KiB, so callers keep a local
   * draft for anything larger.
   */
  keepalive?: boolean;
}

export const CSRF_HEADER = "X-CSRF-Token";
const CSRF_COOKIE = "gamas_csrf";

function readCsrfCookie(): string | null {
  if (typeof document === "undefined") return null;
  for (const part of document.cookie.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === CSRF_COOKIE) {
      const value = rest.join("=").trim();
      return value ? decodeURIComponent(value) : null;
    }
  }
  return null;
}

function normalizedBase(base: string): string {
  const value = base.trim();
  if (!value) return "";
  // A deployment may use an explicit origin. Paths, credentials, query and
  // fragments are not accepted: they could redirect authenticated requests.
  const url = new URL(value);
  if (!["https:", "http:"].includes(url.protocol) || url.username || url.password || url.search || url.hash || url.pathname !== "/") {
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
    try {
      value = decodeURIComponent(encoded[1].trim());
    } catch {
      /* use ordinary filename */
    }
  }
  // Control characters are stripped on purpose (filename sanitizing).
  // eslint-disable-next-line no-control-regex
  value = value.replace(/[\x00-\x1f\x7f/\\]/g, "_").replace(/^\.+/, "").trim().slice(0, 200);
  return value || null;
}

async function readErrorPayload(response: Response): Promise<string | null> {
  try {
    const payload = (await response.json()) as { error?: unknown };
    return typeof payload?.error === "string" ? payload.error : null;
  } catch {
    return null;
  }
}

export class ApiClient {
  private readonly base: string;
  private csrfOverride: string | null = null;
  private onUnauthorized: (() => void) | undefined;

  constructor(base = "", onUnauthorized?: () => void) {
    this.base = normalizedBase(base);
    this.onUnauthorized = onUnauthorized;
  }

  /** Session hook: called exactly once per expired/missing session (401). */
  setOnUnauthorized(hook: (() => void) | undefined): void {
    this.onUnauthorized = hook;
  }

  /**
   * The CSRF token from the last auth response (or the readable cookie).
   * Mutations fail closed with `csrf_required` when neither exists.
   */
  setCsrfToken(token: string | null): void {
    this.csrfOverride = token && token.trim() ? token.trim() : null;
  }

  csrfToken(): string | null {
    return this.csrfOverride ?? readCsrfCookie();
  }

  private async request(path: string, options: ApiOptions = {}): Promise<Response> {
    if (!path.startsWith("/") || path.startsWith("//") || path.includes("\\")) {
      throw new Error("Invalid API path");
    }
    const method = options.method ?? "GET";
    const headers = new Headers({ Accept: "application/json" });
    let body: BodyInit | undefined;
    if (options.body !== undefined) {
      // FormData keeps its own multipart boundary; setting Content-Type by
      // hand would send a broken body. A Blob is a raw binary upload chunk.
      if (options.body instanceof FormData) body = options.body;
      else if (options.body instanceof Blob) {
        headers.set("Content-Type", "application/octet-stream");
        body = options.body;
      } else {
        headers.set("Content-Type", "application/json");
        body = JSON.stringify(options.body);
      }
    }
    if (method !== "GET") {
      const token = options.csrf?.value ?? this.csrfToken();
      const header = options.csrf?.header ?? CSRF_HEADER;
      if (!token) throw new ApiError("csrf_required");
      headers.set(header, token);
    }
    let response: Response;
    const deadline = options.timeoutMs ? new AbortController() : null;
    const forwardAbort = () => deadline?.abort();
    if (options.signal?.aborted) forwardAbort();
    options.signal?.addEventListener("abort", forwardAbort, { once: true });
    const timer = deadline ? setTimeout(() => deadline.abort(), options.timeoutMs) : undefined;
    try {
      response = await fetch(`${this.base}${path}`, {
        method,
        headers,
        body,
        signal: deadline?.signal ?? options.signal,
        credentials: "include",
        ...(options.keepalive ? { keepalive: true } : {}),
      });
    } catch (error) {
      if (options.signal?.aborted) throw error;
      throw new ApiError("network");
    } finally {
      clearTimeout(timer);
      options.signal?.removeEventListener("abort", forwardAbort);
    }
    if (!response.ok) {
      const code = await readErrorPayload(response);
      if (response.status === 401) {
        // A rejected credential is not a dead session: only real authorization
        // failures trip the caller's session-expiry hook.
        if (code !== "invalid_credentials") this.onUnauthorized?.();
        throw new ApiError("unauthorized", 401, code ?? "authentication_required");
      }
      if (response.status === 403) {
        throw new ApiError(
          "forbidden",
          403,
          code ?? "forbidden",
          code === "csrf" ? "csrf" : undefined,
        );
      }
      if (response.status === 404) throw new ApiError("not_found", 404, code ?? "not found");
      throw new ApiError("http", response.status, code);
    }
    return response;
  }

  async json<T>(path: string, options: ApiOptions = {}): Promise<T> {
    const response = await this.request(path, options);
    if (response.status === 204) return undefined as T;
    try {
      return (await response.json()) as T;
    } catch (error) {
      if (options.signal?.aborted) throw error;
      throw new ApiError("invalid_response", response.status);
    }
  }

  /**
   * Multipart upload with progress (`fetch` cannot report upload progress).
   * Same guarantees as `json`: cookie auth, managed CSRF header, one typed
   * `ApiError` per failure and the session hook on `401`.
   */
  upload<T>(
    path: string,
    form: FormData,
    options: { onProgress?: (fraction: number) => void; signal?: AbortSignal } = {},
  ): Promise<T> {
    if (!path.startsWith("/") || path.startsWith("//") || path.includes("\\")) {
      return Promise.reject(new Error("Invalid API path"));
    }
    const token = this.csrfToken();
    if (!token) return Promise.reject(new ApiError("csrf_required"));
    if (options.signal?.aborted) {
      return Promise.reject(new DOMException("Aborted", "AbortError"));
    }
    return new Promise<T>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${this.base}${path}`);
      xhr.withCredentials = true;
      xhr.setRequestHeader("Accept", "application/json");
      xhr.setRequestHeader(CSRF_HEADER, token);
      xhr.responseType = "text";
      const abort = () => xhr.abort();
      const cleanup = () => options.signal?.removeEventListener("abort", abort);
      options.signal?.addEventListener("abort", abort, { once: true });
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && event.total > 0) {
          options.onProgress?.(Math.min(1, event.loaded / event.total));
        }
      };
      xhr.onerror = () => {
        cleanup();
        reject(new ApiError("network"));
      };
      xhr.onabort = () => {
        cleanup();
        reject(new DOMException("Aborted", "AbortError"));
      };
      xhr.onload = () => {
        cleanup();
        let payload: unknown;
        try {
          payload = xhr.responseText ? JSON.parse(xhr.responseText) : null;
        } catch {
          payload = null;
        }
        const code =
          payload && typeof (payload as { error?: unknown }).error === "string"
            ? String((payload as { error: string }).error)
            : null;
        if (xhr.status >= 200 && xhr.status < 300) {
          if (payload === null) reject(new ApiError("invalid_response", xhr.status));
          else resolve(payload as T);
          return;
        }
        if (xhr.status === 401) {
          this.onUnauthorized?.();
          reject(new ApiError("unauthorized", 401, code ?? "authentication_required"));
          return;
        }
        if (xhr.status === 403) {
          reject(new ApiError("forbidden", 403, code ?? "forbidden", code === "csrf" ? "csrf" : undefined));
          return;
        }
        if (xhr.status === 404) {
          reject(new ApiError("not_found", 404, code ?? "not found"));
          return;
        }
        reject(new ApiError("http", xhr.status || null, code));
      };
      xhr.send(form);
    });
  }

  /** Safe binary download: sanitized filename, whole payload as one Blob. */
  async download(
    path: string,
    signal?: AbortSignal,
  ): Promise<{ blob: Blob; filename: string | null }> {
    const response = await this.request(path, { signal });
    return {
      blob: await response.blob(),
      filename: safeFilename(response.headers.get("Content-Disposition")),
    };
  }
}

export const apiClient = new ApiClient(import.meta.env.VITE_API_BASE_URL ?? "");
