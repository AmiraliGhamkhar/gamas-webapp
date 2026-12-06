/**
 * TinyASR Web Worker.
 *
 * Owns the wasm module and the recognizer model, and runs either a whole file
 * (`tinyasr_file_*`) or a live microphone session (`tinyasr_session_*`). Audio
 * is posted here by structured clone — the bytes never touch the network.
 */

import type {
  TinyAsrEvent,
  WorkerInitMessage,
  WorkerRequest,
  WorkerResponse,
} from "./protocol";
import { MAX_MEDIA_SECONDS } from "./media";
import { instantiateGlue, type TinyAsrGlue } from "./glue";

const ERR_BUFFER = 512;
const BEAM = 4;

interface FileJob {
  id: string;
  key: string;
  handle: number;
  events: TinyAsrEvent[];
  done: number;
  lang: string | null;
}

interface SessionJob {
  samples: number;
  id: string;
  key: string;
  handle: number;
  events: TinyAsrEvent[];
  lang: string | null;
}

let glue: TinyAsrGlue | null = null;
let version = 0;
let threads = 1;
let modelHandle = 0;
let modelKey: string | null = null;
let modelLangs: string[] = [];
let errPtr = 0;
let fileJob: FileJob | null = null;
let sessionJob: SessionJob | null = null;
let seq = 0;

function nextId(prefix: string): string {
  seq += 1;
  return `${prefix}-${seq}`;
}

function post(message: WorkerResponse): void {
  self.postMessage(message);
}

function upload(bytes: ArrayBuffer | Uint8Array | Float32Array): { ptr: number; size: number } {
  const data =
    bytes instanceof Uint8Array
      ? bytes
      : bytes instanceof Float32Array
        ? new Uint8Array(bytes.buffer, bytes.byteOffset, bytes.byteLength)
        : new Uint8Array(bytes);
  const ptr = glue!.alloc(data.byteLength);
  if (!ptr && data.byteLength) throw new Error("حافظهٔ موتور برای این ورودی کافی نیست.");
  glue!.heapU8().set(data, ptr);
  return { ptr, size: data.byteLength };
}

function writeString(text: string): { ptr: number; bytes: number } {
  const bytes = glue!.lengthBytesUtf8(text) + 1;
  const ptr = glue!.alloc(bytes);
  glue!.stringToUtf8(text, ptr);
  return { ptr, bytes };
}

function readError(): string {
  if (!glue || !errPtr) return "";
  return glue.utf8ToString(errPtr);
}

