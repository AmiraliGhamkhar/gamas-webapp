import { useCallback, useEffect, useRef, useState } from "react";
import { api, type BookletJob } from "../services/api";
import { isActiveJob, isTerminalJob } from "../services/jobContract";

export interface UseJobOptions {
  /** Delay between polls while the job is active. */
  intervalMs?: number;
  /** Ceiling for the delay after consecutive poll failures. */
  maxIntervalMs?: number;
  /** Called once with the terminal job (completed, failed or cancelled). */
  onSettled?: (job: BookletJob) => void;
}

/**
 * Polls one durable job until it reaches a terminal status.
 *
 * `watch(job)` starts polling a job (or stops with `null`). A failed poll keeps
 * the last known job and retries with doubling delay up to `maxIntervalMs`; a
 * successful poll resets the delay. Polling is aborted on unmount and when the
 * watched job changes, so a stale response never overwrites a newer one.
 */
export function useJob(options: UseJobOptions = {}) {
  const { intervalMs = 2000, maxIntervalMs = 15000 } = options;
  const [job, setJob] = useState<BookletJob | null>(null);
  const settledRef = useRef(options.onSettled);
  useEffect(() => {
    settledRef.current = options.onSettled;
  });

  useEffect(() => {
    if (!job || isTerminalJob(job)) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = intervalMs;

    const poll = () => {
      api
        .getJob(job.job_id, controller.signal)
        .then(({ job: next }) => {
          if (controller.signal.aborted) return;
          delay = intervalMs;
          setJob(next);
          if (isTerminalJob(next)) settledRef.current?.(next);
        })
        .catch(() => {
          if (controller.signal.aborted) return;
          // Keep the last known job visible; back off instead of hammering.
          delay = Math.min(delay * 2, maxIntervalMs);
          timer = setTimeout(poll, delay);
        });
    };

    timer = setTimeout(poll, delay);
    return () => {
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [job, intervalMs, maxIntervalMs]);

  const watch = useCallback((next: BookletJob | null) => setJob(next), []);
  const running = job !== null && isActiveJob(job);
  return { job, running, watch };
}
