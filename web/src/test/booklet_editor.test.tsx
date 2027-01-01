import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ToastProvider } from "../ui/ToastProvider";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { BookletEditor } from "../features/editor/BookletEditor";
import { api, ApiError, type BookletEditorResponse, type BookletJob } from "../services/api";

const editorData = (): BookletEditorResponse => ({
  pack: { pack_id: 9, title: "الگوریتم", status: "ready" },
  sections: [
    { section_id: 3, position: 0, heading: "مقدمه", body_md: "متن بخش\n\n- نکته", version: 1, updated_at: "now", tables: [] },
  ],
  questions: [
    {
      question_id: 11, pack_id: 9, section_id: 3, position: 0, qtype: "mcq", difficulty: "medium",
      stem: "الگوریتم چیست؟", options: ["الف", "ب", "ج", "د"], correct_index: 0, answer: "",
      explanation: "", origin: "generated", version: 1, updated_at: "now",
    },
    {
      question_id: 12, pack_id: 9, section_id: 3, position: 1, qtype: "short_answer", difficulty: "easy",
      stem: "پیچیدگی؟", options: [], correct_index: null, answer: "n log n",
      explanation: "", origin: "manual", version: 1, updated_at: "now",
    },
  ],
  limits: {
    question_types: ["mcq", "true_false", "short_answer", "essay", "fill_blank"],
    difficulties: ["easy", "medium", "hard"], max_per_type: 20, max_total: 40,
    max_questions_per_booklet: 500, max_source_chars: 48000, price_per_question_credits: 5,
  },
});

const job: BookletJob = {
  job_id: "job-q", job_type: "question_generation", status: "queued", stage: "queued",
  progress: 0, progress_message: "", attempts: 0, max_attempts: 3, created_at: "now", updated_at: "now",
  started_at: null, finished_at: null, error_code: null, safe_error_message: null,
  submission_id: 5, reserved_seconds: 75, reserved_credits: 13, billing_status: "reserved", can_retry: false, result_reference: null,
};

function mount() {
  return render(<MemoryRouter><ToastProvider><BookletEditor packId={9} /></ToastProvider></MemoryRouter>);
}

beforeEach(() => {
  vi.spyOn(api, "getBookletEditor").mockImplementation(async () => editorData());
});
afterEach(() => { vi.restoreAllMocks(); });

it("renders RTL sections with preview and autosaves edits with the base version", async () => {
  const save = vi.spyOn(api, "saveSection").mockResolvedValue({
    section: { ...editorData().sections[0], heading: "مقدمهٔ تازه", version: 2 },
  });
  mount();
  const heading = await screen.findByLabelText("عنوان بخش");
  expect(heading.getAttribute("dir")).toBe("auto");
  fireEvent.change(heading, { target: { value: "مقدمهٔ تازه" } });
  expect(screen.getAllByText("تغییرات ذخیره نشده").length).toBeGreaterThan(0);
  await waitFor(() => expect(save).toHaveBeenCalledTimes(1), { timeout: 3000 });
  expect(save.mock.calls[0][1]).toEqual({ section_id: 3, heading: "مقدمهٔ تازه", body_md: "متن بخش\n\n- نکته", version: 1, tables: [] });
  await screen.findByText("ذخیره شد");
  fireEvent.click(screen.getByRole("button", { name: "پیش‌نمایش" }));
  expect(screen.getByText("نکته").closest("li")).toBeTruthy();
});

it("reports a version conflict instead of overwriting and offers a reload", async () => {
  vi.spyOn(api, "saveSection").mockRejectedValue(new ApiError("http", 409, "version_conflict"));
  const load = vi.mocked(api.getBookletEditor);
  mount();
  fireEvent.change(await screen.findByLabelText("متن بخش"), { target: { value: "متن دیگر" } });
  const reload = await screen.findByRole("button", { name: "بارگذاری نسخهٔ تازه" }, { timeout: 3000 });
  expect(screen.getByText("این مورد در جای دیگری تغییر کرده است")).toBeTruthy();
  fireEvent.click(reload);
  await waitFor(() => expect(load.mock.calls.length).toBeGreaterThan(1));
});

