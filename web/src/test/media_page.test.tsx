import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, ApiError, type BookletJob, type MediaInfo } from "../services/api";
import { MediaPage } from "../features/media/MediaPage";

const info: MediaInfo = {
  available: true, local_available: true, external_available: true,
  max_file_size_bytes: 100, max_duration_seconds: 7200, local_max_duration_seconds: 1800,
  extensions: [".mp3", ".wav"], price_credits: 100,
};
const job: BookletJob = {
  job_id: "job-media", job_type: "media_transcription", status: "queued", stage: "queued",
  progress: 0, progress_message: "", attempts: 0, max_attempts: 3,
  created_at: "2026-12-22T10:00:00Z", updated_at: "2026-12-22T10:00:00Z",
  started_at: null, finished_at: null, error_code: null, safe_error_message: null,
  submission_id: 7, reserved_seconds: 600, reserved_credits: 100, billing_status: "reserved", can_retry: false, result_reference: null,
};
const me = { user_id: 1, credits: 300, reward_points: 0, free_uses: {}, banned: false };
const START = "بارگذاری و ساخت جزوه";

function page(path = "/app/media") {
  return render(<MemoryRouter initialEntries={[path]}><MediaPage /></MemoryRouter>);
}
async function choose(name = "lecture.mp3", size = 10, type = "audio/mpeg") {
  const input = await screen.findByLabelText(/فایل درس/);
  fireEvent.change(input, { target: { files: [new File(["x".repeat(size)], name, { type })] } });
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
  vi.mocked(api.getMe).mockResolvedValue({ ...me, credits: 1 });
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
  expect(screen.queryByLabelText(/فایل درس/)).toBeNull();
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
  const retry = vi.spyOn(api, "retryJob").mockResolvedValue({ job, deduplicated: false, price_credits: 100 });
  page("/app/media?job=job-media");
  await screen.findByText("زمان پردازش تمام شد");
  expect(screen.queryByText("timeout")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /تلاش دوباره با/ }));
  await waitFor(() => expect(retry).toHaveBeenCalledWith("job-media"));
});

const anyInput: MediaInfo = {
  ...info,
  media_available: true,
  extensions: [".mp3", ".mp4", ".pdf", ".docx", ".pptx"],
  kinds: {
    audio: { extensions: [".mp3"], max_file_size_bytes: 100, available: true },
    video: { extensions: [".mp4"], max_file_size_bytes: 100, available: true },
    document: { extensions: [".docx", ".pdf"], max_file_size_bytes: 20, available: true },
    presentation: { extensions: [".pptx"], max_file_size_bytes: 100, available: true },
  },
  document_max_pages: 500,
  document_max_chars: 600000,
};

it("lists every supported kind with its formats and limits in Persian", async () => {
  vi.mocked(api.media.info).mockResolvedValue(anyInput);
  page();
  const list = await screen.findByRole("list", { name: "قالب‌های پشتیبانی‌شده" });
  expect(list.textContent).toMatch(/سند \(docx، pdf\)/);
  expect(list.textContent).toMatch(/اسکن‌شده/);
  expect(list.textContent).toMatch(/ارائهٔ پاورپوینت \(pptx\)/);
  expect(list.textContent).toMatch(/صدای ویدیو/);
});

it("uploads a document without speech options and sends no consent", async () => {
  vi.mocked(api.media.info).mockResolvedValue(anyInput);
  page();
  await choose("جزوه.pdf", 10, "application/pdf");
  expect(screen.getByText("نوع فایل: سند")).toBeTruthy();
  expect(screen.queryByRole("group", { name: "زبان گفتار" })).toBeNull();
  expect(screen.getByRole("group", { name: "قالب جزوه" })).toBeTruthy();
  expect(screen.queryByRole("checkbox")).toBeNull();
  fireEvent.click(start());
  await screen.findByText("در صف پردازش");
  expect(vi.mocked(api.media.transcribe).mock.calls[0][0]).toMatchObject({ external_consent: false, language: "fa" });
});

