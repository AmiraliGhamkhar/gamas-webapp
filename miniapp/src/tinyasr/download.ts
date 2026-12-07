/**
 * Resumable, cancellable, integrity-checked download of one model/runtime file
 * into the repository.
 *
 * Interrupted downloads keep their bytes under a `:part` key together with a
 * `partSize` metadata row. A retry sends `Range: bytes=<partSize>-`; a server
 * that answers 206 is appended to, one that answers 200 starts over. The
 * completed blob is hash-verified before its metadata is written, so a partial
 * or forged file is never reported as installed.
 */

import type { TinyAsrRepository } from "./storage";
import { sha256Hex } from "./integrity";

export interface DownloadProgress {
  loaded: number;
  total: number;
}

export type DownloadOutcome =
  | { status: "present"; loaded: number; total: number }
  | { status: "completed"; loaded: number; total: number }
  | { status: "cancelled"; loaded: number; total: number }
  | {
      status: "corrupt";
      loaded: number;
      total: number;
      expected: string;
      actual: string;
    }
  | { status: "error"; loaded: number; total: number; message: string };

export interface DownloadTarget {
  key: string;
  version: number;
  url: string;
  sha256: string;
  size: number;
}

export interface DownloadOptions {
  signal?: AbortSignal;
  onProgress?: (progress: DownloadProgress) => void;
  onVerifying?: () => void;
  /** Continue an interrupted download with a ranged request. Default true. */
  resume?: boolean;
  /** Re-hash an already stored file instead of trusting its metadata. */
  verifyExisting?: boolean;
}

const PERSIST_EVERY_BYTES = 1 << 20;

export class ModelDownloader {
  private readonly fetchImpl: typeof fetch;

  constructor(
    private readonly repo: TinyAsrRepository,
    fetchImpl?: typeof fetch,
  ) {
    this.fetchImpl = fetchImpl ?? ((...args: Parameters<typeof fetch>) => fetch(...args));
  }

  async download(
    target: DownloadTarget,
    options: DownloadOptions = {},
  ): Promise<DownloadOutcome> {
    // Serialize same-key downloads across tabs where Web Locks is supported;
    // partial bytes and atomic promotion otherwise could race each other.
    const locks = typeof navigator !== "undefined" ? navigator.locks : undefined;
    if (locks?.request) {
      return locks.request(`gamas-tinyasr:${target.key}`, { mode: "exclusive" },
        () => this.downloadUnlocked(target, options));
    }
    return this.downloadUnlocked(target, options);
  }

