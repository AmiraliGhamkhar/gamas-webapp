/**
 * Local TinyASR integration tests.
 *
 * These cover the parts that must hold without a real browser: SHA-256
 * integrity, the pinned manifest, transcript assembly from the library's real
 * event shapes, resumable/cancellable downloads, the storage fallback when the
 * browser offers no OPFS/IndexedDB, unsupported media, the single-thread
 * fallback, and worker failure propagation.
 *
 * They do **not** prove real browser behaviour: OPFS, AudioWorklet resampling,
 * WASM decoding and microphone capture need a real browser and are called out
 * as unverified in `docs/WEB_INTEGRATION_STATUS.md`.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { sha256Sync, sha256Hex } from "../tinyasr/integrity";
import { builtinManifest, TINYASR_COMMIT, type TinyAsrManifest } from "../tinyasr/manifest";
import { eventsToTranscript, partialWords, type TinyAsrEvent } from "../tinyasr/protocol";
import { TinyAsrRepository } from "../tinyasr/storage";
import { ModelDownloader } from "../tinyasr/download";
import { inspectMedia, UnsupportedMediaError } from "../tinyasr/media";
import { AsrSession, type WorkerLike } from "../tinyasr/session";
import { STORAGE_KEYS } from "../tinyasr/manifest";

// --------------------------------------------------------------------- digest
describe("SHA-256 integrity", () => {
  it("matches the published vectors", () => {
    expect(toHex(sha256Sync(new TextEncoder().encode("")))).toBe(
      "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    );
    expect(toHex(sha256Sync(new TextEncoder().encode("abc")))).toBe(
      "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    );
  });

  it("agrees with WebCrypto when available", async () => {
    if (!globalThis.crypto?.subtle) return;
    const data = new TextEncoder().encode("tinyasr");
    expect(await sha256Hex(data)).toBe(toHex(sha256Sync(data)));
  });
});

function toHex(bytes: Uint8Array): string {
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// -------------------------------------------------------------------- manifest
describe("pinned TinyASR manifest", () => {
  it("pins the inspected upstream commit and the Persian model files", () => {
    const manifest = builtinManifest("https://cdn.example/models/", "https://cdn.example/wasm/");
    expect(manifest.upstreamCommit).toBe(TINYASR_COMMIT);
    expect(manifest.license).toBe("GPL-3.0-or-later");
    const model = manifest.models.find((entry) => entry.id === "en-fa");
    expect(model?.langs).toEqual(["en", "fa"]);
    expect(model?.asr.file).toBe("en-fa.tzf.gz");
    expect(model?.asr.sha256).toBe(
      "026ec5da9f9eede7619f2c18e1fe2766a389dd6368f998572d2edc7cb9e36411",
    );
    expect(model?.asr.url).toBe("https://cdn.example/models/en-fa.tzf.gz");
    expect(manifest.runtime.wasmMt.url).toBe("https://cdn.example/wasm/tinyasr-mt.wasm");
  });
});

// ------------------------------------------------------------------ transcript
describe("transcript assembly", () => {
  it("appends commits and folds the paragraph rewrite", () => {
    const events: TinyAsrEvent[] = [
      { type: "commit", words: [{ text: "سلام", start: 0, end: 0.4 }] },
      { type: "commit", words: [{ text: "دنیا", start: 0.5, end: 0.9 }] },
      { type: "replace", words: [{ text: "سلام دنیا", start: 0, end: 0.9 }] },
      { type: "language", lang: "fa" },
    ];
    const transcript = eventsToTranscript(events);
    expect(transcript.text).toBe("سلام دنیا");
    expect(transcript.lang).toBe("fa");
    // tinypar's rewrite replaces every committed word of the session.
    expect(transcript.segments).toHaveLength(1);
  });

  it("keeps the live partial out of the saved text", () => {
    const events: TinyAsrEvent[] = [
      { type: "commit", words: [{ text: "ثبت‌شده", start: 0, end: 1 }] },
      { type: "partial", open: [{ text: "موقت", start: 1, end: 2 }], tail: [] },
    ];
    expect(eventsToTranscript(events).text).toBe("ثبت‌شده");
    expect(partialWords(events).map((word) => word.text)).toEqual(["موقت"]);
  });
});

// --------------------------------------------------------------------- storage
describe("repository fallback", () => {
  it("falls back to memory when OPFS and IndexedDB are absent", async () => {
    const repo = await TinyAsrRepository.create();
    expect(repo.backend).toBe("memory");
    await repo.putBytes("k", new Uint8Array([1, 2, 3]));
    expect((await repo.getBytes("k"))?.byteLength).toBe(3);
    await repo.setMetadata({
      key: "k",
      version: 8,
      sha256: "abc",
      size: 3,
      downloadedAt: 1,
      storage: "memory",
    });
    expect((await repo.getMetadata("k"))?.sha256).toBe("abc");
    await repo.deleteBytes("k");
    expect(await repo.getBytes("k")).toBeNull();
  });

  it("keeps an interrupted part separate from a completed file", async () => {
    const repo = await TinyAsrRepository.create();
    await repo.putPart("m", new Uint8Array([9, 9]));
    await repo.setMetadata({
      key: "m",
      version: 8,
      sha256: "x",
      size: 20,
      downloadedAt: 1,
      storage: "memory",
      partSize: 2,
    });
    expect(await repo.getBytes("m")).toBeNull();
    expect((await repo.getPart("m"))?.byteLength).toBe(2);
    expect((await repo.getMetadata("m"))?.partSize).toBe(2);
  });
});

// -------------------------------------------------------------------- download
function bytesResponse(bytes: Uint8Array, init?: ResponseInit): Response {
  return new Response(bytes as unknown as BodyInit, init);
}

describe("resumable model download", () => {
  const target = {
    key: "asr:test",
    version: 8,
    url: "https://cdn.example/models/test.tzf.gz",
    sha256: "",
    size: 0,
  };

  function makeTarget(bytes: Uint8Array) {
    return { ...target, size: bytes.byteLength, sha256: toHex(sha256Sync(bytes)) };
  }

  it("stores a completed file and reuses it without refetching", async () => {
    const bytes = new Uint8Array([1, 2, 3, 4, 5]);
    const t = makeTarget(bytes);
    const repo = await TinyAsrRepository.create();
    const downloader = new ModelDownloader(repo, vi.fn(async () => bytesResponse(bytes)));
    const first = await downloader.download(t);
    expect(first.status).toBe("completed");
    const meta = await repo.getMetadata(t.key);
    expect(meta?.size).toBe(5);

    const secondFetch = vi.fn(async () => bytesResponse(bytes));
    const downloader2 = new ModelDownloader(repo, secondFetch);
    const second = await downloader2.download(t);
    expect(second.status).toBe("present");
    expect(secondFetch).not.toHaveBeenCalled();
  });

  it("reports a corrupt file and clears it", async () => {
    const bytes = new Uint8Array([1, 2, 3]);
    const t = makeTarget(bytes);
    t.sha256 = "0".repeat(64);
    const repo = await TinyAsrRepository.create();
    const downloader = new ModelDownloader(repo, vi.fn(async () => bytesResponse(bytes)));
    const outcome = await downloader.download(t);
    expect(outcome.status).toBe("corrupt");
    expect(await repo.getBytes(t.key)).toBeNull();
    expect(await repo.getMetadata(t.key)).toBeNull();
  });

  it("resumes from the stored part with a Range request", async () => {
    const full = new Uint8Array(1000).map((_, i) => i % 251);
    const t = makeTarget(full);
    const repo = await TinyAsrRepository.create();
    // Simulate an interrupted first attempt: 400 bytes were persisted.
    await repo.putPart(t.key, full.slice(0, 400));
    await repo.setMetadata({
      key: t.key,
      version: t.version,
      sha256: t.sha256,
      size: t.size,
      downloadedAt: 1,
      storage: "memory",
      partSize: 400,
    });
    const fetchImpl = vi.fn(async (_url: string, init?: RequestInit) => {
      expect(init?.headers).toEqual({ Range: "bytes=400-" });
      return new Response(full.slice(400) as unknown as BodyInit, {
        status: 206,
        headers: { "content-length": String(full.byteLength - 400), "content-range": `bytes 400-${full.byteLength - 1}/${full.byteLength}` },
      });
    });
    const downloader = new ModelDownloader(repo, fetchImpl as unknown as typeof fetch);
    const outcome = await downloader.download(t);
    expect(outcome.status).toBe("completed");
    expect((await repo.getBytes(t.key))?.byteLength).toBe(full.byteLength);
    expect(await repo.getPart(t.key)).toBeNull();
  });

  it("cancels on abort and keeps the stored part", async () => {
    const bytes = new Uint8Array(500).map((_, i) => i % 251);
    const t = makeTarget(bytes);
    const repo = await TinyAsrRepository.create();
    await repo.putPart(t.key, bytes.slice(0, 250));
    await repo.setMetadata({
      key: t.key,
      version: t.version,
      sha256: t.sha256,
      size: t.size,
      downloadedAt: 1,
      storage: "memory",
      partSize: 250,
    });
    const controller = new AbortController();
    controller.abort();
    const downloader = new ModelDownloader(
      repo,
      vi.fn(async () => {
        throw new Error("aborted");
      }),
    );
    const outcome = await downloader.download(t, { signal: controller.signal });
    expect(outcome.status).toBe("cancelled");
    expect((await repo.getPart(t.key))?.byteLength).toBe(250);
    expect(await repo.getBytes(t.key)).toBeNull();
  });
});

// ---------------------------------------------------------------------- media
describe("media inspection", () => {
  it("accepts audio and video by type or extension", () => {
    expect(inspectMedia(new Blob(["x"], { type: "audio/mpeg" }), "a.bin").kind).toBe("audio");
    expect(inspectMedia(new Blob(["x"], { type: "video/mp4" }), "a.bin").kind).toBe("video");
    expect(inspectMedia(new Blob(["x"]), "lecture.mp4").kind).toBe("video");
  });

  it("rejects an unsupported file with a Persian message", () => {
    expect(() => inspectMedia(new Blob(["x"]), "notes.txt")).toThrow(UnsupportedMediaError);
  });
});

// --------------------------------------------------------------- worker/session
class FakeWorker implements WorkerLike {
  messages: { message: unknown; transfer?: Transferable[] }[] = [];
  private handler: ((event: MessageEvent) => void) | null = null;
  terminated = false;
  failOnInit = false;
  failOnModel = false;
  failOnFile = false;

  set onmessage(handler: ((event: MessageEvent) => void) | null) {
    this.handler = handler;
  }

  postMessage(message: unknown, transfer?: Transferable[]): void {
    this.messages.push({ message, transfer });
    const msg = message as { type: string };
    queueMicrotask(() => {
      if (msg.type === "init") {
        if (this.failOnInit) this.emit({ type: "error", text: "wasm failed" });
        else this.emit({ type: "ready", threads: 1, version: 8 });
      } else if (msg.type === "model") {
        const model = message as { id: string; key: string };
        if (this.failOnModel) this.emit({ type: "error", text: "model load failed" });
        else this.emit({ type: "loaded", id: model.id, key: model.key, ms: 1 });
      } else if (msg.type === "file") {
        const file = message as { id: string };
        if (this.failOnFile) this.emit({ type: "error", text: "recognize failed" });
        else {
          this.emit({
            type: "events",
            id: file.id,
            ev: [{ type: "commit", words: [{ text: "سلام", start: 0, end: 0.5 }] }],
          });
          this.emit({ type: "progress", id: file.id, done: 1, lang: "fa" });
          this.emit({ type: "filedone", id: file.id, rtf: 0.2, lang: "fa" });
          this.emit({ type: "stopped" });
        }
      }
    });
  }

  terminate(): void {
    this.terminated = true;
  }

  private emit(message: unknown): void {
    this.handler?.({ data: message } as MessageEvent);
  }
}

function manifestBytes(): { wasm: Uint8Array; asr: Uint8Array; vad: Uint8Array; para: Uint8Array } {
  return {
    wasm: new Uint8Array([1, 2, 3]),
    asr: new Uint8Array(2000).map((_, i) => i % 13),
    vad: new Uint8Array([4, 5]),
    para: new Uint8Array([6, 7]),
  };
}

type Files = ReturnType<typeof manifestBytes>;

function asset(file: string, bytes: Uint8Array) {
  return {
    file,
    sha256: toHex(sha256Sync(bytes)),
    size: bytes.byteLength,
    url: `https://cdn.test/${file}`,
  };
}

/** A manifest whose sizes/hashes match the fake bytes, so the downloader accepts them. */
function testManifest(files: Files): TinyAsrManifest {
  return {
    apiVersion: 8,
    upstreamCommit: "test",
    license: "GPL-3.0-or-later",
    models: [
      {
        id: "en-fa",
        name: "test",
        langs: ["en", "fa"],
        defaultLang: "fa",
        asr: asset("asr", files.asr),
        vad: asset("vad", files.vad),
        para: asset("para", files.para),
      },
    ],
    runtime: {
      wasm: asset("wasm", files.wasm),
      wasmRelaxed: asset("wasm", files.wasm),
      wasmMt: asset("wasm", files.wasm),
      wasmMtRelaxed: asset("wasm", files.wasm),
    },
  };
}

