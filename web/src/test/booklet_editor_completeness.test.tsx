import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ToastProvider } from "../ui/ToastProvider";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BookletEditor } from "../features/editor/BookletEditor";
import { draftKey, readDraft, writeDraft } from "../features/editor/drafts";
import { addColumn, addRow, removeColumn, removeRow, tableProblem } from "../features/editor/tableModel";
import { CONFLICT_NOTICE, RESTORED_NOTICE } from "../features/editor/labels";
import { api, ApiError, type BookletEditorResponse, type BookletExportsResponse, type EditorSection } from "../services/api";
import { ApiClient } from "../services/apiClient";

const TABLE = { caption: "مقایسه", headers: ["روش", "پیچیدگی"], rows: [["ادغامی", "ان لگ ان"]] };

const section = (id: number, position: number, extra: Partial<EditorSection> = {}): EditorSection => ({
  section_id: id, position, heading: `بخش ${id}`, body_md: "متن", version: 1, updated_at: "now", tables: [], ...extra,
});

const editorData = (): BookletEditorResponse => ({
  pack: { pack_id: 9, title: "الگوریتم", status: "ready" },
  sections: [section(3, 0, { tables: [TABLE] }), section(4, 1)],
  questions: [],
  limits: {
    question_types: ["mcq", "true_false", "short_answer", "essay", "fill_blank"],
    difficulties: ["easy", "medium", "hard"], max_per_type: 20, max_total: 40,
    max_questions_per_booklet: 500, max_source_chars: 48000, price_per_question_credits: 5, max_sections: 200,
  },
});

const noExports: BookletExportsResponse = { exports: [], latest: null, keep: 5 };

function mount() {
  return render(<MemoryRouter><ToastProvider><BookletEditor packId={9} /></ToastProvider></MemoryRouter>);
}

const savedSection = (version: number) => ({ section: { ...editorData().sections[0], version } });

beforeEach(() => {
  window.sessionStorage.clear();
  vi.spyOn(api, "getBookletEditor").mockImplementation(async () => editorData());
  vi.spyOn(api, "listExports").mockResolvedValue(noExports);
});
afterEach(() => { vi.restoreAllMocks(); });

