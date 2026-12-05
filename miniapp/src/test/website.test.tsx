import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { WebApp } from "../app/WebApp";

function visit(path: string) {
  window.history.pushState({}, "", path);
  return render(<WebApp />);
}

describe("standalone public website", () => {
  it("navigates from the homepage and marks unfinished features honestly", async () => {
    const user = userEvent.setup();
    visit("/");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("یادگیری عمیق‌تر");
    await user.click(screen.getByRole("link", { name: /آشنایی با امکانات/ }));
    expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("ابزارهایی برای مطالعه");
    expect(screen.getAllByText(/هنوز در دسترس نیست/).length).toBeGreaterThan(0);
  });

  it("uses English direction on the English homepage", async () => {
    visit("/en");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("lasting knowledge");
    await waitFor(() => expect(document.documentElement.dir).toBe("ltr"));
    expect(document.documentElement.lang).toBe("en");
  });

  it("fails closed for app and admin without calling private APIs", () => {
    const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
    visit("/admin/users");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("مدیریت");
    expect(screen.getByText(/هنوز در دسترس نیست/)).toBeTruthy();
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("renders real public blog data and navigates to its detail", async () => {
    const article = { slug: "study", title: "مطالعه بهتر", excerpt: "خلاصه", category: "یادگیری", tags: [], author_name: "نویسنده", published_at: "2025-01-01T00:00:00Z", reading_minutes: 2, body_text: "متن واقعی" };
    const fetcher = vi.fn(async (url: string) => ({ ok: true, json: async () => url.includes("/blog/study") ? { article } : { articles: [article], total: 1, offset: 0, limit: 9 } }));
    vi.stubGlobal("fetch", fetcher);
    const user = userEvent.setup();
    visit("/blog");
    await screen.findByText("مطالعه بهتر");
    await user.click(screen.getByRole("link", { name: "مطالعه بهتر" }));
    expect(await screen.findByText("متن واقعی")).toBeTruthy();
    expect(fetcher).toHaveBeenCalledWith("/api/v1/blog/study", expect.any(Object));
  });

  it("shows a recoverable network error instead of fake blog content", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    visit("/blog");
    expect((await screen.findByRole("alert")).textContent).toContain("دریافت مقاله‌ها ممکن نشد");
    expect(screen.getByRole("button", { name: "تلاش دوباره" })).toBeTruthy();
  });
});