function fakeFetchFor(files: Files): typeof fetch {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.signal?.aborted) throw new Error("aborted");
    const url = String(input);
    const bytes = url.endsWith("/asr")
      ? files.asr
      : url.endsWith("/vad")
      ? files.vad
      : url.endsWith("/para")
      ? files.para
      : files.wasm;
    return bytesResponse(bytes);
  }) as unknown as typeof fetch;
}

async function installBytes(
  files: Files,
  fetchImpl: typeof fetch,
): Promise<{ repo: TinyAsrRepository; session: AsrSession; worker: FakeWorker }> {
  const repo = await TinyAsrRepository.create();
  const worker = new FakeWorker();
  const session = new AsrSession(repo, testManifest(files), () => worker, fetchImpl);
  return { repo, session, worker };
}

describe("AsrSession without a browser", () => {
  // jsdom has no Worker constructor; the session only probes `typeof Worker`
  // and the factory is injected, so a bare class is enough.
  beforeEach(() => {
    vi.stubGlobal("Worker", class {});
  });

  it("falls back to a single thread when the page is not cross-origin isolated", async () => {
    const files = manifestBytes();
    const { session } = await installBytes(files, fakeFetchFor(files));
    const caps = session.capabilities();
    expect(caps.crossOriginIsolated).toBe(false);
    expect(caps.multithread).toBe(false);
    expect(caps.threads).toBe(1);
    expect(session.variantOrder()).toEqual(["relaxed", "single"]);
  });

  it("downloads, stores and loads a model, then transcribes PCM", async () => {
    const files = manifestBytes();
    const { repo, session, worker } = await installBytes(files, fakeFetchFor(files));
    await session.installModel("en-fa");
    expect(worker.messages[0].message).toMatchObject({ type: "init", threads: 1 });
    expect(worker.messages.some((m) => (m.message as { type: string }).type === "model")).toBe(true);
    expect(session.loadedModelKey).toContain("asr:en-fa:v");
    expect(await repo.getMetadata(session.loadedModelKey!)).not.toBeNull();
    expect(await repo.getBytes(session.loadedModelKey!)).not.toBeNull();

    const result = await session.transcribePcm(
      { pcm: new Float32Array(16000), durationSec: 1, sampleRate: 16000 },
      ["fa"],
    );
    expect(result.transcript.text).toBe("سلام");
    expect(result.lang).toBe("fa");
  });

  it("keeps a verified prior model intact while a replacement is downloaded", async () => {
    const previous = manifestBytes();
    const replacement = { ...previous, asr: new Uint8Array([8, 7, 6, 5, 4]) };
    const repo = await TinyAsrRepository.create();
    const priorSession = new AsrSession(repo, testManifest(previous), () => new FakeWorker(), fakeFetchFor(previous));
    await priorSession.installModel("en-fa");
    const priorKey = priorSession.loadedModelKey!;
    const priorBytes = await repo.getBytes(priorKey);
    const replacementSession = new AsrSession(repo, testManifest(replacement), () => new FakeWorker(), fakeFetchFor(replacement));
    await replacementSession.installModel("en-fa");
    expect(replacementSession.loadedModelKey).not.toBe(priorKey);
    expect(await repo.getBytes(priorKey)).toEqual(priorBytes);
    expect(await repo.getBytes(replacementSession.loadedModelKey!)).toEqual(replacement.asr);
  });

  it("propagates a worker failure as a retryable error", async () => {
    const files = manifestBytes();
    const worker = new FakeWorker();
    worker.failOnFile = true;
    const failing = new AsrSession(
      await TinyAsrRepository.create(),
      testManifest(files),
      () => worker,
      fakeFetchFor(files),
    );
    await failing.installModel("en-fa");
    // The model load itself succeeds; only the file job fails.
    await expect(
      failing.transcribePcm(
        { pcm: new Float32Array(16000), durationSec: 1, sampleRate: 16000 },
        ["fa"],
      ),
    ).rejects.toThrow("recognize failed");
  });

  it("cancels an install and keeps the partial bytes for a retry", async () => {
    const files = manifestBytes();
    const { repo, session } = await installBytes(files, fakeFetchFor(files));
    const key = STORAGE_KEYS.wasm("wasm");
    await repo.putPart(key, files.wasm.slice(0, 1));
    await repo.setMetadata({
      key,
      version: 8,
      sha256: "x",
      size: files.wasm.byteLength,
      downloadedAt: 1,
      storage: "memory",
      partSize: 1,
    });
    const controller = new AbortController();
    controller.abort();
    await expect(session.installModel("en-fa", undefined, controller.signal)).rejects.toThrow(
      "دانلود لغو شد",
    );
    const part = await repo.getMetadata(key);
    expect(part?.partSize).toBe(1);
    expect(await repo.getBytes(key)).toBeNull();
  });

  it("fails clearly when the wasm module cannot be instantiated", async () => {
    const files = manifestBytes();
    const worker = new FakeWorker();
    worker.failOnInit = true;
    const failing = new AsrSession(
      await TinyAsrRepository.create(),
      testManifest(files),
      () => worker,
      fakeFetchFor(files),
    );
    await expect(failing.installModel("en-fa")).rejects.toThrow("wasm failed");
  });
});

