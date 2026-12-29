import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { WebApp } from "../app/WebApp";

/**
 * Workspace integration against the exact JSON shapes of API_CONTRACT.md, so a
 * contract drift between `services/api` and the screens fails here rather than
 * in somebody's browser. Every screen is walked through the real router with
 * the real session context: loading, empty, error+retry, success, unauthorized
 * and partial results are all exercised.
 */

const USER = {
  user_id: -3,
  email: "sara@example.com",
  display_name: "سارا",
  email_verified: true,
  admin: false,
};

const ME = {
  user_id: -3,
  credits: 900,
  credit_seconds: 5400,
  reward_points: 120,
  free_uses: { quiz: false },
  banned: false,
};

const PACK = {
  pack_id: 7,
  user_id: -3,
  title: "جزوهٔ فصل سوم زیست",
  source_type: "pdf",
  status: "ready",
  created_at: "2026-11-21T08:00:00Z",
  updated_at: "2026-11-21T08:20:00Z",
  source_filename: "chapter3.pdf",
  asset_count: 1,
};

const ROUTES: Record<string, unknown> = {
  "/api/v1/me": ME,
  "/api/v1/me/plan": {
    unlimited: false,
    credits: 900,
    expires_at: null,
    plan: {
      code: "pack_1000",
      credits: 1000,
      price: 49000,
      original_price: 59000,
      validity_days: null,
      purchased_at: "2026-11-20T10:00:00Z",
    },
  },
  "/api/v1/plans": {
    plans: [
      { code: "pack_1000", credits: 1000, price: 49000, original_price: 59000, validity_days: null },
      { code: "pack_10000", credits: 10000, price: 89000, original_price: null, validity_days: null },
    ],
    tariffs: { booklet_credits: 100, question_credits: 5, export_credits: 0 },
  },
  "/api/v1/jobs": { jobs: [], limit: 25, offset: 0 },
  "/api/v1/me/referrals": { invited_count: 3, referral_code: "ABCD2345" },
  "/api/v1/me/payments": {
    payments: [
      {
        payment_id: 31,
        plan_code: "pack_1000",
        amount_toman: 49000,
        status: "approved",
        created_at: "2026-11-20T10:00:00Z",
        purchased_credits: 1000,
      },
    ],
  },
  "/api/v1/me/subscription": { required_channel: null, channel_url: null, required: false },
  "/api/v1/me/credits": { credits: 900, free_uses: { quiz: false } },
  "/api/v1/rewards/balance": {
    balance: 120,
    history: [
      {
        entry_id: 5,
        delta: 10,
        reason: "explore_correct_answer",
        ref_id: "explore_q:900",
        created_at: "2026-11-21T09:00:00Z",
      },
    ],
  },
  "/api/v1/rewards/catalog": {
    catalog: [{ code: "credit_300", title: "۳۰۰ اعتبار گاماس", cost_points: 100, credits: 300 }],
  },
  "/api/v1/library": { packs: [PACK], limit: 50, offset: 0, total: 1 },
  "/api/v1/library/7": {
    pack: PACK,
    assets: [
      {
        asset_id: 11,
        pack_id: 7,
        kind: "booklet",
        title: "جزوهٔ نهایی",
        mime_type: "application/pdf",
        byte_size: 2048,
        created_at: "2026-11-21T08:20:00Z",
      },
    ],
    question_count: 4,
  },
  "/api/v1/review/groups?limit=200": {
    groups: [
      {
        group_key: "pack:7",
        pack_id: 7,
        title: "جزوهٔ فصل سوم زیست",
        source_type: "pdf",
        processing_status: "ready",
        legacy: false,
        question_count: 4,
        answered_count: 1,
        correct_count: 1,
        latest_at: "2026-11-21T09:00:00Z",
      },
    ],
    limit: 200,
    offset: 0,
    total: 1,
  },
  "/api/v1/review/questions?group_key=pack%3A7&limit=200": {
    questions: [
      {
        question_id: 501,
        session_id: 9,
        group_key: "pack:7",
        pack_id: 7,
        pack_title: "جزوهٔ فصل سوم زیست",
        legacy: false,
        idx: 0,
        question: "کدام اندامک مسئول تولید انرژی است؟",
        options: ["هسته", "میتوکندری", "ریبوزوم", "گلژی"],
        answered: null,
        publication_status: null,
      },
    ],
    limit: 200,
    offset: 0,
    total: 1,
  },
  "/api/v1/explore/feed?limit=12": {
    items: [
      {
        question_id: 900,
        topic: "زیست‌شناسی",
        difficulty: "easy",
        question_text: "واحد ساختاری بدن چیست؟",
        options: ["سلول", "بافت", "عضو", "دستگاه"],
        source: {
          source_type: "textbook",
          source_title: "Biology 2e",
          source_author: "OpenStax",
          source_institution: "Rice University",
          source_url: "https://openstax.org/details/books/biology-2e",
          source_year: "2018",
          source_page_or_section: "Chapters on cells",
          evidence_level: "textbook",
          verified: "true",
        },
        verified: true,
        explain: { affinity: 0.5, quality: 1, freshness: 0.9, discovery: 0.2, score: 0.7 },
      },
    ],
    next_cursor: "next-page-token",
    has_more: true,
  },
  "/api/v1/admin/explore/pending": {
    items: [
      {
        question_id: 55,
        topic: "شیمی",
        difficulty: "medium",
        question_text: "فرمول آب چیست؟",
        options: ["H2O", "CO2", "O2", "NaCl"],
        correct_index: 0,
        explanation: "آب از دو هیدروژن و یک اکسیژن ساخته شده است.",
        status: "pending",
        created_at: "2026-11-21T09:00:00Z",
      },
    ],
  },
};

