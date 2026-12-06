/**
 * Client-side orchestration: storage, downloads, the worker, and transcript
 * state. The page talks to this object; it never touches the worker or the
 * repository directly.
 */

import { builtinManifest, resolveAsset, STORAGE_KEYS, type TinyAsrManifest } from "./manifest";
import { TinyAsrRepository, type ModelMetadata } from "./storage";
import { ModelDownloader, type DownloadOutcome } from "./download";
import { decodeToMono16k, inspectMedia, MediaDecodeError, type DecodedMedia } from "./media";
import {
  eventsToTranscript,
  partialWords,
  wordsToText,
  type Transcript,
  type TinyAsrEvent,
} from "./protocol";
import { sha256Hex } from "./integrity";

/** The narrow slice of `Worker` the session depends on (testable). */
export interface WorkerLike {
  postMessage(message: unknown, transfer?: Transferable[]): void;
  terminate(): void;
  set onmessage(handler: ((event: MessageEvent) => void) | null);
  addEventListener?(type: "message", listener: (event: MessageEvent) => void): void;
}

export type WorkerFactory = () => WorkerLike;

export interface AsrCapabilities {
  crossOriginIsolated: boolean;
  sharedArrayBuffer: boolean;
  worker: boolean;
  wasm: boolean;
  /** True when a multi-thread wasm build may be used. */
  multithread: boolean;
  threads: number;
}

export type RuntimeVariant = "mt-relaxed" | "mt" | "relaxed" | "single";

export interface InstallProgress {
  phase: "wasm" | "model" | "vad" | "para";
  label: string;
  loaded: number;
  total: number;
}

export interface FileJobResult {
  transcript: Transcript;
  durationSec: number;
  /** Real-time factor: transcription wall time / audio duration. */
  rtf: number;
  lang: string | null;
}

export interface SessionCallbacks {
  onTranscript?: (transcript: Transcript, live: boolean) => void;
  onProgress?: (done: number, lang: string | null) => void;
  onError?: (message: string) => void;
}

export class AsrSession {
  readonly repo: TinyAsrRepository;
  readonly manifest: TinyAsrManifest;
  private readonly downloader: ModelDownloader;
  private worker: WorkerLike | null = null;
  private workerFactory: WorkerFactory;
  private events: TinyAsrEvent[] = [];
  private callbacks: SessionCallbacks = {};
  private currentJobId: string | null = null;
  private ready = false;
  private loadedKey: string | null = null;
  private variant: RuntimeVariant = "single";
  private readonly fetchImpl: typeof fetch;

  constructor(
    repo: TinyAsrRepository,
    manifest: TinyAsrManifest = builtinManifest(),
    workerFactory?: WorkerFactory,
    fetchImpl?: typeof fetch,
  ) {
    this.repo = repo;
    this.manifest = manifest;
    this.downloader = new ModelDownloader(repo, fetchImpl);
    this.fetchImpl = fetchImpl ?? ((...args: Parameters<typeof fetch>) => fetch(...args));
    this.workerFactory =
      workerFactory ??
      (() => new Worker(new URL("./worker.ts", import.meta.url), { type: "module" }) as unknown as WorkerLike);
  }

  // ------------------------------------------------------------- capabilities
  capabilities(): AsrCapabilities {
    const crossOriginIsolated =
      typeof self !== "undefined" && (self as { crossOriginIsolated?: boolean }).crossOriginIsolated === true;
    const sharedArrayBuffer = typeof SharedArrayBuffer !== "undefined";
    const worker = typeof Worker !== "undefined";
    const wasm = typeof WebAssembly !== "undefined";
    const cores = typeof navigator !== "undefined" ? navigator.hardwareConcurrency || 1 : 1;
    const multithread = crossOriginIsolated && sharedArrayBuffer && worker && wasm && cores > 1;
    return {
      crossOriginIsolated,
      sharedArrayBuffer,
      worker,
      wasm,
      multithread,
      threads: multithread ? Math.min(4, cores) : 1,
    };
  }

  /** Runtime variants in preference order for this browser. */
  variantOrder(): RuntimeVariant[] {
    const caps = this.capabilities();
    const order: RuntimeVariant[] = [];
    if (caps.multithread) order.push("mt-relaxed", "mt");
    order.push("relaxed", "single");
    return order;
  }

  private variantAsset(variant: RuntimeVariant) {
    const runtime = this.manifest.runtime;
    if (variant === "mt-relaxed") return runtime.wasmMtRelaxed;
    if (variant === "mt") return runtime.wasmMt;
    if (variant === "relaxed") return runtime.wasmRelaxed;
    return runtime.wasm;
  }

