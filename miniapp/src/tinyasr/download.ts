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
      const existing = await this.repo.getBytes(target.key);
      if (
        meta &&
        !meta.partSize &&
        meta.sha256 === target.sha256 &&
        existing &&
        existing.byteLength === target.size &&
        existing.byteLength > 0
      ) {
        if (!options.verifyExisting || (await sha256Hex(existing)) === target.sha256) {
          report(target.size, target.size);
          return { status: "present", loaded: target.size, total: target.size };
        }
        // Metadata lied or the bytes rotted: drop both and download again.
        await this.repo.deleteBytes(target.key);
        await this.repo.deleteMetadata(target.key);
      }

      let part = resume ? await this.repo.getPart(target.key) : null;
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

      const contentLength = Number(response.headers.get("content-length") ?? 0);
      const total =
        response.status === 206 && contentLength > 0
          ? startAt + contentLength
          : response.status === 206
            ? target.size
            : contentLength || target.size;

      report(startAt, total);
      const chunks: Uint8Array[] = part ? [part] : [];
      let loaded = startAt;
      let lastPersist = startAt;
      const reader = response.body?.getReader();
      if (!reader) {
        const buffer = new Uint8Array(await response.arrayBuffer());
        chunks.push(buffer);
        loaded += buffer.byteLength;
        report(loaded, total);
      } else {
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
          if (read.done) break;
          if (controller.signal.aborted) {
            return this.persistCancelled(target, chunks, loaded, report);
          }
          const value = read.value;
          if (value && value.byteLength > 0) {
            chunks.push(value);
            loaded += value.byteLength;
            report(loaded, total);
          }
          if (loaded - lastPersist >= PERSIST_EVERY_BYTES) {
            await this.persistPart(target, chunks, loaded);
            lastPersist = loaded;
          }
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