describe("autosave never loses edits", () => {
  it("flushes a pending edit with keepalive when the editor unmounts (route change)", async () => {
    const save = vi.spyOn(api, "saveSection").mockResolvedValue(savedSection(2));
    const view = mount();
    fireEvent.change((await screen.findAllByLabelText("عنوان بخش"))[0], { target: { value: "پیش از خروج" } });
    expect(readDraft<{ heading: string }>(draftKey(9, "section", 3))?.value.heading).toBe("پیش از خروج");
    view.unmount();
    expect(save).toHaveBeenCalledTimes(1);
    expect(save.mock.calls[0][1]).toMatchObject({ section_id: 3, heading: "پیش از خروج", version: 1 });
    expect(save.mock.calls[0][2]).toEqual({ keepalive: true });
  });

  it("flushes on visibilitychange (hidden) and on pagehide", async () => {
    const save = vi.spyOn(api, "saveSection").mockResolvedValue(savedSection(2));
    mount();
    const [first, second] = await screen.findAllByLabelText("متن بخش");
    fireEvent.change(first, { target: { value: "پنهان شد" } });
    const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
    visibility.mockRestore();
    expect(save).toHaveBeenCalledTimes(1);
    expect(save.mock.calls[0][2]).toEqual({ keepalive: true });
    await waitFor(() => expect(readDraft(draftKey(9, "section", 3))).toBeNull());

    fireEvent.change(second, { target: { value: "بسته شد" } });
    await act(async () => { window.dispatchEvent(new Event("pagehide")); });
    expect(save).toHaveBeenCalledTimes(2);
    expect(save.mock.calls[1][1]).toMatchObject({ section_id: 4, body_md: "بسته شد" });
    expect(save.mock.calls[1][2]).toEqual({ keepalive: true });
  });

  it("keeps the local draft on a 409 and offers reload or overwrite in Persian", async () => {
    const save = vi.spyOn(api, "saveSection")
      .mockRejectedValueOnce(new ApiError("http", 409, "version_conflict"))
      .mockResolvedValueOnce(savedSection(8));
    mount();
    fireEvent.change((await screen.findAllByLabelText("متن بخش"))[0], { target: { value: "نسخهٔ من" } });
    await screen.findByText(CONFLICT_NOTICE, {}, { timeout: 3000 });
    expect(readDraft<{ body: string }>(draftKey(9, "section", 3))?.value.body).toBe("نسخهٔ من");
    expect((screen.getAllByLabelText("متن بخش")[0] as HTMLTextAreaElement).value).toBe("نسخهٔ من");

    vi.mocked(api.getBookletEditor).mockResolvedValue({ ...editorData(), sections: [section(3, 0, { version: 7 }), section(4, 1)] });
    fireEvent.click(screen.getByRole("button", { name: "جایگزینی با نسخهٔ من" }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
    expect(save.mock.calls[1][1]).toMatchObject({ body_md: "نسخهٔ من", version: 7 });
    await waitFor(() => expect(readDraft(draftKey(9, "section", 3))).toBeNull());
  });

  it("reload after a conflict discards the local draft", async () => {
    vi.spyOn(api, "saveSection").mockRejectedValue(new ApiError("http", 409, "version_conflict"));
    mount();
    fireEvent.change((await screen.findAllByLabelText("متن بخش"))[0], { target: { value: "کنار گذاشته" } });
    fireEvent.click(await screen.findByRole("button", { name: "بارگذاری نسخهٔ تازه" }, { timeout: 3000 }));
    expect(readDraft(draftKey(9, "section", 3))).toBeNull();
    await waitFor(() => expect(vi.mocked(api.getBookletEditor).mock.calls.length).toBeGreaterThan(1));
  });

  it("restores a draft left by a closed tab and saves it", async () => {
    writeDraft(draftKey(9, "section", 4), 1, { heading: "بازیابی‌شده", body: "متن پیش‌نویس", tables: [] });
    const save = vi.spyOn(api, "saveSection").mockResolvedValue({ section: { ...section(4, 1), version: 2 } });
    mount();
    expect(await screen.findByDisplayValue("بازیابی‌شده")).toBeTruthy();
    expect(screen.getByText(RESTORED_NOTICE)).toBeTruthy();
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1), { timeout: 3000 });
    expect(save.mock.calls[0][1]).toMatchObject({ section_id: 4, heading: "بازیابی‌شده", body_md: "متن پیش‌نویس", version: 1 });
  });

  it("drops a draft that matches the server copy", async () => {
    writeDraft(draftKey(9, "section", 4), 1, { heading: "بخش 4", body: "متن", tables: [] });
    mount();
    await screen.findAllByLabelText("عنوان بخش");
    expect(screen.queryByText(RESTORED_NOTICE)).toBeNull();
  });
});