  // ---------------------------------------------------------------- lifecycle
  async init(
    onProgress?: (progress: InstallProgress) => void,
    signal?: AbortSignal,
  ): Promise<RuntimeVariant> {
    const caps = this.capabilities();
    if (!caps.worker || !caps.wasm) {
      throw new MediaDecodeError("مرورگر شما Web Worker یا WebAssembly را پشتیبانی نمی‌کند.");
    }
    const order = this.variantOrder();
    let lastError: unknown = null;
    for (const variant of order) {
      try {
        await this.startWorker(variant, onProgress, signal);
        this.variant = variant;
        this.ready = true;
        return variant;
      } catch (error) {
        lastError = error;
        this.teardownWorker();
      }
    }
    throw lastError instanceof Error
      ? lastError
      : new Error("راه‌اندازی موتور تشخیص صدا ممکن نشد");
  }

  private async startWorker(
    variant: RuntimeVariant,
    onProgress?: (progress: InstallProgress) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const asset = this.variantAsset(variant);
    const key = STORAGE_KEYS.wasm(asset.file);
    await this.ensureAsset(asset, key, "wasm", "موتور WASM", onProgress, signal);
    const bytes = await this.repo.getBytes(key);
    if (!bytes) throw new Error("موتور WASM در حافظه یافت نشد");
    const caps = this.capabilities();
    const worker = this.workerFactory();
    this.worker = worker;
    const shared = variant.startsWith("mt");
    await new Promise<void>((resolve, reject) => {
      let settled = false;
      worker.onmessage = (event: MessageEvent) => {
        const data = event.data as { type?: string; text?: string; version?: number };
        if (data?.type === "ready") {
          settled = true;
          resolve();
        } else if (data?.type === "error") {
          if (!settled) {
            settled = true;
            reject(new Error(data.text || "خطای موتور"));
          }
        }
      };
      worker.postMessage({
        type: "init",
        wasm: toArrayBuffer(bytes),
        threads: shared ? caps.threads : 1,
        shared,
      });
    });
  }

  private teardownWorker(): void {
    const worker = this.worker;
    this.worker = null;
    this.ready = false;
    this.loadedKey = null;
    if (!worker) return;
    // Ask the worker to terminate its helper workers first; terminating the
    // parent immediately would orphan them.
    try {
      worker.postMessage({ type: "dispose" });
    } catch {
      /* ignore */
    }
    setTimeout(() => {
      try {
        worker.terminate();
      } catch {
        /* ignore */
      }
    }, 25);
  }

  dispose(): void {
    this.teardownWorker();
  }

  private send(message: unknown, transfer?: Transferable[]): void {
    if (!this.worker) throw new Error("worker در دسترس نیست");
    this.worker.postMessage(message, transfer);
  }

  // ------------------------------------------------------------------ assets
  private async ensureAsset(
    asset: { file: string; sha256: string; size: number; url?: string },
    key: string,
    phase: InstallProgress["phase"],
    label: string,
    onProgress?: (progress: InstallProgress) => void,
    signal?: AbortSignal,
  ): Promise<Uint8Array> {
    const url = asset.url ?? resolveAsset("", asset.file);
    const outcome = await this.downloader.download(
      { key, version: this.manifest.apiVersion, url, sha256: asset.sha256, size: asset.size },
      {
        signal,
        onProgress: (p) => onProgress?.({ phase, label, loaded: p.loaded, total: p.total }),
      },
    );
    if (outcome.status === "cancelled") throw new Error("دانلود لغو شد");
    if (outcome.status === "error") throw new Error(`${label}: ${outcome.message}`);
    if (outcome.status === "corrupt") {
      throw new Error(`${label}: خرابی یا عدم تطابق هش SHA-256`);
    }
    const bytes = await this.repo.getBytes(key);
    if (!bytes) throw new Error(`${label} ذخیره نشد`);
    return bytes;
  }

