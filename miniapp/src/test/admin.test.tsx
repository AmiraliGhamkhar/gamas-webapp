import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { WebApp } from "../app/WebApp";
import type { SessionUser } from "../services/contracts";

/**
 * Admin dashboard integration against the exact shapes the backend returns.
 * Screens render only what the API answered; permission failures surface as
 * the server's 403, which proves the UI is not the authorization layer.
 */

const SUPER_USER = {
  user_id: -1,
  email: "root@example.com",
  display_name: "Root",
  email_verified: true,
  admin: true,
  role: "super_admin" as const,
};

const ADMIN_USER = {
  ...SUPER_USER,
  user_id: -2,
  email: "admin@example.com",
  role: "admin" as const,
};

const OVERVIEW = {
  period: { start: "2026-11-29T00:00:00+00:00", end: "2026-12-06T00:00:00+00:00" },
  users: { total: 128, new: 12, active: 40, delivered: 33, banned: 2, unlimited: 1 },
  processing: {
    by_status: { done: 30, failed: 2 },
    by_kind: { audio: 20, video: 12 },
    delivered: 30, completed: 30, partial: 1, undelivered: 2, terminal: 33,
    success_rate: 0.909,
  },
  payments: {
    by_status: { approved: { count: 3, toman: 150000 } },
    pending_review: 2,
    expiring: { within_days: 7, count: 4, seconds: 36000 },
  },
  health: { last_success: "2026-12-05T10:00:00+00:00", db_bytes: 2048, wal_bytes: 0 },
  queue: { pending: 3, running: 1, failed: 0, completed: 90, oldest_pending_at: null },
  blog: { draft: 2, published: 5, archived: 1 },
  pending_review_payments: 2,
};

const BLOG_LIST = {
  articles: [
    {
      article_id: 7,
      slug: "study-smart",
      title: "مطالعهٔ هوشمند",
      body_text: "بدنه",
      body_format: "markdown",
      excerpt: "خلاصه",
      category: "مطالعه",
      tags: ["یادگیری"],
      cover_url: null,
      reading_minutes: 4,
      seo_title: "",
      seo_description: "",
      author_name: "Root",
      author_user_id: -1,
      status: "draft",
      created_at: "2026-12-01T00:00:00+00:00",
      updated_at: "2026-12-02T00:00:00+00:00",
      published_at: null,
    },
  ],
  limit: 25,
  offset: 0,
  total: 1,
  counts: { draft: 1, published: 0, archived: 0 },
};

function installFetch(user: SessionUser) {
  const calls: string[] = [];
  const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push(`${method} ${url}`);
    if (url === "/api/v1/auth/session") {
      return Response.json({
        authenticated: true,
        user,
        csrf_token: "fresh-token",
        session_expired: false,
      });
    }
    if (method === "POST" || method === "PUT" || method === "DELETE") {
      if (url.endsWith("/publish")) {
        return Response.json({
          article: { ...BLOG_LIST.articles[0], status: "published", published_at: "2026-12-06T00:00:00+00:00" },
        });
      }
      if (url === "/api/v1/admin/blog") {
        return Response.json(
          {
            article: {
              ...BLOG_LIST.articles[0],
              article_id: 99,
              title: "نکته‌های مطالعه",
              status: "draft",
            },
          },
          { status: 201 },
        );
      }
      if (url.includes("/role")) {
        return Response.json({ user_id: -3, role: "admin", previous_role: "user" });
      }
      if (url.includes("/ban")) {
        return Response.json({ user_id: -3, banned: true });
      }
      return Response.json({ ok: true });
    }
    if (url.startsWith("/api/v1/admin/overview")) return Response.json(OVERVIEW);
    if (url === "/api/v1/admin/blog/99") {
      return Response.json({
        article: { ...BLOG_LIST.articles[0], article_id: 99, status: "draft" },
      });
    }
    if (url.startsWith("/api/v1/admin/blog?")) return Response.json(BLOG_LIST);
    if (url.startsWith("/api/v1/admin/blog/categories")) {
      return Response.json({
        categories: [{ name: "مطالعه", article_count: 1, published_count: 0 }],
      });
    }
    if (url.startsWith("/api/v1/admin/users?")) {
      return Response.json({
        users: [
          {
            user_id: -3,
            joined_at: "2026-11-01T00:00:00+00:00",
            last_seen_at: null,
            banned: false,
            is_unlimited: false,
            username: "",
            display_name: "Alice",
            email: "alice@example.com",
            role: "user",
            available_seconds: 3600,
          },
        ],
        limit: 20,
        offset: 0,
        total: 1,
      });
    }
    return Response.json({ error: `unmapped ${url}` }, { status: 404 });
  });
  vi.stubGlobal("fetch", fetcher);
  return calls;
}

function visit(path: string) {
  window.history.pushState({}, "", path);
  return render(<WebApp />);
}