describe("sections and tables", () => {
  it("adds, moves and deletes sections after saving pending edits", async () => {
    const save = vi.spyOn(api, "saveSection").mockResolvedValue(savedSection(2));
    const create = vi.spyOn(api, "createSection").mockResolvedValue({ section: section(5, 2), sections: [] });
    const reorder = vi.spyOn(api, "reorderSections").mockResolvedValue({ sections: [] });
    const remove = vi.spyOn(api, "deleteSection").mockResolvedValue({ deleted: true, section_id: 4, detached_questions: 2 });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    mount();
    fireEvent.change((await screen.findAllByLabelText("عنوان بخش"))[0], { target: { value: "قبل از افزودن" } });
    fireEvent.click(screen.getByRole("button", { name: "افزودن بخش" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith(9, { heading: "بخش تازه", after_section_id: 4 }));
    expect(save).toHaveBeenCalledTimes(1);
    expect(save.mock.invocationCallOrder[0]).toBeLessThan(create.mock.invocationCallOrder[0]);

    fireEvent.click((await screen.findAllByRole("button", { name: "انتقال بخش به پایین" }))[0]);
    await waitFor(() => expect(reorder).toHaveBeenCalledWith(9, [4, 3]));
    fireEvent.click((await screen.findAllByRole("button", { name: "حذف بخش" }))[1]);
    await waitFor(() => expect(remove).toHaveBeenCalledWith(9, 4, 1));
    expect(await screen.findByText("2 سؤال از بخش حذف‌شده جدا و نگه داشته شد.")).toBeTruthy();
  });

  it("edits table cells and adds rows and columns through the section save", async () => {
    const save = vi.spyOn(api, "saveSection").mockResolvedValue(savedSection(2));
    mount();
    fireEvent.change(await screen.findByLabelText("جدول 1، ردیف 1، ستون 2"), { target: { value: "ان لگاریتم ان" } });
    fireEvent.click(screen.getByRole("button", { name: "افزودن ردیف" }));
    fireEvent.click(screen.getByRole("button", { name: "افزودن ستون" }));
    fireEvent.change(screen.getByLabelText("جدول 1، ردیف 2، ستون 3"), { target: { value: "تازه" } });
    await waitFor(() => expect(save).toHaveBeenCalled(), { timeout: 3000 });
    const tables = save.mock.calls[save.mock.calls.length - 1][1].tables!;
    expect(tables[0].headers).toEqual(["روش", "پیچیدگی", "ستون 3"]);
    expect(tables[0].rows).toEqual([["ادغامی", "ان لگاریتم ان", ""], ["", "", "تازه"]]);
  });

  it("does not save a table with an empty column title", async () => {
    const save = vi.spyOn(api, "saveSection").mockResolvedValue(savedSection(2));
    mount();
    fireEvent.change(await screen.findByLabelText("جدول 1، عنوان ستون 1"), { target: { value: " " } });
    expect(await screen.findByText("عنوان همهٔ ستون‌ها لازم است.")).toBeTruthy();
    await new Promise((resolve) => setTimeout(resolve, 1500));
    expect(save).not.toHaveBeenCalled();
  });

  it("table helpers keep rows rectangular and refuse to remove the last row or column", () => {
    const wide = addColumn(addRow(TABLE));
    expect(wide.rows.every((row) => row.length === wide.headers.length)).toBe(true);
    expect(removeColumn(removeColumn(wide, 2), 1).headers).toEqual(["روش"]);
    expect(removeColumn({ ...TABLE, headers: ["a"], rows: [["1"]] }, 0).headers).toEqual(["a"]);
    expect(removeRow(TABLE, 0).rows).toHaveLength(1);
    expect(tableProblem({ ...TABLE, headers: Array(13).fill("h"), rows: [Array(13).fill("x")] })).toBe("اندازهٔ جدول از سقف مجاز بیشتر است.");
  });
});

describe("versioned exports", () => {
  it("downloads the latest export and lists older versions", async () => {
    const files = (no: number) => [
      { export_id: no * 10, format: "pdf" as const, filename: `x - ویرایش ${no}.pdf`, content_type: "application/pdf", byte_size: 2048, sha256: "a" },
      { export_id: no * 10 + 1, format: "docx" as const, filename: `x - ویرایش ${no}.docx`, content_type: "application/zip", byte_size: 4096, sha256: "b" },
    ];
    const latest = { export_no: 3, job_id: "j3", created_at: "now", files: files(3) };
    vi.mocked(api.listExports).mockResolvedValue({ exports: [latest, { export_no: 2, job_id: "j2", created_at: "now", files: files(2) }], latest, keep: 5 });
    const download = vi.spyOn(api, "downloadExport").mockResolvedValue({ blob: new Blob(["x"]), filename: "x - ویرایش 3.docx" });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    const createUrl = vi.fn(() => "blob:x");
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() }));
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "دانلود Word آخرین نسخه" }));
    await waitFor(() => expect(download).toHaveBeenCalledWith(9, 31));
    expect(screen.getByText("آخرین نسخه (ویرایش 3)")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^PDF ویرایش 2/ }));
    await waitFor(() => expect(download).toHaveBeenCalledWith(9, 20));
  });
});

describe("keepalive transport", () => {
  it("sends keepalive writes with cookies and the CSRF header", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    const client = new ApiClient();
    client.setCsrfToken("tok");
    await client.json("/api/v1/booklets/9/sections/3", { method: "PUT", body: { x: 1 }, keepalive: true });
    const options = fetcher.mock.calls[0][1];
    expect(options).toMatchObject({ keepalive: true, credentials: "include", method: "PUT" });
    expect(options.headers.get("X-CSRF-Token")).toBe("tok");
  });
});