  /** Download (or reuse) every file a model needs, then load it in the worker. */
  async installModel(
    modelId: string,
    onProgress?: (progress: InstallProgress) => void,
    signal?: AbortSignal,
  ): Promise<ModelMetadata | null> {
    const model = this.manifest.models.find((entry) => entry.id === modelId);
    if (!model) throw new Error(`مدل ${modelId} در فهرست پشتیبانی‌شده نیست`);
    await this.init(onProgress, signal);
    const asrKey = STORAGE_KEYS.asr(model.id);
    await this.ensureAsset(model.asr, asrKey, "model", "مدل تشخیص گفتار", onProgress, signal);
    await this.ensureAsset(model.vad, STORAGE_KEYS.vad, "vad", "مدل VAD", onProgress, signal);
    await this.ensureAsset(model.para, STORAGE_KEYS.para, "para", "مدل پاراگراف‌بندی", onProgress, signal);

    const asr = await this.repo.getBytes(asrKey);
    if (!asr) throw new Error("مدل تشخیص گفتار ذخیره نشد");
    const vad = await this.repo.getBytes(STORAGE_KEYS.vad);
    const para = await this.repo.getBytes(STORAGE_KEYS.para);
    const loaded = await this.loadModelInWorker(model.id, asrKey, asr, model.langs, vad, para);
    return loaded;
  }

  private loadModelInWorker(
    modelId: string,
    key: string,
    bytes: Uint8Array,
    langs: string[],
    vad?: Uint8Array | null,
    para?: Uint8Array | null,
  ): Promise<ModelMetadata | null> {
    this.events = [];
    return new Promise((resolve, reject) => {
      const worker = this.worker;
      if (!worker) {
        reject(new Error("worker در دسترس نیست"));
        return;
      }
      let settled = false;
      worker.onmessage = (event: MessageEvent) => {
        const data = event.data as { type?: string; text?: string; key?: string };
        if (data?.type === "loaded" && data.key === key) {
          settled = true;
          this.loadedKey = key;
          void this.repo.getMetadata(key).then(resolve);
        } else if (data?.type === "error") {
          if (!settled) {
            settled = true;
            reject(new Error(data.text || "خطای بارگذاری مدل"));
          }
        }
      };
      worker.postMessage({
        type: "model",
        id: modelId,
        key,
        bytes: toArrayBuffer(bytes),
        langs,
        vad: vad ? toArrayBuffer(vad) : undefined,
        para: para ? toArrayBuffer(para) : undefined,
      });
    });
  }

  get loadedModelKey(): string | null {
    return this.loadedKey;
  }

  isReady(): boolean {
    return this.ready;
  }

  // -------------------------------------------------------------- file job
  async transcribeFile(
    source: Blob,
    langs: string[],
    callbacks: SessionCallbacks = {},
  ): Promise<FileJobResult> {
    const decoded = await decodeToMono16k(source);
    return this.transcribePcm(decoded, langs, callbacks);
  }

  async transcribePcm(
    decoded: DecodedMedia,
    langs: string[],
    callbacks: SessionCallbacks = {},
  ): Promise<FileJobResult> {
    if (!this.loadedKey) throw new Error("مدلی بارگذاری نشده است");
    this.callbacks = callbacks;
    this.events = [];
    const startedAt = performance.now();
    const id = `file-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    this.currentJobId = id;
    const pcm = decoded.pcm;
    const events: TinyAsrEvent[] = [];
    let lang: string | null = null;
    let done = 0;
    let failed: string | null = null;

    await new Promise<void>((resolve, reject) => {
      const worker = this.worker;
      if (!worker) {
        reject(new Error("worker در دسترس نیست"));
        return;
      }
      worker.onmessage = (event: MessageEvent) => {
        const data = event.data as {
          type?: string;
          id?: string;
          ev?: TinyAsrEvent[];
          text?: string;
          done?: number;
          lang?: string | null;
        };
        // `error` and `stopped` are worker-wide messages without a job id.
        if (data?.type === "error") {
          failed = data.text || "خطای تشخیص گفتار";
          resolve();
          return;
        }
        if (data?.type === "stopped") {
          if (failed === null) resolve();
          return;
        }
        if (!data || data.id !== id) return;
        switch (data.type) {
          case "events":
            if (data.ev?.length) {
              events.push(...data.ev);
              this.events.push(...data.ev);
              this.emitTranscript(events, true);
            }
            break;
          case "progress":
            done = typeof data.done === "number" ? data.done : done;
            lang = data.lang ?? lang;
            callbacks.onProgress?.(done, lang);
            break;
          case "filedone":
            resolve();
            break;
          case "error":
            failed = data.text || "خطای تشخیص گفتار";
            resolve();
            break;
          case "stopped":
            if (failed === null) resolve();
            break;
        }
      };
      try {
        this.send(
          { type: "file", id, key: this.loadedKey, pcm, langs: langs.join(",") },
          [pcm.buffer],
        );
      } catch (error) {
        reject(error);
      }
    });

    if (failed) throw new Error(failed);
    const transcript = eventsToTranscript(events);
    const elapsed = (performance.now() - startedAt) / 1000;
    return {
      transcript,
      durationSec: decoded.durationSec,
      rtf: decoded.durationSec > 0 ? elapsed / decoded.durationSec : 0,
      lang: transcript.lang ?? lang,
    };
  }

  // ----------------------------------------------------------- live session
  startLiveSession(langs: string[], startLang?: string, callbacks: SessionCallbacks = {}): void {
    if (!this.loadedKey) throw new Error("مدلی بارگذاری نشده است");
    this.callbacks = callbacks;
    this.events = [];
    const id = `live-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    this.currentJobId = id;
    const worker = this.worker;
    if (!worker) throw new Error("worker در دسترس نیست");
    worker.onmessage = (event: MessageEvent) => {
      const data = event.data as { type?: string; id?: string; ev?: TinyAsrEvent[]; text?: string };
      if (!data || (data.id && data.id !== id)) return;
      if (data.type === "events" && data.ev?.length) {
        this.events.push(...data.ev);
        this.emitTranscript(this.events, true);
      } else if (data.type === "error") {
        callbacks.onError?.(data.text || "خطای تشخیص گفتار");
      }
    };
    this.send({ type: "start", id, key: this.loadedKey, langs: langs.join(","), startLang });
  }