  private async downloadUnlocked(
    target: DownloadTarget,
    options: DownloadOptions,
  ): Promise<DownloadOutcome> {
    const { signal, onProgress, resume = true } = options;
    const controller = new AbortController();
    const onAbort = () => controller.abort();
    if (signal) {
      if (signal.aborted) controller.abort();
      else signal.addEventListener("abort", onAbort, { once: true });
    }

    const report = (loaded: number, total: number) =>
      onProgress?.({ loaded: Math.min(loaded, total), total });

    try {
      const meta = await this.repo.getMetadata(target.key);
      if (controller.signal.aborted) {
        const saved = await this.repo.getPart(target.key);
        return this.cancelled(target, saved, saved?.byteLength ?? 0, report);
      }
      const existing = await this.repo.getBytes(target.key);
      if (existing && existing.byteLength === target.size && existing.byteLength > 0) {
        const exactMetadata = meta && !meta.partSize && meta.version === target.version && meta.sha256 === target.sha256;
        options.onVerifying?.();
        if ((options.verifyExisting === false && exactMetadata) || (await sha256Hex(existing)) === target.sha256) {
          // Recover metadata after eviction/version changes without downloading
          // bytes that already match the current pinned manifest exactly.
          if (!exactMetadata) {
            await this.repo.deletePart(target.key);
            await this.repo.setMetadata({ key: target.key, version: target.version,
              sha256: target.sha256, size: target.size, downloadedAt: Date.now(), storage: this.repo.backend });
          }
          report(target.size, target.size);
          return { status: "present", loaded: target.size, total: target.size };
        }
        await this.repo.deleteBytes(target.key);
        await this.repo.deleteMetadata(target.key);
      }

      const compatible = meta?.version === target.version && meta.sha256 === target.sha256 && meta.size === target.size;
      if (!compatible) await this.repo.deletePart(target.key);
      const available = await this.repo.availableBytes();
      // Partial and final copies coexist while committing a verified download.
      if (available !== null && available < target.size * 2) throw new Error("فضای ذخیره‌سازی مرورگر کافی نیست.");
      let part = resume && compatible ? await this.repo.getPart(target.key) : null;
      let startAt = part?.byteLength ?? 0;
      if (startAt >= target.size) {
        await this.repo.deletePart(target.key);
        part = null;
        startAt = 0;
      }

      const headers: Record<string, string> = {};
      if (startAt > 0) headers.Range = `bytes=${startAt}-`;
      let response: Response;
      try {
        response = await this.fetchImpl(target.url, {
          method: "GET",
          headers,
          signal: controller.signal,
          credentials: "same-origin",
        });
      } catch (error) {
        if (controller.signal.aborted) {
          return this.cancelled(target, part, startAt, report);
        }
        return {
          status: "error",
          loaded: startAt,
          total: target.size,
          message: error instanceof Error ? error.message : String(error),
        };
      }

      if (!response.ok && response.status !== 206) {
        return {
          status: "error",
          loaded: startAt,
          total: target.size,
          message: `HTTP ${response.status}`,
        };
      }
      if (controller.signal.aborted) {
        await response.body?.cancel().catch(() => undefined);
        return this.cancelled(target, part, startAt, report);
      }
      if (startAt > 0 && response.status !== 206) {
        // The server ignored Range: a retry cannot continue, start clean.
        await this.repo.deletePart(target.key);
        part = null;
        startAt = 0;
      }

      if (response.status === 206) {
        const range = /^bytes (\d+)-(\d+)\/(\d+)$/.exec(response.headers.get("content-range") ?? "");
        if (!range || Number(range[1]) !== startAt || Number(range[3]) !== target.size ||
            Number(range[2]) < startAt || Number(range[2]) >= target.size) {
          await response.body?.cancel().catch(() => undefined);
          await this.repo.deletePart(target.key);
          return { status: "error", loaded: 0, total: target.size, message: "invalid Content-Range; retry download" };
        }
      }
      // The pinned manifest, not a possibly encoded HTTP Content-Length,
      // defines the final byte budget and honest download progress.
      const total = target.size;

      report(startAt, total);
      const chunks: Uint8Array[] = part ? [part] : [];
      let loaded = startAt;
      let nextPersist = Math.max(PERSIST_EVERY_BYTES, startAt * 2);
      const reader = response.body?.getReader();
      if (!reader) {
        const buffer = new Uint8Array(await response.arrayBuffer());
        chunks.push(buffer);
        loaded += buffer.byteLength;
        report(loaded, total);
      } else {
        const abortReader = () => { void reader.cancel().catch(() => undefined); };
        controller.signal.addEventListener("abort", abortReader, { once: true });
        try {
          for (;;) {
            let read: ReadableStreamReadResult<Uint8Array>;
            try {
              read = await reader.read();
            } catch (error) {
              if (controller.signal.aborted) {
                return this.persistCancelled(target, chunks, loaded, report);
              }
              await this.persistPart(target, chunks, loaded);
              return {
                status: "error",
                loaded,
                total,
                message: error instanceof Error ? error.message : String(error),
              };
            }
            if (controller.signal.aborted) {
              await reader.cancel().catch(() => undefined);
              return this.persistCancelled(target, chunks, loaded, report);
            }
            if (read.done) break;
            const value = read.value;
            if (value && loaded + value.byteLength > target.size) {
              await reader.cancel().catch(() => undefined);
              await this.repo.deletePart(target.key);
              return { status: "error", loaded, total: target.size, message: "download exceeds manifest size" };
            }
            if (value && value.byteLength > 0) {
              chunks.push(value);
              loaded += value.byteLength;
              report(loaded, total);
            }
            if (loaded >= nextPersist) {
              await this.persistPart(target, chunks, loaded);
              nextPersist = Math.max(nextPersist * 2, loaded + PERSIST_EVERY_BYTES);
            }
          }
        } finally {
          controller.signal.removeEventListener("abort", abortReader);
          reader.releaseLock();
        }
      }

      const bytes = concat(chunks, loaded);
      if (bytes.byteLength !== target.size) {
        await this.persistPart(target, chunks, bytes.byteLength);
        return {
          status: "error",
          loaded: bytes.byteLength,
          total: target.size,
          message: "size mismatch",
        };
      }
      options.onVerifying?.();
      const actual = await sha256Hex(bytes);
      if (actual !== target.sha256) {
        await this.repo.deletePart(target.key);
        await this.repo.deleteBytes(target.key);
        await this.repo.deleteMetadata(target.key);
        return {
          status: "corrupt",
          loaded: bytes.byteLength,
          total: target.size,
          expected: target.sha256,
          actual,
        };
      }

      if (controller.signal.aborted) return this.persistCancelled(target, chunks, loaded, report);
      await this.repo.putBytes(target.key, bytes);
      await this.repo.deletePart(target.key);
      await this.repo.setMetadata({
        key: target.key,
        version: target.version,
        sha256: target.sha256,
        size: bytes.byteLength,
        downloadedAt: Date.now(),
        storage: this.repo.backend,
      });
      report(bytes.byteLength, target.size);
      return { status: "completed", loaded: bytes.byteLength, total: target.size };
    } catch (error) {
      const storageError = error instanceof DOMException && error.name === "QuotaExceededError";
      return { status: "error", loaded: 0, total: target.size,
        message: storageError
          ? "فضای ذخیره‌سازی دستگاه کافی نیست؛ فضای آزاد کنید و دوباره تلاش کنید."
          : error instanceof Error ? error.message : "ذخیره‌سازی مرورگر یا شبکه با خطا مواجه شد" };
    } finally {
      signal?.removeEventListener("abort", onAbort);
    }
  }

