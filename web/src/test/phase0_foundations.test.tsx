import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../services/apiClient";
import { api, type BookletJob } from "../services/api";
import { isActiveJob, isTerminalJob } from "../services/jobContract";
import { describeError } from "../lib/useAsync";
import { useJob } from "../lib/useJob";
import { toFa, wordCount } from "../lib/format";

/**
 * Phase 0 foundations: shared helpers that replaced per-screen copies.
 * These pin the behaviour the consolidated code must keep.
 */

function job(status: BookletJob["status"], extra: Partial<BookletJob> = {}): BookletJob {
  return {
    job_id: "job-1",
    status,
    job_type: "text_booklet",
    stage: "x",
    progress: 0,
    progress_message: "",
    attempts: 0,
    max_attempts: 3,
    reserved_seconds: 0,
    reserved_credits: 0,
    can_retry: false,
    safe_error_message: null,
    error_code: null,
    result_reference: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...extra,
  } as unknown as BookletJob;
}

describe("wordCount (moved to lib/format)", () => {
  it("counts whitespace-separated words and treats blank text as zero", () => {
    expect(wordCount("")).toBe(0);
    expect(wordCount("   \n\t ")).toBe(0);
    expect(wordCount("  یک  دو\nسه ")).toBe(3);
    expect(toFa(wordCount("a b c d"))).toBe("۴");
  });
});

describe("job status classification (jobContract)", () => {
  it("treats completed, failed and cancelled as terminal and nothing else", () => {
    expect(isTerminalJob(job("completed"))).toBe(true);
    expect(isTerminalJob(job("failed"))).toBe(true);
    expect(isTerminalJob(job("cancelled"))).toBe(true);
    expect(isTerminalJob(job("queued"))).toBe(false);
    expect(isTerminalJob(job("running"))).toBe(false);
    expect(isTerminalJob(job("retry_wait"))).toBe(false);
  });

  it("treats queued, running and retry_wait as active", () => {
    expect(isActiveJob(job("queued"))).toBe(true);
    expect(isActiveJob(job("running"))).toBe(true);
    expect(isActiveJob(job("retry_wait"))).toBe(true);
    expect(isActiveJob(job("completed"))).toBe(false);
  });
});

describe("describeError machine codes for booklet, job and question flows", () => {
  const cases: [string, number, string][] = [
    ["insufficient_balance", 402, "اعتبار کافی نیست. لطفاً اعتبار حساب را افزایش دهید."],
    ["queue_capacity", 429, "ظرفیت صف پردازش پر است؛ کمی بعد دوباره تلاش کنید."],
    ["no_source_sections", 400, "این بسته هنوز منبعی ندارد؛ ابتدا متن یا فایل درس را اضافه کنید."],
    ["question_limit", 409, "تعداد سؤال‌های این بسته به سقف مجاز رسیده است."],
    ["booklet_not_editable", 409, "این جزوه هنوز ساختار قابل ویرایش ندارد."],
    ["payload_too_large", 413, "حجم درخواست بیش از حد مجاز است."],
  ];

  it.each(cases)("shows Persian text, never the raw code %s", (code, status, text) => {
    const message = describeError(new ApiError("http", status, code));
    expect(message).toBe(text);
    expect(message).not.toContain(code);
  });
});

describe("useJob", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("polls an active job and reports the terminal job exactly once", async () => {
    const getJob = vi
      .spyOn(api, "getJob")
      .mockResolvedValueOnce({ job: job("running") } as never)
      .mockResolvedValueOnce({ job: job("completed") } as never);
    const onSettled = vi.fn();
    const { result } = renderHook(() => useJob({ intervalMs: 1000, onSettled }));

    act(() => result.current.watch(job("queued")));
    expect(result.current.running).toBe(true);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(getJob).toHaveBeenCalledTimes(1);
    expect(result.current.job?.status).toBe("running");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(result.current.job?.status).toBe("completed");
    expect(result.current.running).toBe(false);
    expect(onSettled).toHaveBeenCalledTimes(1);

    // Terminal: no further polling.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(getJob).toHaveBeenCalledTimes(2);
  });

  it("backs off after failures, keeps the last job, and recovers", async () => {
    const getJob = vi
      .spyOn(api, "getJob")
      .mockRejectedValueOnce(new ApiError("network"))
      .mockRejectedValueOnce(new ApiError("network"))
      .mockResolvedValueOnce({ job: job("completed") } as never);
    const { result } = renderHook(() =>
      useJob({ intervalMs: 1000, maxIntervalMs: 4000 }),
    );

    act(() => result.current.watch(job("running")));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000); // first failure, next in 2000
    });
    expect(getJob).toHaveBeenCalledTimes(1);
    expect(result.current.job?.status).toBe("running"); // last known job kept

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1999);
    });
    expect(getJob).toHaveBeenCalledTimes(1); // still waiting out the backoff

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1); // second failure, next in 4000
    });
    expect(getJob).toHaveBeenCalledTimes(2);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(4000);
    });
    expect(getJob).toHaveBeenCalledTimes(3);
    expect(result.current.job?.status).toBe("completed");
  });

  it("stops polling when unwatched", async () => {
    const getJob = vi.spyOn(api, "getJob").mockResolvedValue({ job: job("running") } as never);
    const { result } = renderHook(() => useJob({ intervalMs: 1000 }));
    act(() => result.current.watch(job("running")));
    act(() => result.current.watch(null));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(getJob).not.toHaveBeenCalled();
  });
});