  pushAudio(pcm: Float32Array): void {
    if (!this.currentJobId) return;
    const copy = new Float32Array(pcm);
    this.send({ type: "audio", id: this.currentJobId, pcm: copy }, [copy.buffer]);
  }

  stopLiveSession(): void {
    this.send({ type: "stop" });
    this.currentJobId = null;
    this.emitTranscript(this.events, false);
  }

  cancel(): void {
    if (this.currentJobId) this.send({ type: "cancel", id: this.currentJobId });
    this.currentJobId = null;
  }

  private emitTranscript(events: TinyAsrEvent[], live: boolean): void {
    const transcript = eventsToTranscript(events);
    if (live) {
      const extra = partialWords(events);
      const words = transcript.words.concat(extra);
      this.callbacks.onTranscript?.(
        { ...transcript, words, text: wordsToText(words).trim() },
        true,
      );
    } else {
      this.callbacks.onTranscript?.(transcript, false);
    }
  }

  // ------------------------------------------------------------- inspection
  async verifyInstalled(modelId: string): Promise<{
    installed: boolean;
    corrupted: boolean;
    metadata: ModelMetadata | null;
  }> {
    const key = STORAGE_KEYS.asr(modelId);
    const meta = await this.repo.getMetadata(key);
    if (!meta) return { installed: false, corrupted: false, metadata: null };
    const bytes = await this.repo.getBytes(key);
    if (!bytes || bytes.byteLength !== meta.size) {
      return { installed: false, corrupted: true, metadata: meta };
    }
    const digest = await sha256Hex(bytes);
    return {
      installed: digest === meta.sha256,
      corrupted: digest !== meta.sha256,
      metadata: meta,
    };
  }

  /** Delete every cached artifact (models, VAD, paragraph model, wasm). */
  async clearCache(): Promise<void> {
    const keys: string[] = [
      STORAGE_KEYS.vad,
      STORAGE_KEYS.para,
      ...this.manifest.models.map((model) => STORAGE_KEYS.asr(model.id)),
      ...[
        this.manifest.runtime.wasm,
        this.manifest.runtime.wasmRelaxed,
        this.manifest.runtime.wasmMt,
        this.manifest.runtime.wasmMtRelaxed,
      ].map((asset) => STORAGE_KEYS.wasm(asset.file)),
    ];
    for (const key of keys) {
      await this.repo.deleteBytes(key);
      await this.repo.deleteMetadata(key);
    }
    this.loadedKey = null;
  }

  async deleteModel(modelId: string): Promise<void> {
    await this.repo.deleteBytes(STORAGE_KEYS.asr(modelId));
    await this.repo.deleteMetadata(STORAGE_KEYS.asr(modelId));
    if (this.loadedKey === STORAGE_KEYS.asr(modelId)) this.loadedKey = null;
  }
}

function toArrayBuffer(bytes: Uint8Array): ArrayBuffer {
  return bytes.buffer.slice(
    bytes.byteOffset,
    bytes.byteOffset + bytes.byteLength,
  ) as ArrayBuffer;
}

export async function createSession(
  workerFactory?: WorkerFactory,
  fetchImpl?: typeof fetch,
): Promise<AsrSession> {
  const repo = await TinyAsrRepository.create();
  return new AsrSession(repo, builtinManifest(), workerFactory, fetchImpl);
}

export type { DownloadOutcome };