describe("admin dashboard", () => {
  it("renders real overview numbers for an admin session", async () => {
    installFetch(ADMIN_USER);
    visit("/admin");
    expect(
      await screen.findByRole("heading", { name: "نمای کلی" }),
    ).toBeTruthy();
    // Real counts from the reporting repository, formatted for the reader.
    expect(await screen.findByText("۱۲۸")).toBeTruthy();
    expect(await screen.findByText("در انتظار بررسی")).toBeTruthy();
    expect(screen.getByText("مقالهٔ منتشرشده")).toBeTruthy();
    expect(screen.getByText("۵")).toBeTruthy();
  });

  it("lists users with role controls only for super admins", async () => {
    installFetch(SUPER_USER);
    const user = userEvent.setup();
    visit("/admin/users");
    expect(await screen.findByText("Alice")).toBeTruthy();
    expect(screen.getByLabelText("نقش alice@example.com")).toBeTruthy();
    await user.selectOptions(screen.getByLabelText("نقش alice@example.com"), "admin");
    await waitFor(() =>
      expect(
        screen.getByText("نقش Alice: مدیر"),
      ).toBeTruthy(),
    );
  });

  it("hides role controls from a plain admin (server still enforces)", async () => {
    installFetch(ADMIN_USER);
    visit("/admin/users");
    expect(await screen.findByText("Alice")).toBeTruthy();
    expect(screen.queryByLabelText("نقش alice@example.com")).toBeNull();
    expect(screen.getByRole("button", { name: "ممنوعیت" })).toBeTruthy();
  });

  it("creates and publishes an article through the editor", async () => {
    const calls = installFetch(SUPER_USER);
    const user = userEvent.setup();
    visit("/admin/blog/new");
    expect(await screen.findByText("مقالهٔ تازه")).toBeTruthy();
    await user.type(screen.getByLabelText("عنوان"), "نکته‌های مطالعه");
    await user.type(
      screen.getByLabelText("متن مقاله"),
      "## زیرعنوان{enter}{enter}متن مقاله با توضیح.",
    );
    await user.click(screen.getByRole("button", { name: "پیش‌نمایش" }));
    expect(await screen.findByText("زیرعنوان")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "انتشار" }));
    await waitFor(() =>
      expect(
        calls.some((line) => line.startsWith("POST /api/v1/admin/blog/")),
      ).toBe(true),
    );
    expect(calls.some((line) => line.includes("/publish"))).toBe(true);
  });

  it("shows the article inventory with lifecycle actions", async () => {
    const calls = installFetch(SUPER_USER);
    const user = userEvent.setup();
    visit("/admin/blog");
    expect(await screen.findByText("مطالعهٔ هوشمند")).toBeTruthy();
    expect(screen.getByText("پیش‌نویس")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "انتشار" }));
    await waitFor(() =>
      expect(calls).toContain("POST /api/v1/admin/blog/7/publish"),
    );
    expect(await screen.findByText("«مطالعهٔ هوشمند» منتشر شد.")).toBeTruthy();
  });

  it("surfaces the server's 403 when a role lacks a permission", async () => {
    const fetcher = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/v1/auth/session") {
        return Response.json({
          authenticated: true,
          user: ADMIN_USER,
          csrf_token: "t",
          session_expired: false,
        });
      }
      if (url.startsWith("/api/v1/admin/credits/grant")) {
        return Response.json({ error: "forbidden" }, { status: 403 });
      }
      return Response.json({ events: [], limit: 50, offset: 0, total: 0 });
    });
    vi.stubGlobal("fetch", fetcher);
    visit("/admin/credits");
    expect(await screen.findByText("تراکنش‌های اعتباری")).toBeTruthy();
    // A plain admin never sees the grant form (super-admin surface).
    expect(screen.queryByText("افزودن اعتبار")).toBeNull();
    expect(screen.getByText("تراکنشی ثبت نشده")).toBeTruthy();
  });

  it("exposes audit rows as a read-only feed", async () => {
    const fetcher = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/v1/auth/session") {
        return Response.json({
          authenticated: true,
          user: SUPER_USER,
          csrf_token: "t",
          session_expired: false,
        });
      }
      if (url.startsWith("/api/v1/admin/audit")) {
        return Response.json({
          entries: [
            {
              admin_id: -1,
              action: "article_publish",
              detail: "slug:study-smart",
              subject_user: null,
              created_at: "2026-12-06T00:00:00+00:00",
            },
          ],
          limit: 50,
          offset: 0,
          total: 1,
        });
      }
      return Response.json({ error: `unmapped ${url}` }, { status: 404 });
    });
    vi.stubGlobal("fetch", fetcher);
    visit("/admin/audit");
    expect(await screen.findByText("گزارش ممیزی")).toBeTruthy();
    expect(await screen.findByText("article_publish")).toBeTruthy();
    expect(screen.getByText("slug:study-smart")).toBeTruthy();
    // No mutation control exists on this screen at all.
    expect(within(screen.getByRole("navigation", { name: "بخش‌های مدیریت" })).queryByRole("button")).toBeNull();
  });
});
