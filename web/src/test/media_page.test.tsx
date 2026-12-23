import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, ApiError, type BookletJob, type MediaInfo } from "../services/api";
import { MediaPage } from "../features/media/MediaPage";

const info: MediaInfo = {
  available: true, local_available: true, external_available: true,
  max_file_size_bytes: 100, max_duration_seconds: 7200, local_max_duration_seconds: 1800,
  extensions: [".mp3", ".wav"], price_seconds: 600,
};
const job: BookletJob = {
  job_id: "job-media", job_type: "media_transcription", status: "queued", stage: "queued",
  progress: 0, progress_message: "", attempts: 0, max_attempts: 3,
  created_at: "2026-12-22T10:00:00Z", updated_at: "2026-12-22T10:00:00Z",
  started_at: null, finished_at: null, error_code: null, safe_error_message: null,
  submission_id: 7, reserved_seconds: 600, billing_status: "reserved", can_retry: false, result_reference: null,
};
const me = { user_id: 1, credit_seconds: 1800, reward_points: 0, free_uses: {}, banned: false };
const START = "بارگذاری و ساخت جزوه";

function page(path = "/app/media") {
  return render(<MemoryRouter initialEntries={[path]}><MediaPage /></MemoryRouter>);
}
async function choose(name = "lecture.mp3", size = 10) {
  const input = await screen.findByLabelText(/فایل صوتی یا تصویری/);
  fireEvent.change(input, { target: { files: [new File(["x".repeat(size)], name, { type: "audio/mpeg" })] } });
}
const start = () => screen.getByRole("button", { name: START });
const disabled = (element: HTMLElement) => element.hasAttribute("disabled");

beforeEach(() => {
  vi.spyOn(api, "getMe").mockResolvedValue(me);
  vi.spyOn(api.media, "info").mockResolvedValue(info);
  vi.spyOn(api, "listJobs").mockResolvedValue({ jobs: [], limit: 25, offset: 0 });
  vi.spyOn(api, "getJob").mockResolvedValue({ job });
  vi.spyOn(api.media, "createUpload").mockResolvedValue({ upload_id: "u1", chunk_size: 6, chunk_count: 2 });
  vi.spyOn(api.media, "putChunk").mockResolvedValue({ received_bytes: 6 });
  vi.spyOn(api.media, "commit").mockResolvedValue({ upload_id: "u1", status: "committed" });
  vi.spyOn(api.media, "abandon").mockResolvedValue({ ok: true });
  vi.spyOn(api.media, "transcribe").mockResolvedValue({ job });
});
afterEach(() => { vi.restoreAllMocks(); });

it("uploads in chunks once, without consent by default, then tracks the job", async () => {
  page();
  await choose();
  fireEvent.click(start());
  fireEvent.click(start());
  await screen.findByText("در صف پردازش");
  expect(api.media.createUpload).toHaveBeenCalledTimes(1);
  expect(vi.mocked(api.media.putChunk).mock.calls.map((c) => [c[1], c[2].size])).toEqual([[0, 6], [1, 4]]);
  expect(vi.mocked(api.media.transcribe).mock.calls[0][0]).toMatchObject({
    upload_id: "u1", external_consent: false, language: "fa", output_formats: ["pdf"],
  });
  expect(screen.queryByText(/٪/)).toBeNull();
});

it.each([
  ["notes.exe", 10, "این نوع فایل پشتیبانی نمی‌شود."],
  ["big.mp3", 101, /حجم فایل بیش از/],
])("rejects %s before uploading", async (name, size, message) => {
  page();
  await choose(name, size);
  expect(screen.getByText(message)).toBeTruthy();
  expect(disabled(start())).toBe(true);
});

it("requires consent when only an external service is available and never names it", async () => {
  vi.mocked(api.media.info).mockResolvedValue({ ...info, local_available: false });
  page();
  await choose();
  expect(disabled(start())).toBe(true);
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(start());
  await waitFor(() => expect(api.media.transcribe).toHaveBeenCalled());
  expect(vi.mocked(api.media.transcribe).mock.calls[0][0].external_consent).toBe(true);
  expect(document.body.textContent).not.toMatch(/deepgram|speechmatics|tinyasr/i);
});

