/**
 * Minimal glue for the TinyASR wasm build.
 *
 * The upstream browser demo embeds its own Emscripten glue inside
 * `web/index.html`. This is a clean-room equivalent driven by the documented C
 * API in `include/tinyasr.h` and the import/export tables of the shipped
 * `web/tinyasr*.wasm` files:
 *
 *   - single-thread builds import only `env.now` and export their own `memory`;
 *   - `-mt` builds import `env.memory`, `env.now` and `env.parallel_for`, and
 *     export `tinyasr_web_task` / `tinyasr_web_parallel_for`.
 *
 * Allocation uses the library's own `tinyasr_alloc` / `tinyasr_dealloc`
 * (there is no malloc export). Nothing here is invented: every symbol maps to
 * an export or import that exists in the pinned artifacts.
 */

import { HELPER_SOURCE, HELPER_SPIN, HELPER_STACK_SIZE } from "./helper-src";

export interface TinyAsrExports {
  memory?: WebAssembly.Memory;
  tinyasr_alloc: (size: number) => number;
  tinyasr_dealloc: (ptr: number, size: number) => void;
  tinyasr_clock?: () => number;
  tinyasr_web_task?: (task: number, ctx: number, i: number) => void;
  tinyasr_web_parallel_for?: () => number;
  __stack_pointer?: { value: number };
  __tls_size?: { value: number };
  __wasm_init_tls?: (ptr: number) => void;
  tinyasr_version: () => number;
  tinyasr_load: (
    asr: number,
    asrLen: number,
    vad: number,
    vadLen: number,
    err: number,
    errLen: number,
  ) => number;
  tinyasr_set_para: (
    m: number,
    para: number,
    paraLen: number,
    err: number,
    errLen: number,
  ) => number;
  tinyasr_set_threads: (m: number, n: number) => void;
  tinyasr_session_new: (
    m: number,
    langs: number,
    startLang: number,
    clock: number,
    beam: number,
    lowCpu: number,
  ) => number;
  /** Returned strings are pointers into wasm memory, owned by the object. */
  tinyasr_session_push: (s: number, pcm: number, n: number) => number;
  tinyasr_session_finish: (s: number) => number;
  tinyasr_session_lang: (s: number) => number;
  tinyasr_session_free: (s: number) => void;
  tinyasr_file_new: (m: number, pcm: number, n: number, langs: number, beam: number) => number;
  tinyasr_file_lang: (f: number) => number;
  tinyasr_file_next: (f: number) => number;
  tinyasr_file_progress: (f: number) => number;
  tinyasr_file_free: (f: number) => void;
  tinyasr_free: (m: number) => void;
}

export interface TinyAsrGlue {
  exports: TinyAsrExports;
  memory: WebAssembly.Memory;
  alloc: (size: number) => number;
  dealloc: (ptr: number, size: number) => void;
  heapU8: () => Uint8Array;
  heapF32: () => Float32Array;
  utf8ToString: (ptr: number) => string;
  stringToUtf8: (text: string, ptr: number) => number;
  lengthBytesUtf8: (text: string) => number;
  /** 0 when the module runs on the calling thread only. */
  helperCount: number;
  dispose: () => void;
}

export interface InstantiateOptions {
  /** SharedArrayBuffer-backed memory: only valid in a cross-origin isolated page. */
  shared?: boolean;
  memory?: WebAssembly.Memory;
  /** Total threads wanted; >1 starts helper workers for the `-mt` build. */
  helperCount?: number;
}

const HELPER_START_TIMEOUT_MS = 5000;