it("applies the per-kind size limit and refuses unknown kinds", async () => {
  vi.mocked(api.media.info).mockResolvedValue(anyInput);
  page();
  await choose("big.docx", 21, "application/octet-stream");
  expect(screen.getByText(/حجم فایل بیش از/)).toBeTruthy();
  await choose("deck.pptx", 21, "application/octet-stream");
  expect(screen.getByText("نوع فایل: ارائهٔ پاورپوینت")).toBeTruthy();
  expect(disabled(start())).toBe(false);
  await choose("photo.png", 5, "image/png");
  expect(screen.getByText("این نوع فایل پشتیبانی نمی‌شود.")).toBeTruthy();
});

it("keeps documents open when speech recognition is unavailable", async () => {
  vi.mocked(api.media.info).mockResolvedValue({
    ...anyInput,
    media_available: false,
    kinds: { ...anyInput.kinds!, audio: { ...anyInput.kinds!.audio, available: false }, video: { ...anyInput.kinds!.video, available: false } },
  });
  page();
  await choose("lecture.mp3");
  expect(screen.getByText("سرویس تبدیل گفتار به متن اکنون در دسترس نیست.")).toBeTruthy();
  await choose("notes.docx", 5, "application/octet-stream");
  expect(disabled(start())).toBe(false);
});

it("explains a file whose bytes do not match its extension and forgets the session", async () => {
  vi.mocked(api.media.info).mockResolvedValue(anyInput);
  vi.mocked(api.media.commit).mockRejectedValueOnce(new ApiError("http", 400, "content_mismatch"));
  page();
  await choose("fake.pdf", 10, "application/pdf");
  fireEvent.click(start());
  await screen.findByText(/محتوای فایل با پسوند آن هم‌خوانی ندارد/);
  expect(screen.getByRole("button", { name: START })).toBeTruthy();
});

it.each([
  ["extracting_audio", "استخراج صدا"],
  ["extracting_text", "استخراج متن"],
  ["transcribing", "تبدیل گفتار به متن"],
  ["generating_notes", "تولید جزوه"],
])("shows the %s progress stage", async (stage, label) => {
  vi.mocked(api.getJob).mockResolvedValue({ job: { ...job, status: "running", stage } });
  page("/app/media?job=job-media");
  await screen.findByText(label);
});

it("restores an active document_ingestion job too", async () => {
  vi.mocked(api.listJobs).mockResolvedValue({
    jobs: [{ ...job, job_type: "document_ingestion" }], limit: 25, offset: 0,
  });
  page();
  await screen.findByText("در صف پردازش");
  expect(screen.queryByLabelText(/فایل درس/)).toBeNull();
});

it("warns about image-only pages that no text was read from", async () => {
  vi.mocked(api.getJob).mockResolvedValue({ job: {
    ...job, job_type: "document_ingestion", status: "completed", stage: "completed",
    result_reference: {
      pack_id: 9,
      skipped_image_pages: {
        unit: "page", count: 3, pages: [2, 5, 9],
        message: "۳ صفحه فقط تصویر بود و متنی از آن خوانده نشد",
      },
      source_warnings: [
        { code: "skipped_image_pages", message: "۳ صفحه فقط تصویر بود و متنی از آن خوانده نشد" },
        { code: "legacy_media_omitted", message: "صدای ارائهٔ قدیمی خوانده نشد" },
      ],
    },
  } });
  vi.spyOn(api.media, "transcript").mockResolvedValue({ text: "متن سند" });
  vi.spyOn(api, "getPack").mockResolvedValue({ pack: { pack_id: 9, user_id: 1, title: "درس", source_type: "document", status: "ready", created_at: job.created_at, updated_at: job.updated_at }, question_count: 0, assets: [] });
  page("/app/media?job=job-media");
  const note = await screen.findByRole("note");
  expect(note.textContent).toContain("۳ صفحه فقط تصویر بود و متنی از آن خوانده نشد");
  expect(note.textContent).toContain("۲، ۵، ۹");
  expect(note.textContent).toContain("صدای ارائهٔ قدیمی خوانده نشد");
  // The image-only notice is shown once, not repeated from source_warnings.
  expect(note.textContent?.match(/فقط تصویر بود/g)).toHaveLength(1);
});

it("explains a legacy ppt with embedded sound", async () => {
  vi.mocked(api.media.commit).mockRejectedValueOnce(new ApiError("http", 400, "legacy_presentation_audio"));
  page();
  await choose("lecture.mp3");
  fireEvent.click(start());
  await screen.findByText(/قالب pptx ذخیره/);
});
