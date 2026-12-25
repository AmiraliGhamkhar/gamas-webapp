import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type BookletJob } from "../../services/api";

export type SaveState = "idle" | "pending" | "saving" | "saved" | "conflict" | "error";

/**
 * Debounced autosave with optimistic concurrency.
 *
 * `save(version)` must send the edit based on `version` and resolve to the new
 * version. A `409` from the server is surfaced as `conflict` and nothing is
 * retried automatically: the user decides whether to reload the newer copy.
 */
export function useAutosave(
  save: (version: number) => Promise<number>,
  initialVersion: number,
  delayMs = 1200,
) {
  const [state, setState] = useState<SaveState>("idle");
  const version = useRef(initialVersion);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const saveRef = useRef(save);
  useEffect(() => {
    saveRef.current = save;
  });

  const flush = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    setState("saving");
    try {
      version.current = await saveRef.current(version.current);
      setState("saved");
    } catch (error) {
      setState(error instanceof ApiError && error.status === 409 ? "conflict" : "error");
    }
  }, []);

  const schedule = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    setState("pending");
    timer.current = setTimeout(() => void flush(), delayMs);
  }, [delayMs, flush]);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  return { state, schedule, flush, version };
}

const TERMINAL = new Set(["completed", "failed", "cancelled"]);

/** Poll one durable job until it ends; `onDone` runs once with the final job. */
export function useJobWatch(onDone: (job: BookletJob) => void, intervalMs = 2000) {
  const [job, setJob] = useState<BookletJob | null>(null);
  const doneRef = useRef(onDone);
  useEffect(() => {
    doneRef.current = onDone;
  });

  useEffect(() => {
    if (!job || TERMINAL.has(job.status)) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api.getJob(job.job_id, controller.signal)
        .then(({ job: next }) => {
          setJob(next);
          if (TERMINAL.has(next.status)) doneRef.current(next);
        })
        .catch(() => {
          if (!controller.signal.aborted) setJob({ ...job });
        });
    }, intervalMs);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [job, intervalMs]);

  const running = job !== null && !TERMINAL.has(job.status);
  return { job, running, watch: setJob };
}

export function newIdempotencyKey(prefix: string): string {
  const random = typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return `${prefix}-${random}`;
}
