import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, ApiError, type BookletJob } from "../../services/api";
import { clearDraft, readDraft, writeDraft } from "./drafts";

export type SaveState = "idle" | "pending" | "saving" | "saved" | "conflict" | "error";

export type SaveFn = (version: number, options: { keepalive: boolean }) => Promise<number>;

/** Pending-save flushers of every open card, so structural actions can wait for them. */
export type FlushRegistry = Set<() => Promise<void>>;
export const FlushRegistryContext = createContext<FlushRegistry | null>(null);

/** Await every card's pending save (used before add/delete/reorder reloads). */
export async function flushAll(registry: FlushRegistry): Promise<void> {
  await Promise.all([...registry].map((flush) => flush().catch(() => undefined)));
}

interface AutosaveOptions {
  delayMs?: number;
  /** sessionStorage key of the local draft backup; omitted means no backup. */
  draftKey?: string;
}

/**
 * Debounced autosave with optimistic concurrency that never loses an edit.
 *
 * `save(version)` must send the edit based on `version` and resolve to the new
 * version. Pending edits are flushed on unmount (route change), when the tab
 * is hidden and on `pagehide`/`beforeunload`; those last-chance saves use
 * `fetch` keepalive with the normal cookie + CSRF headers (`sendBeacon` cannot
 * send the CSRF header or a `PUT`). Every pending edit is mirrored into a
 * local draft first, cleared only after the server accepted it. A `409` is
 * surfaced as `conflict` and nothing is retried automatically: the local edit
 * stays, and the user chooses `discard` (reload the server copy) or
 * `overwrite(latestVersion)`.
 */
export function useAutosave(save: SaveFn, initialVersion: number, options: AutosaveOptions | number = {}) {
  const { delayMs = 1200, draftKey } = typeof options === "number" ? { delayMs: options } : options;
  const [state, setState] = useState<SaveState>("idle");
  const version = useRef(initialVersion);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dirty = useRef(false);
  const conflicted = useRef(false);
  const edits = useRef(0);
  const chain = useRef<Promise<void>>(Promise.resolve());
  const saveRef = useRef(save);
  const registry = useContext(FlushRegistryContext);
  useEffect(() => {
    saveRef.current = save;
  });

  const run = useCallback(async (keepalive: boolean) => {
    if (!dirty.current || conflicted.current) return;
    const editAtStart = edits.current;
    setState("saving");
    try {
      version.current = await saveRef.current(version.current, { keepalive });
      if (edits.current === editAtStart) {
        dirty.current = false;
        if (draftKey) clearDraft(draftKey);
        setState("saved");
      } else {
        // Typing continued during the save: keep the draft, save again soon.
        if (draftKey) writeDraftBase(draftKey, version.current);
        setState("pending");
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        conflicted.current = true;
        setState("conflict");
      } else {
        setState("error");
      }
    }
  }, [draftKey]);

  const flush = useCallback((keepalive = false): Promise<void> => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    // A last-chance save must start synchronously: the page may be frozen
    // before a queued microtask runs, so it does not wait behind the chain.
    chain.current = keepalive ? run(true) : chain.current.then(() => run(false));
    return chain.current;
  }, [run]);

  const schedule = useCallback((snapshot?: unknown) => {
    edits.current += 1;
    dirty.current = true;
    if (draftKey && snapshot !== undefined) writeDraft(draftKey, version.current, snapshot);
    if (conflicted.current) return;
    if (timer.current) clearTimeout(timer.current);
    setState("pending");
    timer.current = setTimeout(() => {
      void flush();
    }, delayMs);
  }, [delayMs, draftKey, flush]);

  /** Conflict: replace the server copy with the local edit, based on `latest`. */
  const overwrite = useCallback((latest: number) => {
    version.current = latest;
    conflicted.current = false;
    dirty.current = true;
    return flush();
  }, [flush]);

  /** Drop the local edit and its draft (before reloading the server copy). */
  const discard = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    dirty.current = false;
    conflicted.current = false;
    if (draftKey) clearDraft(draftKey);
    setState("idle");
  }, [draftKey]);

  // Last-chance saves: hidden tab, page unload and unmount (route change).
  useEffect(() => {
    const lastChance = () => {
      if (dirty.current && !conflicted.current) void flush(true);
    };
    const onVisibility = () => {
      if (document.visibilityState === "hidden") lastChance();
    };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pagehide", lastChance);
    window.addEventListener("beforeunload", lastChance);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pagehide", lastChance);
      window.removeEventListener("beforeunload", lastChance);
      lastChance();
      if (timer.current) clearTimeout(timer.current);
    };
  }, [flush]);

  useEffect(() => {
    if (!registry) return;
    const pending = () => (dirty.current && !conflicted.current ? flush() : Promise.resolve());
    registry.add(pending);
    return () => {
      registry.delete(pending);
    };
  }, [registry, flush]);

  return { state, schedule, flush, overwrite, discard, version };
}

function writeDraftBase(key: string, base: number): void {
  const current = readDraft<unknown>(key);
  if (current) writeDraft(key, base, current.value);
}

const TERMINAL = new Set(["completed", "failed", "cancelled"]);
const MAX_POLL_FAILURES = 5;

/** Poll one durable job until it ends; `onDone` runs once with the final job. */
export function useJobWatch(onDone: (job: BookletJob) => void, intervalMs = 2000) {
  const [job, setJob] = useState<BookletJob | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);
  const failuresRef = useRef(0);
  const doneRef = useRef(onDone);
  useEffect(() => {
    doneRef.current = onDone;
  });

  const watch = useCallback((next: BookletJob | null) => {
    failuresRef.current = 0;
    setPollError(null);
    setJob(next);
  }, []);

  useEffect(() => {
    if (!job || TERMINAL.has(job.status)) return;
    const controller = new AbortController();
    const delay = intervalMs * Math.pow(2, Math.min(failuresRef.current, 4));
    const timer = setTimeout(() => {
      api.getJob(job.job_id, controller.signal)
        .then(({ job: next }) => {
          failuresRef.current = 0;
          setPollError(null);
          setJob(next);
          if (TERMINAL.has(next.status)) doneRef.current(next);
        })
        .catch((err: unknown) => {
          if (controller.signal.aborted) return;
          const fatal = err instanceof ApiError && (err.status === 401 || err.status === 403 || err.status === 404);
          failuresRef.current += 1;
          if (fatal || failuresRef.current >= MAX_POLL_FAILURES) {
            setPollError(err instanceof ApiError ? err.code : "network_error");
            return;
          }
          setJob({ ...job });
        });
    }, delay);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [job, intervalMs]);

  const running = job !== null && !TERMINAL.has(job.status) && pollError === null;
  return { job, running, error: pollError, watch };
}

export function newIdempotencyKey(prefix: string): string {
  const random = typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return `${prefix}-${random}`;
}