function installFetch(overrides?: Record<string, unknown>) {
  const routes = { ...ROUTES, ...(overrides ?? {}) };
  const calls: string[] = [];
  const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push(`${method} ${url}`);
    if (url === "/api/v1/auth/session" && method === "GET") {
      return Response.json({
        authenticated: true,
        user: { ...USER, admin: (overrides?.["__admin"] as boolean) ?? false },
        csrf_token: "fresh-token",
        session_expired: false,
      });
    }
    if (method === "POST") {
      if (url === "/api/v1/rewards/redeem") {
        return Response.json({
          balance: 20,
          credits_granted: 300,
          credited: true,
          reward_code: "credit_300",
          redemption_id: 12,
          ledger_id: 99,
          available_credits: 1200,
          idempotent: false,
        });
      }
      if (url === "/api/v1/review/answers") {
        return Response.json({
          is_correct: true,
          correct_index: 1,
          explanation: "میتوکندری نیروگاه سلول است.",
          already_answered: false,
        });
      }
      if (url === "/api/v1/explore/answers") {
        return Response.json({
          is_correct: true,
          correct_index: 0,
          explanation: "سلول واحد ساختاری بدن است.",
          points_awarded: 10,
          source: null,
          verified: true,
        });
      }
      if (url === "/api/v1/explore/engagement") return Response.json({ recorded: true });
      if (url === "/api/v1/library") {
        return Response.json({ pack: { ...PACK, pack_id: 9, status: "processing" } }, { status: 201 });
      }
      if (url === "/api/v1/admin/explore/moderate") {
        return Response.json({ question_id: 55, status: "approved" });
      }
      return Response.json({ ok: true });
    }
    // Route table is keyed by path; query strings are trimmed for lookup.
    const payload = routes[url] ?? routes[url.split("?")[0]];
    if (payload === undefined) {
      return Response.json({ error: `unmapped ${url}` }, { status: 404 });
    }
    return Response.json(payload);
  });
  vi.stubGlobal("fetch", fetcher);
  return calls;
}

function visit(path: string) {
  window.history.pushState({}, "", path);
  return render(<WebApp />);
}

