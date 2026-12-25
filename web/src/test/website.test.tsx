import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { WebApp } from "../app/WebApp";

function visit(path: string) {
  window.history.pushState({}, "", path);
  return render(<WebApp />);
}

function stubSession(authenticated = false) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: RequestInfo | URL) => {
      const target = String(url);
      if (target === "/api/v1/auth/session") {
        return Response.json({
          authenticated,
          user: authenticated
            ? {
                user_id: -1,
                email: "sara@example.com",
                display_name: "سارا",
                email_verified: true,
                admin: false,
              }
            : null,
          csrf_token: "token",
          session_expired: false,
        });
      }
      return Response.json({ error: "unmapped" }, { status: 404 });
    }),
  );
}

describe("standalone public website", () => {
  it("navigates from the homepage and points to real product areas", async () => {
    stubSession();
    const user = userEvent.setup();
    visit("/");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("جزوه‌ای");
    await user.click(screen.getByRole("link", { name: /دیدن امکانات/ }));
    expect(await screen.findByRole("heading", { level: 1, name: /ابزارهایی برای مطالعه/ })).toBeTruthy();
    expect(screen.getAllByText(/کتابخانهٔ مطالعاتی/).length).toBeGreaterThan(0);
  });

  it("uses English direction on the English homepage", async () => {
    stubSession();
    visit("/en");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("booklet");
    await waitFor(() => expect(document.documentElement.dir).toBe("ltr"));
    expect(document.documentElement.lang).toBe("en");
  });

  it("renders the real plans from the API on the pricing page", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL) => {
        const target = String(url);
        if (target === "/api/v1/auth/session") {
          return Response.json({
            authenticated: false,
            user: null,
            csrf_token: "token",
            session_expired: false,
          });
        }
        if (target === "/api/v1/plans") {
          return Response.json({
            plans: [
              { code: "pack_1000", credits: 1000, price: 49000, original_price: 59000, validity_days: null },
            ],
            tariffs: { booklet_credits: 100, question_credits: 5, export_credits: 0 },
          });
        }
        return Response.json({ error: "unmapped" }, { status: 404 });
      }),
    );
    visit("/pricing");
    expect(await screen.findByText("بستهٔ ۱٬۰۰۰ اعتباری")).toBeTruthy();
    expect(screen.getByText("۱٬۰۰۰ اعتبار")).toBeTruthy();
    expect(screen.getByText("بدون محدودیت زمانی")).toBeTruthy();
    expect(screen.queryByText(/روزه|انقضا/)).toBeNull();
    expect(screen.getByText(/ساخت هر کتابچه: ۱۰۰ اعتبار/)).toBeTruthy();
    expect(screen.queryByText(/ساعت/)).toBeNull();
    // Toman appears only at checkout in the wallet, never on the public page.
    expect(screen.queryByText(/تومان|مبلغ خرید/)).toBeNull();
    expect(document.body.textContent).not.toMatch(/تومان/);
  });

  it("sends anonymous visitors from /app to the web login", async () => {
    stubSession();
    visit("/app");
    expect(await screen.findByRole("heading", { name: "ورود به گاماس" })).toBeTruthy();
    expect(screen.queryByText(/هنوز در دسترس نیست/)).toBeNull();
  });

  it("renders real public blog data and navigates to its detail", async () => {
    const article = { slug: "study", title: "مطالعه بهتر", excerpt: "خلاصه", category: "یادگیری", tags: [], author_name: "نویسنده", published_at: "2025-01-01T00:00:00Z", reading_minutes: 2, body_text: "متن واقعی" };
    const fetcher = vi.fn(async (url: string) => {
      const target = String(url);
      if (target === "/api/v1/auth/session") {
        return { ok: true, status: 200, json: async () => ({ authenticated: false, user: null, csrf_token: "t", session_expired: false }) };
      }
      return {
        ok: true,
        status: 200,
        json: async () => (target.includes("/blog/study") ? { article } : { articles: [article], total: 1, offset: 0, limit: 9 }),
      };
    });
    vi.stubGlobal("fetch", fetcher);
    const user = userEvent.setup();
    visit("/blog");
    await screen.findByText("مطالعه بهتر");
    await user.click(screen.getByRole("link", { name: "مطالعه بهتر" }));
    expect(await screen.findByText("متن واقعی")).toBeTruthy();
    expect(fetcher).toHaveBeenCalledWith("/api/v1/blog/study", expect.any(Object));
  });

  it("shows a recoverable network error instead of fake blog content", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (String(url) === "/api/v1/auth/session") {
          return { ok: true, status: 200, json: async () => ({ authenticated: false, user: null, csrf_token: "t", session_expired: false }) };
        }
        throw new Error("offline");
      }),
    );
    visit("/blog");
    expect((await screen.findByRole("alert")).textContent).toContain("دریافت مقاله‌ها ممکن نشد");
    expect(screen.getByRole("button", { name: "تلاش دوباره" })).toBeTruthy();
  });
});