function parseJsonArray(raw: string): unknown[] {
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function extractWords(value: unknown): { text: string; start: number; end: number; join?: boolean }[] {
  if (!Array.isArray(value)) return [];
  const words: { text: string; start: number; end: number; join?: boolean }[] = [];
  for (const item of value) {
    if (!item || typeof item !== "object") continue;
    const record = item as Record<string, unknown>;
    const text = typeof record.text === "string" ? record.text : "";
    if (!text) continue;
    words.push({
      text,
      start: typeof record.start === "number" ? record.start : 0,
      end: typeof record.end === "number" ? record.end : 0,
      join: record.join === true,
    });
  }
  return words;
}

function parseEvents(value: unknown): TinyAsrEvent[] {
  const events: TinyAsrEvent[] = [];
  if (!Array.isArray(value)) return events;
  for (const item of value) {
    if (!item || typeof item !== "object") continue;
    const record = item as Record<string, unknown>;
    switch (record.type) {
      case "commit":
      case "replace": {
        const words = extractWords(record.words);
        if (words.length) events.push({ type: record.type, words });
        break;
      }
      case "partial":
        events.push({
          type: "partial",
          open: extractWords(record.open),
          tail: extractWords(record.tail),
        });
        break;
      case "language":
        if (typeof record.lang === "string") events.push({ type: "language", lang: record.lang });
        break;
      case "eou":
        events.push({
          type: "eou",
          at: typeof record.at === "number" ? record.at : 0,
          p: typeof record.p === "number" ? record.p : 0,
        });
        break;
    }
  }
  return events;
}

function freeModel(): void {
  if (!glue) return;
  if (modelHandle) {
    glue.exports.tinyasr_free(modelHandle);
    modelHandle = 0;
  }
  modelKey = null;
  modelLangs = [];
  if (errPtr) {
    glue.dealloc(errPtr, ERR_BUFFER);
    errPtr = 0;
  }
}

async function handleInit(message: WorkerInitMessage): Promise<void> {
  threads = message.threads;
  if (glue) {
    glue.dispose();
    glue = null;
  }
  glue = await instantiateGlue(message.wasm, {
    shared: message.shared ?? false,
    helperCount: message.threads,
  });
  version = glue.exports.tinyasr_version();
  errPtr = glue.alloc(ERR_BUFFER);
  post({ type: "ready", threads, version });
}

async function loadModel(
  key: string,
  bytes: ArrayBuffer,
  langs: string[],
  vad?: ArrayBuffer,
  para?: ArrayBuffer,
): Promise<void> {
  if (!glue) throw new Error("worker is not initialized");
  freeModel();
  errPtr = glue.alloc(ERR_BUFFER);
  if (!errPtr) throw new Error("حافظهٔ موتور برای بارگذاری مدل کافی نیست.");
  let data: { ptr: number; size: number } | null = null;
  let vadData: { ptr: number; size: number } | null = null;
  let paraData: { ptr: number; size: number } | null = null;
  try {
    data = upload(bytes);
    vadData = vad?.byteLength ? upload(vad) : null;
    paraData = para?.byteLength ? upload(para) : null;
    const handle = glue.exports.tinyasr_load(
      data.ptr,
      data.size,
      vadData?.ptr ?? 0,
      vadData?.size ?? 0,
      errPtr,
      ERR_BUFFER,
    );
    if (!handle) throw new Error(readError() || "مدل قابل بارگذاری نیست");
    modelHandle = handle;
    modelKey = key;
    modelLangs = langs;
    if (paraData) {
      const ok = glue.exports.tinyasr_set_para(
        handle,
        paraData.ptr,
        paraData.size,
        errPtr,
        ERR_BUFFER,
      );
      if (!ok) throw new Error(readError() || "مدل پاراگراف‌بندی بارگذاری نشد");
    }
    if (threads > 1 && glue.exports.tinyasr_set_threads) {
      glue.exports.tinyasr_set_threads(handle, threads);
    }
  } catch (error) {
    freeModel();
    throw error;
  } finally {
    if (data) glue.dealloc(data.ptr, data.size);
    if (vadData) glue.dealloc(vadData.ptr, vadData.size);
    if (paraData) glue.dealloc(paraData.ptr, paraData.size);
  }
}

function drainFile(job: FileJob): void {
  if (!glue) return;
  for (;;) {
    const ptr = glue.exports.tinyasr_file_next(job.handle);
    if (!ptr) break;
    // The returned string is owned by the file object and valid until its next
    // call; the library's own demo never frees it.
    const raw = glue.utf8ToString(ptr);
    const words = extractWords(parseJsonArray(raw));
    job.done = glue.exports.tinyasr_file_progress(job.handle);
    const langPtr = glue.exports.tinyasr_file_lang(job.handle);
    job.lang = langPtr ? glue.utf8ToString(langPtr) : job.lang;
    if (words.length) job.events.push({ type: "commit", words });
    if (words.length) post({ type: "events", id: job.id, ev: [{ type: "commit", words }] });
    post({ type: "progress", id: job.id, done: job.done, lang: job.lang });
    if (job.done >= 1) {
      post({ type: "filedone", id: job.id, rtf: 0, lang: job.lang });
      return;
    }
  }
  // `file_next` returned NULL: the file is done even if the last progress read
  // was fractional (the library reports 1.0 only after the final piece).
  job.done = 1;
  post({ type: "filedone", id: job.id, rtf: 0, lang: job.lang });
}

function finishJobs(): void {
  if (!glue) return;
  if (sessionJob && sessionJob.handle) {
    const ptr = glue.exports.tinyasr_session_finish(sessionJob.handle);
    if (ptr) {
      const raw = glue.utf8ToString(ptr);
      const events = parseEvents(parseJsonArray(raw));
      sessionJob.events.push(...events);
      if (events.length) post({ type: "events", id: sessionJob.id, ev: events });
    }
    glue.exports.tinyasr_session_free(sessionJob.handle);
    sessionJob.handle = 0;
  }
  sessionJob = null;
  if (fileJob && fileJob.handle) {
    glue.exports.tinyasr_file_free(fileJob.handle);
    fileJob.handle = 0;
  }
  fileJob = null;
}

async function handleMessage(message: WorkerRequest): Promise<void> {
  if (!glue && message.type !== "init") {
    post({ type: "error", text: "worker هنوز آماده نیست" });
    return;
  }
  switch (message.type) {
    case "init":
      await handleInit(message);
      return;
    case "model":
      await loadModel(message.key, message.bytes, message.langs, message.vad, message.para);
      post({ type: "loaded", id: message.id, key: message.key, ms: 0 });
      return;
    case "file": {
      if (!modelHandle || message.key !== modelKey) throw new Error("مدل آماده نیست.");
      if (!message.pcm.length || message.pcm.length > MAX_MEDIA_SECONDS * 16000) throw new Error("صدای خالی یا طولانی‌تر از یک ساعت پذیرفته نمی‌شود.");
      finishJobs();
      const pcm = upload(message.pcm);
      const langs = writeString(message.langs);
      try {
        const handle = glue!.exports.tinyasr_file_new(
          modelHandle,
          pcm.ptr,
          message.pcm.length,
          langs.ptr,
          BEAM,
        );
        if (!handle) throw new Error("tinyasr_file_new ناموفق بود");
        fileJob = {
          id: message.id,
          key: message.key,
          handle,
          events: [],
          done: 0,
          lang: null,
        };
        drainFile(fileJob);
      } finally {
        glue!.dealloc(langs.ptr, langs.bytes);
        glue!.dealloc(pcm.ptr, pcm.size);
        if (fileJob?.handle) {
          glue!.exports.tinyasr_file_free(fileJob.handle);
          fileJob.handle = 0;
        }
        post({ type: "stopped" });
      }
      return;
    }
    case "start": {
      if (!modelHandle || message.key !== modelKey) throw new Error("مدل آماده نیست.");
      finishJobs();
      const langs = writeString(message.langs);
      const start = message.startLang ? writeString(message.startLang) : null;
      try {
        const clockFn = glue!.exports.tinyasr_clock;
        const clock = clockFn ? clockFn() : 0;
        const handle = glue!.exports.tinyasr_session_new(
          modelHandle,
          langs.ptr,
          start?.ptr ?? 0,
          clock,
          BEAM,
          0,
        );
        if (!handle) throw new Error("tinyasr_session_new ناموفق بود");
        sessionJob = {
          samples: 0,
          id: message.id,
          key: message.key,
          handle,
          events: [],
          lang: null,
        };
      } finally {
        glue!.dealloc(langs.ptr, langs.bytes);
        if (start) glue!.dealloc(start.ptr, start.bytes);
      }
      return;
    }
    case "audio": {
      if (!sessionJob || sessionJob.id !== message.id) return;
      sessionJob.samples += message.pcm.length;
      if (sessionJob.samples > MAX_MEDIA_SECONDS * 16000) throw new Error("ضبط به محدودیت یک ساعت رسید.");
      const pcm = upload(message.pcm);
      try {
        // session_push returns this chunk's JSON events; finish() would end the
        // session and is only for stop/cancel.
        const ptr = glue!.exports.tinyasr_session_push(
          sessionJob.handle,
          pcm.ptr,
          message.pcm.length,
        );
        if (ptr) {
          const raw = glue!.utf8ToString(ptr);
          const events = parseEvents(parseJsonArray(raw));
          sessionJob.events.push(...events);
          if (events.length) post({ type: "events", id: sessionJob.id, ev: events });
        }
        const langPtr = glue!.exports.tinyasr_session_lang(sessionJob.handle);
        if (langPtr) sessionJob.lang = glue!.utf8ToString(langPtr);
      } finally {
        glue!.dealloc(pcm.ptr, pcm.size);
      }
      return;
    }
    case "stop":
      finishJobs();
      post({ type: "stopped" });
      return;
    case "cancel":
      finishJobs();
      post({ type: "stopped" });
      return;
    case "dispose":
      finishJobs();
      freeModel();
      if (glue) glue.dispose();
      glue = null;
      return;
  }
}

let messages = Promise.resolve();
self.onmessage = (event: MessageEvent<WorkerRequest>) => {
  messages = messages.then(async () => {
    try { await handleMessage(event.data); }
    catch (error) {
      finishJobs();
      post({ type: "error", text: error instanceof Error ? error.message : String(error) });
    }
  });
};

export { nextId, nextId as makeRequestId };