it("edits the correct answer, reorders and deletes questions", async () => {
  const saveQuestion = vi.spyOn(api, "saveQuestion").mockResolvedValue({
    question: { ...editorData().questions[0], correct_index: 2, version: 2 },
  });
  const reorder = vi.spyOn(api, "reorderQuestions").mockResolvedValue({ questions: [] });
  const remove = vi.spyOn(api, "deleteQuestion").mockResolvedValue({ deleted: true });
  mount();
  fireEvent.click(await screen.findByLabelText("گزینهٔ درست 3"));
  await waitFor(() => expect(saveQuestion).toHaveBeenCalled(), { timeout: 3000 });
  expect(saveQuestion.mock.calls[0][2]).toMatchObject({ correct_index: 2, version: 1, qtype: "mcq" });
  fireEvent.click(screen.getAllByRole("button", { name: "پایین" })[0]);
  await waitFor(() => expect(reorder).toHaveBeenCalledWith(9, [12, 11]));
  fireEvent.click((await screen.findAllByRole("button", { name: "حذف" }))[1]);
  await waitFor(() => expect(remove).toHaveBeenCalledWith(9, 12));
});

it("submits a generation request and refreshes when the durable job completes", async () => {
  const generate = vi.spyOn(api, "generateQuestions").mockResolvedValue({ job, deduplicated: false, price_credits: 15 });
  vi.spyOn(api, "getJob").mockResolvedValue({
    job: { ...job, status: "completed", result_reference: { pack_id: 9, generated: 5, requested: 5 } },
  });
  mount();
  fireEvent.change(await screen.findByLabelText("تعداد درست/نادرست"), { target: { value: "2" } });
  fireEvent.click(screen.getByLabelText("دشوار"));
  fireEvent.click(screen.getByRole("button", { name: "ساخت سؤال" }));
  await waitFor(() => expect(generate).toHaveBeenCalled());
  const body = generate.mock.calls[0][1];
  expect(body).toMatchObject({
    counts: { mcq: 5, true_false: 2, short_answer: 0, essay: 0, fill_blank: 0 },
    difficulty: "hard", explanations: true, section_ids: [],
  });
  expect(body.idempotency_key).toMatch(/^gen-/);
  await screen.findByText("5 سؤال ساخته شد.", {}, { timeout: 4000 });
});

it("shows the Persian acceptance summary of a generation job", async () => {
  vi.spyOn(api, "generateQuestions").mockResolvedValue({ job, deduplicated: false, price_credits: 50 });
  const summary = "۸ سؤال پذیرفته شد، ۲ سؤال به دلیل نبود شاهد در متن رد شد";
  vi.spyOn(api, "getJob").mockResolvedValue({
    job: {
      ...job, status: "completed",
      result_reference: {
        pack_id: 9, generated: 8, requested: 10,
        quality: { accepted: 8, rejected: 2, rejected_by_reason: { evidence_not_in_source: 2 }, invalid_responses: 0, summary },
      },
    },
  });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "ساخت سؤال" }));
  await screen.findByText(`8 سؤال ساخته شد. (${summary})`, {}, { timeout: 4000 });
});

it("explains a generation job that accepted nothing", async () => {
  vi.spyOn(api, "generateQuestions").mockResolvedValue({ job, deduplicated: false, price_credits: 5 });
  const summary = "هیچ سؤالی پذیرفته نشد، ۳ سؤال به دلیل زبان غیرفارسی رد شد";
  vi.spyOn(api, "getJob").mockResolvedValue({
    job: {
      ...job, status: "failed", error_code: "question_quality",
      safe_error_message: "هیچ سؤال معتبری از متن جزوه ساخته نشد؛ هزینه‌ای کسر نشد.",
      result_reference: { quality: { accepted: 0, rejected: 3, rejected_by_reason: { not_persian: 3 }, invalid_responses: 0, summary } },
    },
  });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "ساخت سؤال" }));
  await screen.findByText(`هیچ سؤال معتبری از متن جزوه ساخته نشد؛ هزینه‌ای کسر نشد. (${summary})`, {}, { timeout: 4000 });
});

it("shows a clear state for a booklet that cannot be edited", async () => {
  vi.mocked(api.getBookletEditor).mockRejectedValue(new ApiError("http", 409, "booklet_not_editable"));
  mount();
  expect(await screen.findByText("این جزوه هنوز ساختار قابل ویرایش ندارد.")).toBeTruthy();
});