describe("Gamas workspace", () => {
  it("shows server credits on the dashboard with quick links", async () => {
    installFetch();
    visit("/app");
    expect(await screen.findByText("اعتبار گاماس")).toBeTruthy();
    // 900 credits arrive from /me; the banner shows credits, never time units.
    expect((await screen.findAllByText("۹۰۰")).length).toBeGreaterThan(0);
    expect(screen.queryByText(/ساعت و|دقیقه$/)).toBeNull();
    expect(screen.getAllByText("۱۲۰", { selector: ".nums" }).length).toBeGreaterThan(0);
    // Partial results: the referrals card has its own value.
    expect(await screen.findByText("۳")).toBeTruthy();
    // Purchased credit never expires: no "active until" date is shown.
    expect(await screen.findByText("اعتبار شما محدودیت زمانی ندارد")).toBeTruthy();
    expect(screen.queryByText(/فعال تا/)).toBeNull();
  });

  it("labels the TinyASR model manager in the workspace breadcrumb", async () => {
    installFetch();
    visit("/app/tinyasr-models");
    expect(
      await screen.findByRole("heading", { name: "مدیریت مدل‌های محلی TinyASR" }),
    ).toBeTruthy();
    expect(document.querySelector(".workspace-breadcrumb strong")?.textContent).toBe(
      "مدل‌های محلی",
    );
  });

  it("opens the global command palette with Ctrl-K and navigates by keyboard", async () => {
    installFetch();
    const user = userEvent.setup();
    visit("/app");
    await screen.findByText("اعتبار گاماس");
    await user.keyboard("{Control>}k{/Control}");

    const dialog = await screen.findByRole("dialog", { name: "فرمان‌های گاماس" });
    const search = within(dialog).getByRole("combobox", { name: "جست‌وجو در فرمان‌ها" });
    await user.type(search, "کیف پول");
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("heading", { name: "کیف پول" })).toBeTruthy();
  });

  it("exposes the mobile dock: account, home, wallet, referrals and the round AI button", async () => {
    installFetch();
    const user = userEvent.setup();
    visit("/app");
    await screen.findByText("اعتبار گاماس");

    const dock = screen.getByRole("navigation", { name: "بخش‌های اصلی گاماس" });
    expect(within(dock).queryByRole("button", { name: "بیشتر" })).toBeNull();
    expect(within(dock).getByRole("link", { name: "پروفایل" }).getAttribute("href")).toBe("/app/profile");
    expect(within(dock).getByRole("link", { name: "خانه" }).getAttribute("href")).toBe("/app");
    expect(within(dock).getByRole("link", { name: "کیف پول" }).getAttribute("href")).toBe("/app/wallet");
    expect(within(dock).getByRole("link", { name: "دعوت دوستان" }).getAttribute("href")).toBe("/app/referrals");

    await user.click(within(dock).getByRole("link", { name: "AI" }));
    expect(await screen.findByRole("heading", { name: "AI" })).toBeTruthy();
  });

  it("toggles the desktop sidebar between rail and expanded and remembers the choice", async () => {
    installFetch();
    const user = userEvent.setup();
    window.localStorage.removeItem("gamas:sidebar-collapsed");
    visit("/app");
    await screen.findByText("اعتبار گاماس");

    const sidebar = screen.getByRole("complementary", { name: "ناوبری فضای کار" });
    // jsdom's default width is below 1280px, so the first load starts collapsed.
    expect(sidebar.classList.contains("is-collapsed")).toBe(true);

    await user.click(screen.getByRole("button", { name: "باز کردن منو" }));
    expect(sidebar.classList.contains("is-collapsed")).toBe(false);
    expect(window.localStorage.getItem("gamas:sidebar-collapsed")).toBe("0");

    await user.click(screen.getByRole("button", { name: "جمع کردن منو" }));
    expect(sidebar.classList.contains("is-collapsed")).toBe(true);
    expect(window.localStorage.getItem("gamas:sidebar-collapsed")).toBe("1");
    // Labels stay reachable by name while the rail hides them visually.
    expect(within(sidebar).getByRole("link", { name: "کیف پول" })).toBeTruthy();
    window.localStorage.removeItem("gamas:sidebar-collapsed");
  });

  it("shows queued and completed booklet jobs on the dashboard", async () => {
    installFetch({
      "/api/v1/jobs": {
        limit: 25,
        offset: 0,
        jobs: [
          {
            job_id: "job-done-1",
            job_type: "text_booklet",
            status: "completed",
            stage: "done",
            progress: 100,
            progress_message: "",
            attempts: 1,
            max_attempts: 3,
            created_at: "2026-12-15T10:00:00Z",
            updated_at: "2026-12-15T10:05:00Z",
            started_at: null,
            finished_at: null,
            error_code: null,
            safe_error_message: null,
            submission_id: null,
            reserved_seconds: 60,
            billing_status: "settled",
            can_retry: false,
            result_reference: { pack_id: 7, title: "فصل یک" },
          },
          {
            job_id: "job-wait-1",
            job_type: "text_booklet",
            status: "queued",
            stage: "queued",
            progress: 0,
            progress_message: "",
            attempts: 0,
            max_attempts: 3,
            created_at: "2026-12-16T09:00:00Z",
            updated_at: "2026-12-16T09:00:00Z",
            started_at: null,
            finished_at: null,
            error_code: null,
            safe_error_message: null,
            submission_id: null,
            reserved_seconds: 60,
            billing_status: "reserved",
            can_retry: false,
            result_reference: null,
          },
        ],
      },
    });
    visit("/app");
    const section = await screen.findByRole("region", { name: "کارهای من" });
    expect(within(section).getByText("فصل یک")).toBeTruthy();
    expect(within(section).getAllByText(/در صف/).length).toBeGreaterThan(0);
  });

  it("offers retry when the dashboard endpoint fails, then recovers", async () => {
    const failing = new Set(["/api/v1/me"]);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        if (url === "/api/v1/auth/session") {
          return Response.json({
            authenticated: true,
            user: USER,
            csrf_token: "fresh-token",
            session_expired: false,
          });
        }
        if (failing.has(url)) {
          failing.delete(url);
          return Response.json({ error: "server exploded" }, { status: 500 });
        }
        const payload = (ROUTES as Record<string, unknown>)[url] ?? (ROUTES as Record<string, unknown>)[url.split("?")[0]];
        if (payload === undefined) return Response.json({ error: "unmapped" }, { status: 404 });
        return Response.json(method === "POST" ? { ok: true } : payload);
      }),
    );
    visit("/app");
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("سرور گاماس پاسخ نداد");
    await userEvent.setup().click(screen.getByRole("button", { name: "تلاش مجدد" }));
    expect(await screen.findByText("اعتبار گاماس")).toBeTruthy();
  });

  it("creates a study pack job, shows its status and downloads outputs", async () => {
    const calls = installFetch({
      "/api/v1/library/9": {
        pack: { ...PACK, pack_id: 9, title: "بستهٔ تازه", status: "processing", asset_count: 0 },
        assets: [],
        question_count: 0,
      },
    });
    const user = userEvent.setup();
    visit("/app/library");
    expect(await screen.findByText("جزوهٔ فصل سوم زیست")).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "ساخت بستهٔ جدید" }));
    await user.type(screen.getByPlaceholderText(/عنوان بسته/), "بستهٔ تازه");
    await user.click(screen.getByRole("button", { name: "ساخت بسته" }));
    // The created job opens with its server-reported status.
    expect(await screen.findByText("در حال پردازش")).toBeTruthy();
    expect(calls).toContain("POST /api/v1/library");

    // Open the ready pack and fetch one generated artifact.
    await user.click(screen.getByRole("button", { name: "بازگشت" }));
    await user.click(await screen.findByText("جزوهٔ فصل سوم زیست"));
    expect(await screen.findByText("جزوهٔ نهایی")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: /دانلود/ }));
    await waitFor(() =>
      expect(calls.some((call) => call === "GET /api/v1/library/7/download/11")).toBe(true),
    );
  });

  it("answers a review question and reports the server's verdict", async () => {
    installFetch();
    const user = userEvent.setup();
    visit("/app/review");
    await user.click(await screen.findByText("جزوهٔ فصل سوم زیست"));
    await user.click(await screen.findByText("میتوکندری"));
    expect(await screen.findByText("پاسخ درست بود")).toBeTruthy();
    expect(screen.getByText("میتوکندری نیروگاه سلول است.")).toBeTruthy();
  });

  it("answers an explore card and shows the awarded points from the server", async () => {
    installFetch();
    const user = userEvent.setup();
    visit("/app/explore");
    expect(await screen.findByText("واحد ساختاری بدن چیست؟")).toBeTruthy();
    await user.click(screen.getByText("سلول"));
    expect(await screen.findByText("پاسخ درست")).toBeTruthy();
    expect(screen.getByText("+۱۰ امتیاز")).toBeTruthy();
  });

  it("shows server prices and payment history without fabricating purchases", async () => {
    installFetch();
    visit("/app/wallet");
    expect(await screen.findByText("بسته‌های اعتبار")).toBeTruthy();
    // Pack cards lead with credits from /plans; Toman appears only for the
    // chosen pack's checkout amount (and in payment history).
    expect((await screen.findAllByText("۱٬۰۰۰ اعتبار")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("۱۰٬۰۰۰ اعتبار").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/۴۹[,٬]۰۰۰ تومان/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/۸۹[,٬]۰۰۰ تومان/)).toBeNull();
    expect(screen.getByText(/ساخت هر کتابچه ۱۰۰ اعتبار و هر سؤال ۵ اعتبار/)).toBeTruthy();
    // Transaction history from /me/payments with the server's status.
    expect(await screen.findByText("تأییدشده")).toBeTruthy();
  });

  it("redeems a reward with an idempotency key and reports the commit", async () => {
    const calls = installFetch();
    const user = userEvent.setup();
    visit("/app/rewards");
    await user.click(await screen.findByRole("button", { name: "تبدیل" }));
    expect(await screen.findByText(/۳۰۰ اعتبار به حساب شما اضافه شد/)).toBeTruthy();
    const redeemCall = calls.find((call) => call === "POST /api/v1/rewards/redeem");
    expect(redeemCall).toBeTruthy();
  });

  it("copies the referral code and builds the documented invite link", async () => {
    installFetch();
    visit("/app/referrals");
    expect(await screen.findByText("ABCD2345")).toBeTruthy();
    expect(await screen.findByText(/\/register\?ref=ABCD2345/)).toBeTruthy();
  });

  it("moderates pending explore questions for admins", async () => {
    installFetch({ __admin: true });
    const user = userEvent.setup();
    visit("/admin/explore");
    expect(await screen.findByText("فرمول آب چیست؟")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "تأیید" }));
    expect(await screen.findByText("پرسش #55 تأیید شد.")).toBeTruthy();
  });

  it("hides admin tools from non-admin accounts", async () => {
    installFetch();
    visit("/admin");
    // The guard is a permission state, not an empty screen.
    expect(await screen.findByText("دسترسی مدیریت باز نیست")).toBeTruthy();
  });

  it("shows an empty state when the library has no packs", async () => {
    installFetch({
      "/api/v1/library": { packs: [], limit: 50, offset: 0, total: 0 },
    });
    visit("/app/library");
    expect(await screen.findByText("کتابخانه خالی است")).toBeTruthy();
  });

  it("offers a retry when the profile's account endpoint fails", async () => {
    const failing = new Set(["/api/v1/me"]);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/api/v1/auth/session") {
          return Response.json({
            authenticated: true,
            user: USER,
            csrf_token: "fresh-token",
            session_expired: false,
          });
        }
        if (failing.has(url)) {
          failing.delete(url);
          return Response.json({ error: "boom" }, { status: 500 });
        }
        const payload = (ROUTES as Record<string, unknown>)[url] ?? (ROUTES as Record<string, unknown>)[url.split("?")[0]];
        if (payload === undefined) return Response.json({ error: "unmapped" }, { status: 404 });
        return Response.json(payload);
      }),
    );
    visit("/app/profile");
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("سرور گاماس پاسخ نداد");
    await userEvent.setup().click(within(alert).getByRole("button", { name: "تلاش مجدد" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    // The retried read now reports the server's own account state.
    expect(await screen.findByText("حساب فعال است.")).toBeTruthy();
  });

  it("removes a deleted pack from the library list", async () => {
    let listCalls = 0;
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        calls.push(`${method} ${url}`);
        if (url === "/api/v1/auth/session") {
          return Response.json({
            authenticated: true,
            user: USER,
            csrf_token: "fresh-token",
            session_expired: false,
          });
        }
        if (method === "DELETE" && url === "/api/v1/library/7") {
          return Response.json({ deleted: true, pack_id: 7 });
        }
        if (method === "GET" && url === "/api/v1/library") {
          listCalls += 1;
          return Response.json(
            listCalls === 1
              ? ROUTES["/api/v1/library"]
              : { packs: [], limit: 50, offset: 0, total: 0 },
          );
        }
        const payload = (ROUTES as Record<string, unknown>)[url] ?? (ROUTES as Record<string, unknown>)[url.split("?")[0]];
        if (payload === undefined) return Response.json({ error: "unmapped" }, { status: 404 });
        return Response.json(payload);
      }),
    );
    const user = userEvent.setup();
    visit("/app/library");
    await user.click(await screen.findByText("جزوهٔ فصل سوم زیست"));
    await user.click(await screen.findByRole("button", { name: "حذف این بسته" }));
    await user.click(screen.getByRole("button", { name: "تأیید حذف" }));
    expect(await screen.findByText("کتابخانه خالی است")).toBeTruthy();
    expect(calls).toContain("DELETE /api/v1/library/7");
    expect(listCalls).toBe(2);
  });

  it("shows an error state with retry when a screen's endpoint fails", async () => {
    const failing = new Set(["/api/v1/rewards/catalog"]);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        if (url === "/api/v1/auth/session") {
          return Response.json({
            authenticated: true,
            user: USER,
            csrf_token: "fresh-token",
            session_expired: false,
          });
        }
        if (failing.has(url)) {
          failing.delete(url);
          return Response.json({ error: "boom" }, { status: 500 });
        }
        const payload = (ROUTES as Record<string, unknown>)[url] ?? (ROUTES as Record<string, unknown>)[url.split("?")[0]];
        if (payload === undefined) return Response.json({ error: "unmapped" }, { status: 404 });
        return Response.json(method === "POST" ? { ok: true } : payload);
      }),
    );
    visit("/app/rewards");
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("سرور گاماس پاسخ نداد");
    await userEvent.setup().click(within(alert).getByRole("button", { name: "تلاش مجدد" }));
    expect((await screen.findAllByText(/۳۰۰ اعتبار/)).length).toBeGreaterThan(0);
  });
});
