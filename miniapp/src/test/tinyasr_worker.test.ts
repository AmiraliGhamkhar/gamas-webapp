/** Execute the real worker dispatch with a deterministic WASM ABI test double. */
import { afterEach, expect, it, vi } from "vitest";

const wasm = vi.hoisted(() => ({
  paraOk: true, next: 0, errors: [] as number[], freed: [] as number[], pointer: 16,
}));
vi.mock("../tinyasr/glue", () => ({ instantiateGlue: async () => ({
  alloc(size: number) { const p = wasm.pointer; wasm.pointer += size; return p; },
  dealloc(p: number) { wasm.freed.push(p); },
  heapU8: () => new Uint8Array(1024 * 1024),
  lengthBytesUtf8: (s: string) => s.length,
  stringToUtf8() {}, utf8ToString: () => "",
  dispose: vi.fn(),
  exports: {
    tinyasr_version: () => 9, tinyasr_free() {},
    tinyasr_load(_p: number, _s: number, _v: number, _vs: number, err: number) { wasm.errors.push(err); return 1; },
    tinyasr_set_para: () => wasm.paraOk ? 1 : 0,
    tinyasr_file_new: () => 1, tinyasr_file_next: () => wasm.next,
    tinyasr_file_free() {}, tinyasr_file_progress: () => 1,
    tinyasr_file_lang: () => 0,
  },
}) }));

afterEach(() => vi.resetModules());
async function harness() {
  vi.resetModules(); wasm.paraOk = true; wasm.next = 0; wasm.errors = []; wasm.freed = []; wasm.pointer = 16;
  const postMessage = vi.fn();
  const worker = { onmessage: null as null | ((event: MessageEvent) => void), postMessage };
  vi.stubGlobal("self", worker);
  await import("../tinyasr/worker");
  const send = (message: unknown) => worker.onmessage?.({ data: message } as MessageEvent);
  const until = (type: string) => vi.waitFor(() => expect(postMessage.mock.calls.some(([msg]) => msg.type === type)).toBe(true));
  send({ type: "init", wasm: new ArrayBuffer(1), threads: 1 });
  await until("ready");
  return { send, until, postMessage };
}
it("allocates a live error buffer after replacing a model and completes NULL-next files", async () => {
  const { send, until, postMessage } = await harness();
  send({ type: "model", key: "asr:test", bytes: new ArrayBuffer(1), langs: ["fa"] });
  await until("loaded");
  expect(wasm.errors[0]).toBeGreaterThan(0);
  expect(wasm.freed).not.toContain(wasm.errors[0]);
  send({ type: "file", id: "file-test", key: "asr:test", pcm: new Float32Array(16000), langs: "fa" });
  await until("filedone");
  expect(postMessage.mock.calls.some(([msg]) => msg.type === "filedone" && msg.id === "file-test")).toBe(true);
});
it("does not advertise a successfully loaded model when paragraph setup fails", async () => {
  const { send, until, postMessage } = await harness();
  wasm.paraOk = false;
  send({ type: "model", key: "asr:test", bytes: new ArrayBuffer(1), para: new ArrayBuffer(1), langs: ["fa"] });
  await until("error");
  expect(postMessage.mock.calls.some(([msg]) => msg.type === "loaded")).toBe(false);
});
