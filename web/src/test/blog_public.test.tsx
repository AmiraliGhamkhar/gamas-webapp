import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { WebApp } from "../app/WebApp";

/**
 * The public journal only ever receives published articles from the server;
 * this suite proves the rendering side: Markdown bodies go through the safe
 * renderer, legacy plain bodies stay verbatim, filters reach the API, and an
 * invalid slug degrades to an honest not-found instead of a broken page.
 */

function visit(path: string) {
  window.history.pushState({}, "", path);
  return render(<WebApp />);
}

const SESSION = {
  ok: true,
  status: 200,
  json: async () => ({
    authenticated: false,
    user: null,
    csrf_token: "t",
    session_expired: false,
  }),
};

function markdownArticle() {
  return {
    slug: "markdown-piece",
    title: "مقالهٔ نمونه",
    excerpt: "خلاصه",
    category: "مطالعه",
    tags: ["یادگیری"],
    author_name: "نویسنده",
    published_at: "2025-01-01T00:00:00Z",
    reading_minutes: 3,
    cover_url: "/covers/markdown.jpg",
    seo_title: "سئوی مقاله",
    seo_description: "توضیح متا برای موتورهای جست‌وجو",
    updated_at: "2025-01-02T00:00:00Z",
    body_format: "markdown",
    body_text: [
      "## زیرعنوان مقاله",
      "",
      "پاراگراف با **تاکید** و [پیوند](https://example.com).",
      "",
      "- نکتهٔ اول",
      "- نکتهٔ دوم",
      "",
      "<script>alert('xss')</script>",
    ].join("\n"),
  };
}

describe("public blog rendering", () => {
  it("renders a markdown article through the safe renderer", async () => {
    const article = markdownArticle();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL) => {
        const target = String(url);
        if (target === "/api/v1/auth/session") return SESSION;
        if (target.includes("/blog/markdown-piece")) {
          return { ok: true, status: 200, json: async () => ({ article }) };
        }
        if (target.startsWith("/api/v1/blog/taxonomy")) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              categories: [{ name: "مطالعه", count: 1 }],
              tags: [{ name: "یادگیری", count: 1 }],
            }),
          };
        }
        return { ok: true, status: 200, json: async () => ({ articles: [article], total: 1, limit: 9, offset: 0 }) };
      }),
    );
    visit("/blog/markdown-piece");
    expect(await screen.findByRole("heading", { level: 2 })).toBeTruthy();
    expect(screen.getByText("نکتهٔ اول")).toBeTruthy();
    // Raw script text is displayed, never executed.
    expect(screen.getByText("<script>alert('xss')</script>")).toBeTruthy();
    expect(document.querySelector("script")).toBeNull();
    // SEO metadata is applied for the article.
    await waitFor(() => expect(document.title).toContain("سئوی مقاله"));
    const description = document.querySelector('meta[name="description"]');
    expect(description?.getAttribute("content")).toBe("توضیح متا برای موتورهای جست‌وجو");
  });

  it("keeps legacy plain articles as verbatim text", async () => {
    const article = {
      slug: "plain-piece",
      title: "مقالهٔ قدیمی",
      excerpt: "خلاصه",
      category: "",
      tags: [],
      author_name: "نویسنده",
      published_at: "2024-01-01T00:00:00Z",
      reading_minutes: 1,
      cover_url: null,
      seo_title: "",
      seo_description: "",
      updated_at: "2024-01-01T00:00:00Z",
      body_text: "متن سادهٔ بدون قالب.",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL) => {
        const target = String(url);
        if (target === "/api/v1/auth/session") return SESSION;
        if (target.includes("/blog/plain-piece")) {
          return { ok: true, status: 200, json: async () => ({ article }) };
        }
        return { ok: true, status: 200, json: async () => ({ articles: [], total: 0, limit: 9, offset: 0 }) };
      }),
    );
    visit("/blog/plain-piece");
    expect(await screen.findByText("متن سادهٔ بدون قالب.")).toBeTruthy();
  });

  it("sends category and tag filters to the API", async () => {
    const fetcher = vi.fn(async (url: RequestInfo | URL) => {
      const target = String(url);
      if (target === "/api/v1/auth/session") return SESSION;
      if (target.startsWith("/api/v1/blog/taxonomy")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            categories: [{ name: "مطالعه", count: 2 }],
            tags: [{ name: "یادگیری", count: 2 }],
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({ articles: [], total: 0, limit: 9, offset: 0 }) };
    });
    vi.stubGlobal("fetch", fetcher);
    const user = userEvent.setup();
    visit("/blog");
    await screen.findByText("مطالعه (۲)");
    await user.click(screen.getByText("مطالعه (۲)"));
    await waitFor(() =>
      expect(
        fetcher.mock.calls.some(([target]) =>
          String(target).includes("category=%D9%85%D8%B7%D8%A7%D9%84%D8%B9%D9%87"),
        ),
      ).toBe(true),
    );
    await user.click(screen.getByText("#یادگیری (۲)"));
    await waitFor(() =>
      expect(
        fetcher.mock.calls.some(([target]) =>
          String(target).includes("tag="),
        ),
      ).toBe(true),
    );
  });

  it("shows an honest not-found for an invalid slug", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL) => {
        const target = String(url);
        if (target === "/api/v1/auth/session") return SESSION;
        return { ok: false, status: 404, json: async () => ({ error: "not_found" }) };
      }),
    );
    visit("/blog/does-not-exist");
    expect(await screen.findByText("این مقاله پیدا نشد.")).toBeTruthy();
  });
});