  private async cancelled(
    target: DownloadTarget,
    part: Uint8Array | null,
    loaded: number,
    report: (loaded: number, total: number) => void,
  ): Promise<DownloadOutcome> {
    if (part && part.byteLength > 0) {
      await this.persistPart(target, [part], part.byteLength);
    }
    report(loaded, target.size);
    return { status: "cancelled", loaded, total: target.size };
  }

  private async persistCancelled(
    target: DownloadTarget,
    chunks: Uint8Array[],
    loaded: number,
    report: (loaded: number, total: number) => void,
  ): Promise<DownloadOutcome> {
    await this.persistPart(target, chunks, loaded);
    report(loaded, target.size);
    return { status: "cancelled", loaded, total: target.size };
  }

  private async persistPart(
    target: DownloadTarget,
    chunks: Uint8Array[],
    loaded: number,
  ): Promise<void> {
    if (loaded <= 0) return;
    await this.repo.putPart(target.key, concat(chunks, loaded));
    await this.repo.setMetadata({
      key: target.key,
      version: target.version,
      sha256: target.sha256,
      size: target.size,
      downloadedAt: Date.now(),
      storage: this.repo.backend,
      partSize: loaded,
    });
  }
}

export function concat(chunks: Uint8Array[], total: number): Uint8Array {
  const out = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    if (offset + chunk.byteLength > total) {
      out.set(chunk.subarray(0, total - offset), offset);
      break;
    }
    out.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return out;
}
