/**
 * Source of the helper-thread worker for the multi-threaded TinyASR build.
 *
 * The main worker owns the shared wasm memory; each helper instantiates the
 * same module on that memory with its own stack and thread-local storage and
 * runs its share of every parallel step. The control block is the documented
 * six-slot Int32Array: 0 step, 1 task count, 2 next task, 3 helpers done,
 * 4 task, 5 context.
 *
 * This is a clean-room implementation of the protocol the upstream demo
 * documents; no upstream code is copied.
 */

export const HELPER_SOURCE = `
onmessage = (event) => {
  const w = event.data;
  try {
    const e = new WebAssembly.Instance(w.mod, {
      env: {
        memory: w.memory,
        now: () => performance.now() / 1000,
        parallel_for: () => { throw new Error("nested parallel step"); }
      }
    }).exports;
    e.__stack_pointer.value = w.top;
    e.__wasm_init_tls(w.tls);
    postMessage({ type: "up" });
    const ctl = w.ctl;
    let seen = 0;
    for (;;) {
      for (let k = 0; Atomics.load(ctl, 0) === seen; k++) {
        if (k > w.spin) Atomics.wait(ctl, 0, seen);
      }
      seen = Atomics.load(ctl, 0);
      const n = ctl[1], task = ctl[4], ctx = ctl[5];
      for (;;) {
        const i = Atomics.add(ctl, 2, 1);
        if (i >= n) break;
        e.tinyasr_web_task(task, ctx, i);
      }
      Atomics.add(ctl, 3, 1);
      Atomics.notify(ctl, 3);
    }
  } catch (error) {
    postMessage({ type: "error", text: String((error && error.message) || error) });
  }
};
`;

export const HELPER_STACK_SIZE = 1 << 20;
export const HELPER_SPIN = 2000;
