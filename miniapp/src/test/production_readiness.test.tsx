import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { Markdown } from "../lib/markdown";
import { describeError } from "../lib/useAsync";
import { ApiError, api } from "../services/api";
import { openExternal } from "../lib/share";
import { navigateToPaymentGateway } from "../lib/navigation";
import { RecoveryPage } from "../pages/auth/AuthPages";
import { AdminBlogEditorPage } from "../pages/admin/AdminBlogEditorPage";
import { AuthProvider } from "../auth/AuthContext";
import { LibraryTab } from "../features/library/LibraryTab";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("PROMPT 12 production readiness frontend regressions", () => {
  it("parses markdown links/images with parentheses in labels and blocks mailto images", () => {
    const { container } = render(
      <Markdown
        source={
          "لینک [درس فیزیک (بخش اول)](https://example.com/p1) و ![تصویر (۱)](https://example.com/img.png) و ![ایمیل](mailto:a@example.com)"
        }
      />,
    );
    const link = container.querySelector("a");
    expect(link?.getAttribute("href")).toBe("https://example.com/p1");
    expect(link?.textContent).toBe("درس فیزیک (بخش اول)");
    const imgs = container.querySelectorAll("img");
    expect(imgs).toHaveLength(1);
    expect(imgs[0]?.getAttribute("src")).toBe("https://example.com/img.png");
    expect(imgs[0]?.getAttribute("alt")).toBe("تصویر (۱)");
  });

  it("blocks javascript: URLs in openExternal and navigateToPaymentGateway", () => {
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    openExternal("javascript:alert(1)");
    expect(clickSpy).not.toHaveBeenCalled();
    openExternal("https://example.com/docs");
    expect(clickSpy).toHaveBeenCalledTimes(1);

    const assignSpy = vi.fn();
    const originalLocation = window.location;
    Object.defineProperty(window, "location", {
      value: { ...originalLocation, origin: "https://gamas.test", assign: assignSpy },
      configurable: true,
    });
    try {
      navigateToPaymentGateway("javascript:alert(1)");
      expect(assignSpy).not.toHaveBeenCalled();
      navigateToPaymentGateway("https://gateway.zibal.ir/start/123");
      expect(assignSpy).toHaveBeenCalledWith("https://gateway.zibal.ir/start/123");
    } finally {
      Object.defineProperty(window, "location", { value: originalLocation, configurable: true });
    }
  });

  it("translates user_banned error code to Persian", () => {
    const msg = describeError(new ApiError("http", 403, "user_banned"));
    expect(msg).toContain("محدود");
  });

  it("keeps RecoveryPage on email step when requestRecovery fails", async () => {
    vi.spyOn(api.auth, "session").mockResolvedValue({
      authenticated: false,
      user: null,
      csrf_token: "tok",
      session_expired: false,
    });
    vi.spyOn(api.auth, "requestRecovery").mockRejectedValue(
      new ApiError("http", 503, "delivery_unavailable"),
    );

    render(
      <MemoryRouter initialEntries={["/auth/recovery"]}>
        <AuthProvider>
          <RecoveryPage />
        </AuthProvider>
      </MemoryRouter>,
    );

    const input = await screen.findByLabelText("ایمیل");
    fireEvent.change(input, { target: { value: "user@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: /ارسال کد/ }));

    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.queryByLabelText("کد بازیابی")).toBeNull();
  });

  it("displays status 'ready' as آماده and uses web-neutral failure wording in LibraryTab", async () => {
    vi.spyOn(api, "listPacks").mockResolvedValue({
      packs: [
        {
          pack_id: 1,
          user_id: 1,
          title: "بسته آماده",
          source_type: "text_booklet",
          status: "ready",
          created_at: "2026-12-01T10:00:00Z",
          updated_at: "2026-12-01T10:05:00Z",
          asset_count: 2,
        },
        {
          pack_id: 2,
          user_id: 1,
          title: "بسته ناموفق",
          source_type: "text_booklet",
          status: "failed",
          created_at: "2026-12-01T10:00:00Z",
          updated_at: "2026-12-01T10:05:00Z",
          asset_count: 0,
        },
      ],
      total: 2,
      limit: 30,
      offset: 0,
    });
    vi.spyOn(api, "getPack").mockResolvedValue({
      pack: {
        pack_id: 2,
        user_id: 1,
        title: "بسته ناموفق",
        source_type: "text_booklet",
        status: "failed",
        created_at: "2026-12-01T10:00:00Z",
        updated_at: "2026-12-01T10:05:00Z",
        asset_count: 0,
      },
      assets: [],
      question_count: 0,
    });

    render(
      <MemoryRouter>
        <LibraryTab onOpenReview={() => {}} />
      </MemoryRouter>,
    );

    expect(await screen.findByText("آماده")).toBeTruthy();
    fireEvent.click(await screen.findByText("بسته ناموفق"));
    await waitFor(() => {
      expect(screen.getByText(/پردازش این بسته کامل نشد/)).toBeTruthy();
    });
    expect(screen.queryByText(/در ربات بفرستید/)).toBeNull();
  });

  it("does not show deleted note when delete confirm is cancelled in AdminBlogEditorPage", async () => {
    const existingArticle = {
      article_id: 7,
      title: "مقاله آزمایشی",
      slug: "مقاله-آزمایشی",
      excerpt: "خلاصه",
      body_text: "متن",
      body_format: "markdown" as const,
      status: "draft" as const,
      category: "آموزش",
      tags: [],
      cover_url: null,
      seo_title: "",
      seo_description: "",
      author_user_id: 1,
      author_name: "مدیر",
      published_at: null,
      created_at: "2026-12-01T00:00:00Z",
      updated_at: "2026-12-01T00:00:00Z",
      reading_minutes: 1,
    };
    vi.spyOn(api.admin, "blogGet").mockResolvedValue({ article: existingArticle });
    const delSpy = vi.spyOn(api.admin, "blogDelete").mockResolvedValue({ deleted: true });
    vi.spyOn(window, "confirm").mockReturnValue(false);

    render(
      <MemoryRouter initialEntries={["/admin/blog/7"]}>
        <Routes>
          <Route path="/admin/blog/:id" element={<AdminBlogEditorPage />} />
        </Routes>
      </MemoryRouter>,
    );

    const delBtn = await screen.findByRole("button", { name: "حذف" });
    fireEvent.click(delBtn);
    expect(delSpy).not.toHaveBeenCalled();
    expect(screen.queryByText("حذف شد.")).toBeNull();
  });
});
