/** Simulated browser API profiles; these are NOT real-engine/browser results. */
import { IDBFactory } from "fake-indexeddb";
import { afterEach, expect, it, vi } from "vitest";
import { TinyAsrRepository } from "../tinyasr/storage";
import { ModelDownloader } from "../tinyasr/download";
import { sha256Hex } from "../tinyasr/integrity";
import { openMicrophone, decodeToMono16k, inspectMedia, MAX_MEDIA_BYTES, MAX_MEDIA_SECONDS, validatePcm } from "../tinyasr/media";
import { AsrSession } from "../tinyasr/session";
import { TinyAsrRuntimeManager } from "../tinyasr/runtimeManager";
import { draftStoragePersistent, listDrafts, saveDraft } from "../tinyasr/drafts";

afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });
const bytes = new Uint8Array([1, 2, 3, 4]);
async function target() { return { key: "test", version: 9, url: "/local-model", size: bytes.length, sha256: await sha256Hex(bytes) }; }

it("persists verified IDB metadata and bytes across repository recreation without refetch", async () => {
  vi.stubGlobal("indexedDB", new IDBFactory());
  const repo = await TinyAsrRepository.create();
  expect(repo.backend).toBe("indexeddb");
  const fetcher = vi.fn().mockResolvedValue(new Response(bytes));
  const t = await target();
  expect((await new ModelDownloader(repo, fetcher).download(t)).status).toBe("completed");
  const refreshed = await TinyAsrRepository.create();
  expect((await new ModelDownloader(refreshed, fetcher).download(t)).status).toBe("present");
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it("recovers same-size corrupt bytes instead of trusting their metadata", async () => {
  const repo = await TinyAsrRepository.create(), t = await target();
  const fetcher = vi.fn().mockImplementation(() => Promise.resolve(new Response(bytes)));
  const downloader = new ModelDownloader(repo, fetcher);
  await downloader.download(t);
  await repo.putBytes(t.key, new Uint8Array([9, 9, 9, 9]));
  expect((await downloader.download(t)).status).toBe("completed");
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it("drops stale-version partials and rejects invalid range responses", async () => {
  const repo = await TinyAsrRepository.create(), t = await target();
  await repo.putPart(t.key, bytes.slice(0, 2));
  await repo.setMetadata({ ...t, version: 8, downloadedAt: 1, storage: repo.backend, partSize: 2 });
  const fetcher = vi.fn().mockImplementation((_url, init) => {
    expect(init.headers).toEqual({}); return Promise.resolve(new Response(bytes));
  });
  await new ModelDownloader(repo, fetcher).download(t);
  await repo.deleteBytes(t.key);
  await repo.putPart(t.key, bytes.slice(0, 2));
  await repo.setMetadata({ ...t, downloadedAt: 1, storage: repo.backend, partSize: 2 });
  const invalid = vi.fn().mockResolvedValue(new Response(bytes.slice(2), { status: 206, headers: { "Content-Range": "bytes 1-2/4" } }));
  expect((await new ModelDownloader(repo, invalid).download(t)).status).toBe("error");
  expect(await repo.getPart(t.key)).toBeNull();
});

it("refuses insufficient quota and oversized downloads before publishing metadata", async () => {
  vi.stubGlobal("navigator", { storage: { estimate: async () => ({ usage: 1, quota: 2 }) } });
  const repo = await TinyAsrRepository.create(), t = await target();
  const fetcher = vi.fn().mockResolvedValue(new Response(new Uint8Array(20)));
  expect((await new ModelDownloader(repo, fetcher).download(t)).status).toBe("error");
  expect(fetcher).not.toHaveBeenCalled();
  vi.stubGlobal("navigator", {});
  expect((await new ModelDownloader(repo, fetcher).download(t)).status).toBe("error");
  expect(await repo.getMetadata(t.key)).toBeNull();
});

function fakeMedia(duration = 1, channels = 1, reject = false) {
  const close = vi.fn().mockResolvedValue(undefined), decode = vi.fn();
  decode.mockImplementation(async () => {
    if (reject) throw new DOMException("unsupported codec", "EncodingError");
    return { duration, numberOfChannels: channels, length: duration * 16000 };
  });
  vi.stubGlobal("AudioContext", class { close = close; decodeAudioData = decode; });
  vi.stubGlobal("OfflineAudioContext", class {
    destination = {}; createBufferSource() { return { buffer: null, connect() {}, disconnect() {}, start() {} }; }
    async startRendering() { return { getChannelData: () => new Float32Array(duration * 16000) }; }
  });
  const blob = new Blob(["audio"], { type: "audio/mpeg" });
  const read = vi.fn().mockResolvedValue(new ArrayBuffer(8));
  Object.defineProperty(blob, "arrayBuffer", { value: read });
  return { blob, close, decode, read };
}
it("rejects empty and oversized media before allocating or decoding", () => {
  expect(() => inspectMedia(new Blob())).toThrow("خالی");
  const blob = new Blob(["x"], { type: "audio/wav" });
  Object.defineProperty(blob, "size", { value: MAX_MEDIA_BYTES + 1 });
  expect(() => inspectMedia(blob)).toThrow("۶۴");
});
it.each(["audio/mpeg", "audio/wav", "audio/mp4", "audio/aac", "audio/ogg", "video/mp4", "video/webm", "video/quicktime"])("treats %s as a candidate, never a codec guarantee", async mime => {
  const { blob, close } = fakeMedia(1, 1, true);
  Object.defineProperty(blob, "type", { value: mime });
  await expect(decodeToMono16k(blob)).rejects.toThrow("رمزگشایی");
  expect(close).toHaveBeenCalledTimes(1);
});
it.each([[0, 1], [1, 0], [MAX_MEDIA_SECONDS + 1, 1]])("rejects invalid/no-track/over-hour decoded audio (%s, %s)", async (duration, channels) => {
  const { blob, close } = fakeMedia(duration, channels);
  await expect(decodeToMono16k(blob)).rejects.toThrow();
  expect(close).toHaveBeenCalledTimes(1);
});
it("decodes valid media and enforces limits again at the PCM boundary", async () => {
  const { blob } = fakeMedia();
  const result = await decodeToMono16k(blob);
  expect(result.pcm.length).toBe(16000);
  expect(() => validatePcm(result)).not.toThrow();
  expect(() => validatePcm({ ...result, durationSec: MAX_MEDIA_SECONDS + 1 })).toThrow();
  expect(() => validatePcm({ ...result, pcm: new Float32Array(0) })).toThrow();
});

it("shares runtime acquisition across navigation, then releases idle memory", async () => {
  vi.useFakeTimers();
  const dispose = vi.fn(), cancel = vi.fn();
  const session = { dispose, cancel, isBusy: () => false } as unknown as AsrSession;
  const factory = vi.fn().mockResolvedValue(session);
  const manager = new TinyAsrRuntimeManager(factory, 1000);
  expect(await manager.acquire()).toBe(session);
  manager.release();
  await vi.advanceTimersByTimeAsync(500);
  expect(await manager.acquire()).toBe(session);
  expect(factory).toHaveBeenCalledTimes(1);
  manager.release();
  await vi.advanceTimersByTimeAsync(1000);
  expect(dispose).toHaveBeenCalledTimes(1);
});

it.each([
  ["Android Chrome", true, false], ["iOS Safari", false, false],
  ["Desktop Chrome", true, true], ["Desktop Firefox", true, true], ["Desktop Edge", true, true],
])("uses feature detection for a simulated %s profile", async (_browser, sab, isolated) => {
  vi.stubGlobal("Worker", class {});
  vi.stubGlobal("SharedArrayBuffer", sab ? class {} : undefined);
  vi.stubGlobal("crossOriginIsolated", isolated);
  vi.stubGlobal("navigator", { hardwareConcurrency: 4 });
  const session = new AsrSession(await TinyAsrRepository.create());
  expect(session.capabilities().multithread).toBe(sab && isolated);
  expect(session.capabilities().threads).toBe(sab && isolated ? 4 : 1);
});

it("uses OPFS for persistent model bytes when writable file handles are available", async () => {
  const files = new Map<string, Uint8Array>();
  const directory = {
    getFileHandle: async (name: string) => ({
      createWritable: async () => ({
        write: async (value: BufferSource) => {
          const view = value instanceof ArrayBuffer ? new Uint8Array(value) : new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
          files.set(name, new Uint8Array(view));
        },
        close: async () => {}, abort: async () => {},
      }),
      getFile: async () => ({ arrayBuffer: async () => (files.get(name) ?? new Uint8Array()).slice().buffer }),
    }),
    removeEntry: async (name: string) => { files.delete(name); },
  };
  vi.stubGlobal("navigator", { storage: { getDirectory: async () => ({
    getDirectoryHandle: async () => directory,
  }) } });
  const repo = await TinyAsrRepository.create();
  expect(repo.backend).toBe("opfs");
  await repo.putBytes("asset", bytes);
  expect([...files.keys()]).toContain("asset.bin");
  expect(await repo.getBytes("asset")).toEqual(bytes);
});

it("falls back to IndexedDB when exposed OPFS cannot actually write", async () => {
  vi.stubGlobal("indexedDB", new IDBFactory());
  const removeEntry = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { storage: { getDirectory: async () => ({
    getDirectoryHandle: async () => ({ getFileHandle: async () => ({}), removeEntry }),
  }) } });
  const repo = await TinyAsrRepository.create();
  expect(repo.backend).toBe("indexeddb");
  expect(removeEntry).toHaveBeenCalledTimes(1);
  repo.close();
});

it("does not publish a successful install when persistence fails", async () => {
  const repo = await TinyAsrRepository.create(), t = await target();
  vi.spyOn(repo, "putBytes").mockRejectedValue(new DOMException("quota", "QuotaExceededError"));
  const outcome = await new ModelDownloader(repo, vi.fn().mockResolvedValue(new Response(bytes))).download(t);
  expect(outcome.status).toBe("error");
  expect(await repo.getMetadata(t.key)).toBeNull();
});

it("reports unsupported inference capabilities instead of starting a worker", async () => {
  vi.stubGlobal("Worker", undefined);
  const session = new AsrSession(await TinyAsrRepository.create());
  expect(session.capabilities().worker).toBe(false);
  await expect(session.init()).rejects.toThrow("Web Worker");
  session.dispose();
});

it("aborts media decoding before reading source bytes", async () => {
  const { blob, read } = fakeMedia();
  const controller = new AbortController(); controller.abort();
  await expect(decodeToMono16k(blob, controller.signal)).rejects.toThrow("Cancelled");
  expect(read).not.toHaveBeenCalled();
});

it("recovers verified bytes with missing or older metadata without any download", async () => {
  const repo = await TinyAsrRepository.create(), t = await target();
  await repo.putBytes(t.key, bytes);
  const fetcher = vi.fn();
  const downloader = new ModelDownloader(repo, fetcher);
  expect((await downloader.download(t)).status).toBe("present");
  expect((await repo.getMetadata(t.key))?.version).toBe(t.version);
  expect(fetcher).not.toHaveBeenCalled();
});

it("rejects an over-hour native metadata duration before reading the file", async () => {
  const { blob, read } = fakeMedia();
  const revoke = vi.fn();
  vi.stubGlobal("URL", { createObjectURL: vi.fn(() => "blob:test"), revokeObjectURL: revoke });
  vi.stubGlobal("Audio", class {
    duration = MAX_MEDIA_SECONDS + 1;
    preload = ""; onloadedmetadata: (() => void) | null = null;
    onerror = null; canPlayType() { return "maybe"; } removeAttribute() {} load() {}
    set src(_value: string) { queueMicrotask(() => this.onloadedmetadata?.()); }
  });
  await expect(decodeToMono16k(blob)).rejects.toThrow("یک ساعت");
  expect(read).not.toHaveBeenCalled();
  expect(revoke).toHaveBeenCalledWith("blob:test");
});


it("cancels a stalled response reader and keeps only a resumable partial", async () => {
  const repo = await TinyAsrRepository.create(), t = await target();
  const controller = new AbortController(), cancel = vi.fn();
  const stream = new ReadableStream<Uint8Array>({ start(c) { c.enqueue(bytes.slice(0, 2)); }, cancel });
  const result = await new ModelDownloader(repo, vi.fn().mockResolvedValue(new Response(stream))).download(t, {
    signal: controller.signal, onProgress: p => { if (p.loaded === 2) controller.abort(); },
  });
  expect(result.status).toBe("cancelled");
  expect(cancel).toHaveBeenCalled();
  expect((await repo.getPart(t.key))?.length).toBe(2);
  expect(await repo.getBytes(t.key)).toBeNull();
});

it("loads the worklet from a same-origin file and stops tracks even when loading fails", async () => {
  const stop = vi.fn(), close = vi.fn().mockResolvedValue(undefined);
  const addModule = vi.fn().mockRejectedValue(new Error("worklet unavailable"));
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop }] }) } });
  vi.stubGlobal("AudioWorkletNode", class {});
  vi.stubGlobal("AudioContext", class {
    close = close;
    audioWorklet = { addModule };
  });
  await expect(openMicrophone(() => {})).rejects.toThrow("worklet unavailable");
  expect(stop).toHaveBeenCalledTimes(1);
  expect(close).toHaveBeenCalledTimes(1);
  // script-src 'self' blocks blob:/data: worklets, so the URL must be neither.
  expect(addModule.mock.calls[0][0]).toMatch(/resampler\.worklet/);
  expect(addModule.mock.calls[0][0]).not.toMatch(/^(blob|data):/);
});