// Regression coverage for lifecycle defects; no WASM/device benchmark implied.
describe("runtime recovery and single-flight", () => {
  beforeEach(() => vi.stubGlobal("Worker", class {}));

  it("reuses the loaded worker and model without reinitializing or downloading", async () => {
    const files = manifestBytes();
    const fetcher = vi.fn(fakeFetchFor(files));
    const { session, worker } = await installBytes(files, fetcher);
    const a = session.installModel("en-fa"), b = session.installModel("en-fa");
    expect(a).toBe(b);
    await a;
    const requests = fetcher.mock.calls.length;
    await session.installModel("en-fa");
    expect(fetcher.mock.calls.length).toBe(requests);
    expect(worker.messages.filter(m => (m.message as { type: string }).type === "init")).toHaveLength(1);
    session.dispose();
  });

  it("rejects pending inference on crash and reloads verified disk bytes", async () => {
    const files = manifestBytes();
    const workers: FakeWorker[] = [];
    const repo = await TinyAsrRepository.create();
    const fetcher = vi.fn(fakeFetchFor(files));
    const session = new AsrSession(repo, testManifest(files), () => {
      const worker = new FakeWorker(); workers.push(worker); return worker;
    }, fetcher);
    await session.installModel("en-fa");
    const count = fetcher.mock.calls.length;
    // Keep this file pending rather than letting the fake infer it.
    const active = workers[0] as FakeWorker & { onerror?: () => void };
    const original = active.postMessage.bind(active);
    active.postMessage = message => { if ((message as { type: string }).type !== "file") original(message); };
    const pending = session.transcribePcm({ pcm: new Float32Array(16000), sampleRate: 16000, durationSec: 1 }, ["fa"]);
    const rejected = expect(pending).rejects.toThrow("متوقف");
    active.onerror?.();
    await rejected;
    expect(session.loadedModelKey).toBeNull();
    await session.installModel("en-fa");
    expect(workers).toHaveLength(2);
    expect(fetcher.mock.calls.length).toBe(count);
    session.dispose();
  });

  it("cancels synchronous inference without returning partial success and refuses concurrency", async () => {
    const files = manifestBytes();
    const { session, worker } = await installBytes(files, fakeFetchFor(files));
    await session.installModel("en-fa");
    worker.postMessage = () => {};
    const pcm = () => ({ pcm: new Float32Array(16000), sampleRate: 16000 as const, durationSec: 1 });
    const pending = session.transcribePcm(pcm(), ["fa"]);
    const rejected = expect(pending).rejects.toThrow("لغو");
    await expect(session.transcribePcm(pcm(), ["fa"])).rejects.toThrow("مشغول");
    expect(() => session.startLiveSession(["fa"])).toThrow("مشغول");
    session.cancel();
    await rejected;
    expect(session.isBusy()).toBe(false);
  });

  it("times out a silent worker initialization instead of waiting forever", async () => {
    vi.useFakeTimers();
    try {
      const files = manifestBytes();
      const worker = new FakeWorker(); worker.postMessage = vi.fn();
      const session = new AsrSession(await TinyAsrRepository.create(), testManifest(files), () => worker, fakeFetchFor(files));
      vi.spyOn(session, "variantOrder").mockReturnValue(["single"]);
      const pending = session.installModel("en-fa");
      const rejected = expect(pending).rejects.toThrow("زمان پاسخ");
      await vi.waitFor(() => expect(worker.postMessage).toHaveBeenCalled());
      await vi.advanceTimersByTimeAsync(120001);
      await rejected;
      session.dispose();
    } finally { vi.useRealTimers(); }
  });
});
