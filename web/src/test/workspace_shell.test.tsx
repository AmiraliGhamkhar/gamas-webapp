import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { WorkspacePage } from "../pages/app/WorkspacePage";
import { api, type PackDetailResponse } from "../services/api";
import { ApiError } from "../services/apiClient";

const detail = (questionCount: number): PackDetailResponse => ({
  pack: {
    pack_id: 7, user_id: 1, title: "ساختمان داده", source_type: "text",
    status: "ready", created_at: "now", updated_at: "now",
  },
  assets: [],
  question_count: questionCount,
});

function mount(path = "/app/workspace/7") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/app/workspace/:packId" element={<WorkspacePage />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.spyOn(api, "getPack");
});

afterEach(() => {
  vi.restoreAllMocks();
});

it("shows the pack header and links to notes and questions", async () => {
  vi.mocked(api.getPack).mockResolvedValue(detail(3));
  mount();
  await screen.findByRole("heading", { name: "ساختمان داده" });
  expect(screen.getByRole("link", { name: "جزوه" }).getAttribute("href")).toBe("/app/booklets/7/edit");
  expect(screen.getByRole("link", { name: "سوال‌ها" }).getAttribute("href")).toBe("/app/review?pack=7");
});

it("disables the questions link when the pack has no questions", async () => {
  vi.mocked(api.getPack).mockResolvedValue(detail(0));
  mount();
  await screen.findByRole("heading", { name: "ساختمان داده" });
  expect(screen.queryByRole("link", { name: "سوال‌ها" })).toBeNull();
  expect(screen.getByText(/هنوز ساخته نشده/).getAttribute("aria-disabled")).toBe("true");
});

it("shows an error state with retry when the pack cannot be loaded", async () => {
  vi.mocked(api.getPack).mockRejectedValue(new ApiError("not_found", 404, "pack_not_found"));
  mount();
  await waitFor(() => expect(api.getPack).toHaveBeenCalledWith(7));
  await screen.findByRole("button", { name: "تلاش مجدد" });
});

it("rejects a non-numeric pack id without calling the API", () => {
  mount("/app/workspace/abc");
  expect(screen.getByText("جزوه یافت نشد.")).toBeTruthy();
  expect(api.getPack).not.toHaveBeenCalled();
});