it("automatically releases microphone tracks at the one-hour limit", async () => {
  vi.useFakeTimers();
  const stop = vi.fn(), close = vi.fn().mockResolvedValue(undefined), ended = vi.fn();
  const portClose = vi.fn();
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop }] }) } });
  vi.stubGlobal("URL", { createObjectURL: () => "blob:worklet", revokeObjectURL: vi.fn() });
  vi.stubGlobal("AudioWorkletNode", class { port = { onmessage: null, close: portClose }; disconnect() {} });
  vi.stubGlobal("AudioContext", class {
    close = close; state = "running";
    audioWorklet = { addModule: async () => {} };
    createMediaStreamSource() { return { connect() {}, disconnect() {} }; }
  });
  const capture = await openMicrophone(() => {}, undefined, ended);
  await vi.advanceTimersByTimeAsync(MAX_MEDIA_SECONDS * 1000);
  expect(stop).toHaveBeenCalledTimes(1);
  expect(portClose).toHaveBeenCalledTimes(1);
  expect(ended).toHaveBeenCalledTimes(1);
  capture.stop();
  expect(stop).toHaveBeenCalledTimes(1);
});

it("persists transcript drafts in IndexedDB for reload recovery", async () => {
  vi.stubGlobal("indexedDB", new IDBFactory());
  const draft = { id: "reload-draft", title: "Local", text: "متن محلی", words: [], segments: [],
    lang: "fa", sourceKind: "file" as const, durationSec: 2, createdAt: 1, updatedAt: 1 };
  await saveDraft(draft);
  expect(await draftStoragePersistent()).toBe(true);
  expect((await listDrafts()).find(row => row.id === draft.id)?.text).toBe("متن محلی");
});
