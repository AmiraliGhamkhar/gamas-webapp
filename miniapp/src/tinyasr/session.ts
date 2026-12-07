/**
 * Client-side orchestration: storage, downloads, the worker, and transcript
 * state. The page talks to this object; it never touches the worker or the
 * repository directly.
 */

import { builtinManifest, resolveAsset, STORAGE_KEYS, type TinyAsrManifest } from "./manifest";
import { TinyAsrRepository, type ModelMetadata } from "./storage";
import { ModelDownloader, type DownloadOutcome } from "./download";
import { decodeToMono16k, MediaDecodeError, validatePcm, MAX_MEDIA_SECONDS, type DecodedMedia } from "./media";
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
  onerror?: ((event: ErrorEvent) => void) | null;
  onmessageerror?: ((event: MessageEvent) => void) | null;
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
  audioDecode: boolean;
  microphone: boolean;
}

export type RuntimeVariant = "mt-relaxed" | "mt" | "relaxed" | "single";

export interface InstallProgress {
  phase: "wasm" | "model" | "vad" | "para" | "verifying" | "initializing";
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

function persistentAssetKey(base: string, asset: { sha256: string }, version: number): string {
  // Immutable content-addressed keys keep the last verified version available
  // until a replacement has downloaded, verified, and loaded successfully.
  return `${base}:v${version}:${asset.sha256}`;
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
  private operation: "install" | "file" | "live" | null = null;
  private initFlight: Promise<RuntimeVariant> | null = null;
  private installFlight: { id: string; promise: Promise<ModelMetadata | null> } | null = null;
  private installAbort: AbortController | null = null;
  private rejectPending: ((error: Error) => void) | null = null;
  private liveSamples = 0;
  readonly timings = { downloadAndVerificationMs: 0, initializationMs: 0, modelLoadMs: 0,
    inferenceMs: 0, coldStartMs: 0, warmReuseMs: 0, completedFiles: 0, failedFiles: 0 };

  private workerRequest<T>(work: (resolve: (value: T) => void, reject: (error: Error) => void) => void,
                           signal?: AbortSignal, timeoutMs = 120000): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      let settled = false;
      const finish = (error?: Error, value?: T) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        signal?.removeEventListener("abort", abort);
        this.rejectPending = null;
        if (error) reject(error); else resolve(value as T);
      };
      const abort = () => finish(new Error("دانلود لغو شد"));
      const timer = setTimeout(() => {
        finish(new Error("زمان پاسخ موتور محلی پایان یافت؛ دوباره بارگذاری کنید."));
        this.teardownWorker();
      }, timeoutMs);
      this.rejectPending = (error) => finish(error);
      signal?.addEventListener("abort", abort, { once: true });
      if (signal?.aborted) { abort(); return; }
      try { work(value => finish(undefined, value), error => finish(error)); }
      catch (error) { finish(error instanceof Error ? error : new Error(String(error))); }
    });
  }

  private assertIdle(): void {
    if (this.operation) throw new Error("موتور محلی مشغول است؛ تا پایان عملیات صبر کنید.");
  }


  constructor(
    repo: TinyAsrRepository,
    manifest: TinyAsrManifest = builtinManifest(),
    workerFactory?: WorkerFactory,
    fetchImpl?: typeof fetch,
  ) {
    this.repo = repo;
    this.manifest = manifest;
    this.downloader = new ModelDownloader(repo, fetchImpl);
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
      audioDecode: typeof window !== "undefined" &&
        !!(window.AudioContext || (window as unknown as { webkitAudioContext?: unknown }).webkitAudioContext) &&
        typeof OfflineAudioContext !== "undefined",
      microphone: typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia && typeof AudioWorkletNode !== "undefined",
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
  init(onProgress?: (progress: InstallProgress) => void, signal?: AbortSignal): Promise<RuntimeVariant> {
    if (this.ready && this.worker) return Promise.resolve(this.variant);
    if (this.initFlight) return this.initFlight;
    const started = performance.now();
    this.initFlight = this.initialize(onProgress, signal).finally(() => {
      this.timings.initializationMs = performance.now() - started;
      this.initFlight = null;
    });
    return this.initFlight;
  }

  private async initialize(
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
        this.teardownWorker(false);
        if (signal?.aborted) throw error;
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
    const key = persistentAssetKey(STORAGE_KEYS.wasm(asset.file), asset, this.manifest.apiVersion);
    const bytes = await this.ensureAsset(asset, key, "wasm", "موتور WASM", onProgress, signal);
    if (!bytes) throw new Error("موتور WASM در حافظه یافت نشد");
    const caps = this.capabilities();
    const worker = this.workerFactory();
    this.worker = worker;
    const crash = () => {
      const error = new Error("موتور محلی متوقف شد؛ مدل را دوباره بارگذاری کنید.");
      this.rejectPending?.(error);
      this.callbacks.onError?.(error.message);
      this.teardownWorker();
    };
    worker.onerror = crash;
    worker.onmessageerror = crash;
    const shared = variant.startsWith("mt");
    await this.workerRequest<void>((resolve, reject) => {
      let settled = false;
      worker.onmessage = (event: MessageEvent) => {
        const data = event.data as { type?: string; text?: string; version?: number };
        if (data?.type === "ready") {
          settled = true;
          if (data.version !== this.manifest.apiVersion) reject(new Error("نسخهٔ موتور WASM با مدل سازگار نیست."));
          else resolve();
        } else if (data?.type === "error") {
          if (!settled) {
            settled = true;
            reject(new Error(data.text || "خطای موتور"));
          }
        }
      };
      const wasm = toArrayBuffer(bytes);
      worker.postMessage({ type: "init", wasm, threads: shared ? caps.threads : 1, shared }, [wasm]);
    }, signal);
  }

  private teardownWorker(releaseOperation = true): void {
    this.rejectPending?.(new Error("عملیات محلی لغو شد"));
    this.rejectPending = null;
    const worker = this.worker;
    this.worker = null;
    this.currentJobId = null;
    if (releaseOperation) this.operation = null;
    this.callbacks = {};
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
    this.installAbort?.abort();
    this.teardownWorker();
    const pending = this.installFlight?.promise;
    if (pending) void pending.finally(() => this.repo.close()).catch(() => undefined);
    else this.repo.close();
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
    const started = performance.now();
    const outcome = await this.downloader.download(
      { key, version: this.manifest.apiVersion, url, sha256: asset.sha256, size: asset.size },
      {
        signal, verifyExisting: true,
        onProgress: (p) => onProgress?.({ phase, label, loaded: p.loaded, total: p.total }),
        onVerifying: () => onProgress?.({ phase: "verifying", label: `${label}؛ بررسی یکپارچگی`, loaded: asset.size, total: asset.size }),
      },
    );
    this.timings.downloadAndVerificationMs += performance.now() - started;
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
  installModel(modelId: string, onProgress?: (progress: InstallProgress) => void,
               signal?: AbortSignal): Promise<ModelMetadata | null> {
    if (signal?.aborted) return Promise.reject(new Error("دانلود لغو شد"));
    if (this.installFlight?.id === modelId) return this.installFlight.promise;
    this.assertIdle();
    if (this.loadedKey === STORAGE_KEYS.asr(modelId) && this.ready) {
      const started = performance.now();
      return this.repo.getMetadata(this.loadedKey).then(meta => {
        this.timings.warmReuseMs = performance.now() - started;
        return meta;
      });
    }
    this.operation = "install";
    // Ask the browser to protect the origin's local data where supported.
    // Persistence is advisory; browser/device eviction can still occur.
    void this.repo.requestPersistence();
    const controller = new AbortController();
    this.installAbort = controller;
    const abort = () => controller.abort();
    signal?.addEventListener("abort", abort, { once: true });
    if (signal?.aborted) abort();
    const started = performance.now();
    this.timings.downloadAndVerificationMs = 0;
    const promise = this.install(modelId, onProgress, controller.signal).then(meta => {
      this.timings.coldStartMs = performance.now() - started;
      return meta;
    }).finally(() => {
      signal?.removeEventListener("abort", abort);
      this.installFlight = null;
      this.installAbort = null;
      this.operation = null;
    });
    this.installFlight = { id: modelId, promise };
    return promise;
  }

  private async install(
    modelId: string,
    onProgress?: (progress: InstallProgress) => void,
    signal?: AbortSignal,
  ): Promise<ModelMetadata | null> {
    const model = this.manifest.models.find((entry) => entry.id === modelId);
    if (!model) throw new Error(`مدل ${modelId} در فهرست پشتیبانی‌شده نیست`);
    await this.init(onProgress, signal);
    const asrKey = persistentAssetKey(STORAGE_KEYS.asr(model.id), model.asr, this.manifest.apiVersion);
    const asr = await this.ensureAsset(model.asr, asrKey, "model", "مدل تشخیص گفتار", onProgress, signal);
    const vadKey = persistentAssetKey(STORAGE_KEYS.vad, model.vad, this.manifest.apiVersion);
    const paraKey = persistentAssetKey(STORAGE_KEYS.para, model.para, this.manifest.apiVersion);
    const vad = await this.ensureAsset(model.vad, vadKey, "vad", "مدل VAD", onProgress, signal);
    const para = await this.ensureAsset(model.para, paraKey, "para", "مدل پاراگراف‌بندی", onProgress, signal);
    onProgress?.({ phase: "initializing", label: "بارگذاری مدل", loaded: 0, total: 1 });
    const started = performance.now();
    const loaded = await this.loadModelInWorker(model.id, asrKey, asr, model.langs, vad, para, signal);
    this.timings.modelLoadMs = performance.now() - started;
    return loaded;
  }

  private loadModelInWorker(
    modelId: string,
    key: string,
    bytes: Uint8Array,
    langs: string[],
    vad?: Uint8Array | null,
    para?: Uint8Array | null,
    signal?: AbortSignal,
  ): Promise<ModelMetadata | null> {
    this.events = [];
    return this.workerRequest<ModelMetadata | null>((resolve, reject) => {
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
          void this.repo.getMetadata(key).then(resolve, reject);
        } else if (data?.type === "error") {
          if (!settled) {
            settled = true;
            reject(new Error(data.text || "خطای بارگذاری مدل"));
          }
        }
      };
      const asr = toArrayBuffer(bytes), vadBuffer = vad ? toArrayBuffer(vad) : undefined;
      const paraBuffer = para ? toArrayBuffer(para) : undefined;
      worker.postMessage({ type: "model", id: modelId, key, bytes: asr, langs,
        vad: vadBuffer, para: paraBuffer }, [asr, ...(vadBuffer ? [vadBuffer] : []), ...(paraBuffer ? [paraBuffer] : [])]);
    }, signal);
  }

  get loadedModelKey(): string | null {
    return this.loadedKey;
  }

  isReady(): boolean {
    return this.ready;
  }

  isBusy(): boolean { return this.operation !== null; }

  // -------------------------------------------------------------- file job
  async transcribeFile(
    source: Blob,
    langs: string[],
    callbacks: SessionCallbacks = {},
  ): Promise<FileJobResult> {
    this.assertIdle();
    this.operation = "file";
    try {
      const decoded = await decodeToMono16k(source);
      validatePcm(decoded);
      return await this.runPcm(decoded, langs, callbacks);
    } finally { this.operation = null; this.currentJobId = null; }
  }

  async transcribePcm(decoded: DecodedMedia, langs: string[], callbacks: SessionCallbacks = {}): Promise<FileJobResult> {
    this.assertIdle();
    validatePcm(decoded);
    this.operation = "file";
    try {
      const result = await this.runPcm(decoded, langs, callbacks);
      this.timings.completedFiles += 1;
      return result;
    } catch (error) { this.timings.failedFiles += 1; this.teardownWorker(); throw error; }
    finally { this.operation = null; this.currentJobId = null; this.callbacks = {}; }
  }

  private async runPcm(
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

    await this.workerRequest<void>((resolve, reject) => {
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
          reject(new Error("عملیات محلی پیش از تکمیل متوقف شد"));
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
        }
      };
      try {
        this.send(
          { type: "file", id, key: this.loadedKey, pcm, langs: langs.join(",") },
          [pcm.buffer],
        );
      } catch (error) {
        reject(error instanceof Error ? error : new Error(String(error)));
      }
    }, undefined, 2 * 60 * 60 * 1000);

    if (failed) { this.teardownWorker(); throw new Error(failed); }
    this.timings.inferenceMs = performance.now() - startedAt;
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
    this.assertIdle();
    if (!this.loadedKey) throw new Error("مدلی بارگذاری نشده است");
    this.operation = "live";
    this.liveSamples = 0;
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
        this.teardownWorker();
      } else if (data.type === "stopped") {
        this.currentJobId = null;
        this.operation = null;
        this.emitTranscript(this.events, false);
      }
    };
    this.send({ type: "start", id, key: this.loadedKey, langs: langs.join(","), startLang });
  }

  pushAudio(pcm: Float32Array): void {
    if (!this.currentJobId || this.operation !== "live") return;
    this.liveSamples += pcm.length;
    if (this.liveSamples > MAX_MEDIA_SECONDS * 16000) {
      this.stopLiveSession();
      this.callbacks.onError?.("ضبط به محدودیت یک ساعت رسید.");
      return;
    }
    const copy = new Float32Array(pcm);
    this.send({ type: "audio", id: this.currentJobId, pcm: copy }, [copy.buffer]);
  }

  stopLiveSession(): void {
    if (this.operation !== "live" || !this.currentJobId) return;
    this.send({ type: "stop" });
  }

  cancel(): void {
    this.installAbort?.abort();
    // File inference is synchronous WASM: a queued cancel cannot interrupt it.
    // Termination rejects the waiter; verified disk bytes survive for reload.
    this.teardownWorker();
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
    const definition = this.manifest.models.find(model => model.id === modelId);
    const key = definition ? persistentAssetKey(STORAGE_KEYS.asr(modelId), definition.asr, this.manifest.apiVersion) : STORAGE_KEYS.asr(modelId);
    const meta = await this.repo.getMetadata(key);
    if (!meta) return { installed: false, corrupted: false, metadata: null };
    const bytes = await this.repo.getBytes(key);
    if (!definition || meta.partSize || meta.version !== this.manifest.apiVersion ||
        meta.sha256 !== definition.asr.sha256 || !bytes || bytes.byteLength !== definition.asr.size) {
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
    this.assertIdle();
    this.teardownWorker();
    const keys = (await this.repo.listMetadata())
      .map((meta) => meta.key)
      .filter((key) => /^(?:asr:|wasm:|vad:|para:)/.test(key));
    // Include current keys even if a prior process died before metadata commit.
    keys.push(...this.manifest.models.map((model) => persistentAssetKey(
      STORAGE_KEYS.asr(model.id), model.asr, this.manifest.apiVersion)));
    for (const key of keys) {
      await this.repo.deleteBytes(key);
      await this.repo.deleteMetadata(key);
    }
    this.loadedKey = null;
  }

  async deleteModel(modelId: string): Promise<void> {
    this.assertIdle();
    const prefix = `${STORAGE_KEYS.asr(modelId)}:`;
    const keys = (await this.repo.listMetadata()).map((meta) => meta.key)
      .filter((key) => key === STORAGE_KEYS.asr(modelId) || key.startsWith(prefix));
    if (this.loadedKey && keys.includes(this.loadedKey)) this.teardownWorker();
    for (const key of keys) {
      await this.repo.deleteBytes(key);
      await this.repo.deleteMetadata(key);
    }
    if (this.loadedKey && keys.includes(this.loadedKey)) this.loadedKey = null;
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
