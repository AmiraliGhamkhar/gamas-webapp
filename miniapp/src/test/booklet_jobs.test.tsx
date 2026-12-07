import { webcrypto } from "node:crypto";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, ApiError, type BookletJob } from "../services/api";
import { BookletPanel } from "../features/tinyasr/BookletPanel";

const job: BookletJob = {
  job_id: "job-test", job_type: "text_booklet", status: "queued", stage: "queued",
  progress: 0, progress_message: "در صف", attempts: 0, max_attempts: 3,
  created_at: "2026-12-06T10:00:00Z", updated_at: "2026-12-06T10:00:00Z",
  started_at: null, finished_at: null, error_code: null, safe_error_message: null,
  submission_id: 7, reserved_seconds: 600, billing_status: "reserved", can_retry: false, result_reference: null,
};
const admission = { job, deduplicated: false, price_seconds: 600 };
function panel(text = "تعریف علمی الگوریتم") {
  return render(<MemoryRouter><BookletPanel transcript={text} title="درس" wordCount={3} disabled={!text} /></MemoryRouter>);
}
beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal("crypto", webcrypto);
  vi.spyOn(api, "getMe").mockResolvedValue({ user_id: -1, credit_seconds: 1800, reward_points: 0, free_uses: {}, banned: false, bot_username: "gamas" });
  vi.spyOn(api, "listJobs").mockResolvedValue({ jobs: [], limit: 25, offset: 0 });
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); localStorage.clear(); });

it("submits only text/settings, displays worker stages, completion, and Library downloads", async () => {
  const create = vi.spyOn(api, "createBookletJob").mockResolvedValue(admission);
  const read = vi.spyOn(api, "getJob")
    .mockResolvedValueOnce({ job: { ...job, status: "running", stage: "structuring", progress_message: "تولید بخش‌ها" } })
    .mockResolvedValue({ job: { ...job, status: "completed", stage: "completed", result_reference: { pack_id: 9 } } });
  vi.spyOn(api, "getPack").mockResolvedValue({ pack: { pack_id: 9, user_id: -1, title: "درس", source_type: "text", status: "ready", created_at: job.created_at, updated_at: job.updated_at }, question_count: 0, assets: [
    { asset_id: 4, pack_id: 9, title: "درس.pdf", kind: "pdf", byte_size: 100, mime_type: "application/pdf", created_at: job.created_at },
  ] });
  const download = vi.spyOn(api, "downloadAsset").mockResolvedValue({ blob: new Blob(["pdf"]), filename: "درس.pdf" });
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:booklet"), revokeObjectURL: vi.fn() }));
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  const view = panel();
  const button = screen.getByRole("button", { name: "تولید کتابچهٔ ابری" });
  await waitFor(() => expect(button.hasAttribute("disabled")).toBe(false));
  fireEvent.click(button);
  await screen.findByText("تولید بخش‌ها");
  expect(create.mock.calls[0][0]).toMatchObject({ raw_text: "تعریف علمی الگوریتم", output_formats: ["pdf"], language: "auto", note_mode: "full" });
  expect(Object.keys(create.mock.calls[0][0]).sort()).toEqual(["idempotency_key", "language", "note_mode", "output_formats", "raw_text", "title"]);
  await screen.findByRole("button", { name: "دریافت PDF" }, { timeout: 5000 });
  expect(screen.getByRole("link", { name: "مشاهده در کتابخانه" }).getAttribute("href")).toBe("/app/library");
  fireEvent.click(screen.getByRole("button", { name: "دریافت PDF" }));
  await waitFor(() => expect(download).toHaveBeenCalledWith(9, 4));
  view.unmount();
  expect(read.mock.calls[read.mock.calls.length - 1]?.[1]?.aborted).toBe(true);
});

it("keeps booklet submission offline and does not queue the transcript automatically", async () => {
  vi.stubGlobal("navigator", Object.create(navigator, { onLine: { value: false } }));
  const create = vi.spyOn(api, "createBookletJob").mockResolvedValue(admission);
  panel();
  expect(await screen.findByText(/آفلاین هستید/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "تولید کتابچهٔ ابری" }).hasAttribute("disabled")).toBe(true);
  expect(create).not.toHaveBeenCalled();
});

it("recovers a job after refresh without an open transcript and stops on processing failure", async () => {
  localStorage.setItem("gamas:booklet:-1", job.job_id);
  vi.spyOn(api, "getJob").mockResolvedValue({ job: { ...job, status: "failed", error_code: "note_quality", safe_error_message: "پوشش متن تأیید نشد" } });
  panel("");
  await screen.findByText("پوشش متن تأیید نشد");
  expect(screen.queryByRole("button", { name: /تلاش دوباره با/ })).toBeNull();
  expect(screen.getByRole("button", { name: "تولید کتابچهٔ ابری" }).hasAttribute("disabled")).toBe(true);
});

it("reuses the exact idempotency key after a lost submission response and suppresses double clicks", async () => {
  const create = vi.spyOn(api, "createBookletJob").mockRejectedValueOnce(new ApiError("network")).mockResolvedValue(admission);
  vi.spyOn(api, "getJob").mockResolvedValue({ job });
  panel();
  const button = screen.getByRole("button", { name: "تولید کتابچهٔ ابری" });
  await waitFor(() => expect(button.hasAttribute("disabled")).toBe(false));
  fireEvent.click(button); fireEvent.click(button);
  await screen.findByRole("alert");
  expect(create).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "تولید کتابچهٔ ابری" }));
  await waitFor(() => expect(create).toHaveBeenCalledTimes(2));
  expect(create.mock.calls[0][0].idempotency_key).toBe(create.mock.calls[1][0].idempotency_key);
});

it.each([ ["insufficient_balance", "اعتبار کافی نیست"], ["queue_capacity", "ظرفیت صف تکمیل است"] ])("displays %s without claiming a created job", async (code, message) => {
  vi.spyOn(api, "createBookletJob").mockRejectedValue(new ApiError("http", 429, code));
  panel();
  const button = screen.getByRole("button", { name: "تولید کتابچهٔ ابری" });
  await waitFor(() => expect(button.hasAttribute("disabled")).toBe(false));
  fireEvent.click(button);
  expect((await screen.findByRole("alert")).textContent).toContain(message);
  expect(screen.queryByRole("status")).toBeNull();
});

it("rejects malformed job payloads instead of rendering assumed fields", async () => {
  const { jobResponse, jobListResponse } = await import("../services/jobContract");
  expect(() => jobResponse({ job: { ...job, result_reference: { pack_id: -9 } } })).toThrow(ApiError);
  expect(() => jobListResponse({ jobs: null, limit: 1, offset: 0 } as never)).toThrow(ApiError);
  expect(() => jobResponse({ job })).not.toThrow();
});

it("recovers polling after a network error and cleans up the request on unmount", async () => {
  localStorage.setItem("gamas:booklet:-1", job.job_id);
  const read = vi.spyOn(api, "getJob").mockRejectedValueOnce(new ApiError("network"))
    .mockResolvedValue({ job: { ...job, status: "running", progress_message: "در حال بازیابی" } });
  const view = panel("");
  await screen.findByRole("alert");
  await screen.findByText("در حال بازیابی", {}, { timeout: 6000 });
  view.unmount();
  expect(read.mock.calls[read.mock.calls.length - 1]?.[1]?.aborted).toBe(true);
});