export async function instantiateGlue(
  wasm: ArrayBuffer,
  options: InstantiateOptions = {},
): Promise<TinyAsrGlue> {
  const shared = options.shared ?? false;
  const now = (): number => performance.now() / 1000;

  if (!shared) {
    const result = await WebAssembly.instantiate(wasm, { env: { now } });
    const exports = result.instance.exports as unknown as TinyAsrExports;
    if (!exports.memory) throw new Error("فایل WASM معتبر TinyASR نیست");
    return {
      ...buildGlue(exports, exports.memory),
      helperCount: 0,
      dispose: () => undefined,
    };
  }

  const memory =
    options.memory ??
    new WebAssembly.Memory({ initial: 1024, maximum: 16384, shared: true });
  const ctl = new Int32Array(new SharedArrayBuffer(64));
  // Assigned after the helper closures below are created; they capture it by reference.
  // eslint-disable-next-line prefer-const
  let exports: TinyAsrExports;
  let helperCount = 0;
  let helpersDead = false;
  const workers: Worker[] = [];

  const serialFor = (n: number, task: number, ctx: number): void => {
    for (let i = 0; i < n; i += 1) exports.tinyasr_web_task?.(task, ctx, i);
  };

  const parallelFor = (n: number, task: number, ctx: number): void => {
    if (helperCount === 0) {
      serialFor(n, task, ctx);
      return;
    }
    ctl[1] = n;
    ctl[4] = task;
    ctl[5] = ctx;
    Atomics.store(ctl, 2, 0);
    Atomics.store(ctl, 3, 0);
    Atomics.add(ctl, 0, 1);
    Atomics.notify(ctl, 0);
    for (;;) {
      const i = Atomics.add(ctl, 2, 1);
      if (i >= n) break;
      exports.tinyasr_web_task?.(task, ctx, i);
    }
    for (let k = 0; Atomics.load(ctl, 3) < helperCount; k += 1) {
      if (helpersDead) throw new Error("helper thread failed");
      if (k > HELPER_SPIN) Atomics.wait(ctl, 3, Atomics.load(ctl, 3), 1);
    }
  };

  const result = await WebAssembly.instantiate(wasm, {
    env: { memory, now, parallel_for: parallelFor },
  });
  exports = result.instance.exports as unknown as TinyAsrExports;

  const wanted = Math.max(0, Math.min((options.helperCount ?? 1) - 1, 8));
  if (wanted > 0 && typeof Worker !== "undefined") {
    try {
      const mod = new WebAssembly.Module(wasm);
      const src = URL.createObjectURL(new Blob([HELPER_SOURCE], { type: "text/javascript" }));
      let up = 0;
      let failed = false;
      await new Promise<void>((resolve) => {
        const timer = setTimeout(() => {
          failed = true;
          resolve();
        }, HELPER_START_TIMEOUT_MS);
        for (let k = 0; k < wanted; k += 1) {
          const worker = new Worker(src);
          const stack = exports.tinyasr_alloc(HELPER_STACK_SIZE);
          const tlsSize = exports.__tls_size?.value ?? 0;
          const tls = tlsSize > 0 ? exports.tinyasr_alloc(tlsSize) : 0;
          worker.onmessage = (event: MessageEvent) => {
            const data = event.data as { type?: string } | null;
            if (data?.type === "up") {
              up += 1;
              if (up === wanted) {
                clearTimeout(timer);
                resolve();
              }
            } else if (data?.type === "error") {
              failed = true;
              helpersDead = true;
            }
          };
          worker.onerror = () => {
            failed = true;
            helpersDead = true;
          };
          workers.push(worker);
          worker.postMessage({
            mod,
            memory,
            ctl,
            top: stack + HELPER_STACK_SIZE,
            tls,
            spin: HELPER_SPIN,
          });
        }
      });
      URL.revokeObjectURL(src);
      if (!failed && up === wanted) {
        helperCount = wanted;
      }
    } catch {
      helperCount = 0;
    }
  }

  if (helperCount === 0) {
    for (const worker of workers) {
      try {
        worker.terminate();
      } catch {
        /* ignore */
      }
    }
  }

  const glue = buildGlue(exports, memory);
  return {
    ...glue,
    helperCount,
    dispose: () => {
      helpersDead = true;
      for (const worker of workers) {
        try {
          worker.terminate();
        } catch {
          /* ignore */
        }
      }
    },
  };
}

function buildGlue(exports: TinyAsrExports, memory: WebAssembly.Memory): Omit<TinyAsrGlue, "helperCount" | "dispose"> {
  if (typeof exports.tinyasr_version !== "function" || typeof exports.tinyasr_load !== "function") {
    throw new Error("فایل WASM معتبر TinyASR نیست");
  }
  const decoder = new TextDecoder();
  const encoder = new TextEncoder();
  return {
    exports,
    memory,
    alloc: (size: number) => exports.tinyasr_alloc(size),
    dealloc: (ptr: number, size: number) => exports.tinyasr_dealloc(ptr, size),
    heapU8: () => new Uint8Array(memory.buffer),
    heapF32: () => new Float32Array(memory.buffer),
    utf8ToString: (ptr: number) => {
      const heap = new Uint8Array(memory.buffer);
      let end = ptr;
      while (end < heap.length && heap[end] !== 0) end += 1;
      return decoder.decode(heap.subarray(ptr, end));
    },
    stringToUtf8: (text: string, ptr: number) => {
      const bytes = encoder.encode(text);
      new Uint8Array(memory.buffer).set(bytes, ptr);
      return bytes.length;
    },
    lengthBytesUtf8: (text: string) => encoder.encode(text).length,
  };
}