it("blocks a user without enough credit", async () => {
  vi.mocked(api.getMe).mockResolvedValue({ ...me, credit_seconds: 10 });
  page();
  await choose();
  await screen.findByText(/اعتبار کافی نیست/);
  expect(disabled(start())).toBe(true);
});

it("resumes an interrupted upload from the unacknowledged chunk", async () => {
  vi.mocked(api.media.putChunk)
    .mockResolvedValueOnce({ received_bytes: 6 })
    .mockRejectedValueOnce(new ApiError("http", 500, "internal"))
    .mockResolvedValue({ received_bytes: 10 });
  page();
  await choose();
  fireEvent.click(start());
  fireEvent.click(await screen.findByRole("button", { name: "ادامه و تلاش دوباره" }));
  await screen.findByText("در صف پردازش");
  expect(api.media.createUpload).toHaveBeenCalledTimes(1);
  expect(vi.mocked(api.media.putChunk).mock.calls.map((c) => c[1])).toEqual([0, 1, 1]);
});

it("keeps the uploaded file when the queue is full and resubmits without re-uploading", async () => {
  vi.mocked(api.media.transcribe).mockRejectedValueOnce(new ApiError("http", 429, "queue_capacity"));
  page();
  await choose();
  fireEvent.click(start());
  await screen.findByText(/ظرفیت صف تکمیل است/);
  fireEvent.click(screen.getByRole("button", { name: "ادامه و تلاش دوباره" }));
  await screen.findByText("در صف پردازش");
  expect(api.media.putChunk).toHaveBeenCalledTimes(2);
  expect(api.media.commit).toHaveBeenCalledTimes(1);
});

it("explains an expired session", async () => {
  vi.mocked(api.media.createUpload).mockRejectedValue(new ApiError("unauthorized", 401, "authentication_required"));
  page();
  await choose();
  fireEvent.click(start());
  await screen.findByText(/نشست شما پایان یافته است/);
});

it("restores an active job instead of offering a second upload", async () => {
  vi.mocked(api.listJobs).mockResolvedValue({ jobs: [job], limit: 25, offset: 0 });
  page();
  await screen.findByText("در صف پردازش");
  expect(screen.queryByLabelText(/فایل صوتی/)).toBeNull();
});

it("shows the transcript and downloads for a completed job", async () => {
  vi.mocked(api.getJob).mockResolvedValue({ job: { ...job, status: "completed", stage: "completed", result_reference: { pack_id: 9 } } });
  vi.spyOn(api.media, "transcript").mockResolvedValue({ text: "متن گفتار درس" });
  vi.spyOn(api, "getPack").mockResolvedValue({ pack: { pack_id: 9, user_id: 1, title: "درس", source_type: "media", status: "ready", created_at: job.created_at, updated_at: job.updated_at }, question_count: 0, assets: [
    { asset_id: 4, pack_id: 9, title: "درس.pdf", kind: "pdf", byte_size: 1, mime_type: "application/pdf", created_at: job.created_at },
  ] });
  page("/app/media?job=job-media");
  await screen.findByRole("button", { name: "دریافت PDF" });
  expect(screen.getByText("متن گفتار درس")).toBeTruthy();
  expect(screen.getByRole("link", { name: "مشاهده در کتابخانه" }).getAttribute("href")).toBe("/app/library");
});

it("offers retry only when the server allows it and shows the safe message", async () => {
  vi.mocked(api.getJob).mockResolvedValue({ job: { ...job, status: "failed", can_retry: true, error_code: "timeout", safe_error_message: "زمان پردازش تمام شد" } });
  vi.spyOn(api.media, "transcript").mockRejectedValue(new ApiError("not_found", 404));
  const retry = vi.spyOn(api, "retryJob").mockResolvedValue({ job, deduplicated: false, price_seconds: 600 });
  page("/app/media?job=job-media");
  await screen.findByText("زمان پردازش تمام شد");
  expect(screen.queryByText("timeout")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /تلاش دوباره با/ }));
  await waitFor(() => expect(retry).toHaveBeenCalledWith("job-media"));
});
