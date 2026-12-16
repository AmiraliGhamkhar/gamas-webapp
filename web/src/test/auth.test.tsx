import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { WebApp } from "../app/WebApp";

/**
 * Critical web session flows against the real router and auth context, with
 * the backend contract shapes: session restoration, login, registration,
 * password recovery with one-use codes, logout and session expiration.
 */

const USER = {
  user_id: -1,
  email: "sara@example.com",
  display_name: "سارا",
  email_verified: true,
  admin: false,
};

const ANON = {
  authenticated: false,
  user: null,
  csrf_token: "anon-token",
  session_expired: false,
};

function sessionFor(user: typeof USER | null) {
  return user
    ? { authenticated: true, user, csrf_token: "fresh-token", session_expired: false }
    : ANON;
}

const ACCOUNT_ROUTES: Record<string, unknown> = {
  "/api/v1/me": {
    user_id: -1,
    credit_seconds: 5400,
    reward_points: 120,
    free_uses: { quiz: false },
    banned: false,
  },
  "/api/v1/me/plan": { unlimited: false, credit_seconds: 5400, expires_at: null, plan: null },
  "/api/v1/me/referrals": { invited_count: 0, referral_code: "ABCD2345" },
  "/api/v1/jobs": { jobs: [], limit: 25, offset: 0 },
};

interface AuthState {
  session: ReturnType<typeof sessionFor>;
  resetToken: string | null;
}

function installFetch(options?: { delivery?: boolean; throttled?: boolean; logoutFailure?: boolean }) {
  const state: AuthState = { session: ANON, resetToken: null };
  const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, string>) : {};
    if (method === "GET" && url === "/api/v1/auth/session") return Response.json(state.session);
    if (method === "POST" && url === "/api/v1/auth/login") {
      if (body.email === "sara@example.com" && body.password === "correct-horse-1") {
        state.session = sessionFor(USER);
        return Response.json({ user: USER, csrf_token: "fresh-token" });
      }
      return Response.json({ error: "invalid_credentials" }, { status: 401 });
    }
    if (method === "POST" && url === "/api/v1/auth/register") {
      state.session = sessionFor({ ...USER, email_verified: false, display_name: body.display_name || "sara" });
      return Response.json(
        { user: state.session.user, csrf_token: "fresh-token", verification_sent: true },
        { status: 201 },
      );
    }
    if (method === "POST" && url === "/api/v1/auth/logout") {
      if (options?.logoutFailure) {
        return Response.json({ error: "server_unavailable" }, { status: 503 });
      }
      state.session = ANON;
      return Response.json({ ok: true });
    }
    if (method === "POST" && url === "/api/v1/auth/password/recovery") {
      if (options?.throttled) {
        return Response.json({ error: "rate_limited" }, { status: 429 });
      }
      if (options?.delivery === false) {
        return Response.json({ error: "delivery_unavailable" }, { status: 503 });
      }
      return Response.json({ status: "accepted" }, { status: 202 });
    }
    if (method === "POST" && url === "/api/v1/auth/password/recovery/verify") {
      if (body.code === "123456") {
        state.resetToken = "reset-grant-token";
        return Response.json({ reset_token: "reset-grant-token" });
      }
      return Response.json({ error: "invalid_code" }, { status: 400 });
    }
    if (method === "POST" && url === "/api/v1/auth/password/reset") {
      if (body.reset_token === "reset-grant-token" && state.resetToken) {
        state.resetToken = null;
        state.session = ANON;
        return Response.json({ ok: true });
      }
      return Response.json({ error: "invalid_token" }, { status: 400 });
    }
    if (method === "GET" && url in ACCOUNT_ROUTES) return Response.json(ACCOUNT_ROUTES[url]);
    return Response.json({ error: `unmapped ${method} ${url}` }, { status: 404 });
  });
  vi.stubGlobal("fetch", fetcher);
  return state;
}

function visit(path: string) {
  window.history.pushState({}, "", path);
  return render(<WebApp />);
}

function accountTrigger() {
  return screen.getAllByRole("button", { name: "حساب کاربری" })[0];
}

describe("web session authentication", () => {
  it("redirects anonymous visitors from protected routes to the login page", async () => {
    installFetch();
    visit("/app");
    expect(await screen.findByRole("heading", { name: "ورود به گاماس" })).toBeTruthy();
  });

  it("restores an existing session on load and opens the workspace", async () => {
    const state = installFetch();
    state.session = sessionFor(USER);
    const user = userEvent.setup();
    visit("/app");
    expect(await screen.findByText("اعتبار گاماس")).toBeTruthy();
    // No login form, and the workspace header carries the identity.
    expect(screen.queryByRole("heading", { name: "ورود به گاماس" })).toBeNull();
    await user.click(accountTrigger());
    const accountMenu = await screen.findByRole("region", { name: "حساب کاربری" });
    expect(accountMenu.textContent).toContain("sara@example.com");
  });

  it("keeps the session and exposes a retryable error when logout fails", async () => {
    const state = installFetch({ logoutFailure: true });
    state.session = sessionFor(USER);
    const user = userEvent.setup();
    visit("/app");
    expect(await screen.findByText("اعتبار گاماس")).toBeTruthy();
    await user.click(accountTrigger());
    await user.click(screen.getByRole("button", { name: "خروج از حساب" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("سرور گاماس پاسخ نداد");
    expect(state.session.authenticated).toBe(true);
    expect(screen.getByText("اعتبار گاماس")).toBeTruthy();
    expect((screen.getByRole("button", { name: "خروج از حساب" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("logs in and lands on the requested destination", async () => {
    installFetch();
    const user = userEvent.setup();
    visit("/app/wallet");
    const form = await screen.findByRole("heading", { name: "ورود به گاماس" });
    expect(form).toBeTruthy();
    await user.type(screen.getByLabelText("ایمیل"), "sara@example.com");
    await user.type(screen.getByLabelText("گذرواژه"), "correct-horse-1");
    await user.click(screen.getByRole("button", { name: "ورود" }));
    // The destination was /app/wallet: its real plans endpoint renders there.
    expect(await screen.findByText("بسته‌های اعتبار")).toBeTruthy();
  });

  it("shows the server's message for wrong credentials", async () => {
    installFetch();
    const user = userEvent.setup();
    visit("/login");
    await screen.findByRole("heading", { name: "ورود به گاماس" });
    await user.type(screen.getByLabelText("ایمیل"), "sara@example.com");
    await user.type(screen.getByLabelText("گذرواژه"), "wrong-password-9");
    await user.click(screen.getByRole("button", { name: "ورود" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("ایمیل یا گذرواژه درست نیست.");
  });

  it("registers a new account and enters the workspace", async () => {
    installFetch();
    const user = userEvent.setup();
    visit("/register");
    await screen.findByRole("heading", { name: "ایجاد حساب گاماس" });
    await user.type(screen.getByLabelText("ایمیل"), "sara@example.com");
    await user.type(screen.getByLabelText(/^گذرواژه/), "correct-horse-1");
    await user.type(screen.getByLabelText("تکرار گذرواژه"), "correct-horse-1");
    await user.click(screen.getByRole("button", { name: "ایجاد حساب" }));
    expect(await screen.findByText("اعتبار گاماس")).toBeTruthy();
  });

  it("refuses mismatched password confirmation client-side", async () => {
    installFetch();
    const user = userEvent.setup();
    visit("/register");
    await screen.findByRole("heading", { name: "ایجاد حساب گاماس" });
    await user.type(screen.getByLabelText("ایمیل"), "sara@example.com");
    await user.type(screen.getByLabelText(/^گذرواژه/), "correct-horse-1");
    await user.type(screen.getByLabelText("تکرار گذرواژه"), "different-pass-2");
    await user.click(screen.getByRole("button", { name: "ایجاد حساب" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("گذرواژه‌ها یکسان نیستند.");
  });

  it("walks the recovery flow: email, one-time code, new password", async () => {
    installFetch();
    const user = userEvent.setup();
    visit("/recovery");
    await screen.findByRole("heading", { name: "بازیابی حساب" });
    await user.type(screen.getByLabelText("ایمیل"), "sara@example.com");
    await user.click(screen.getByRole("button", { name: "ارسال کد بازیابی" }));
    // Enumeration-resistant confirmation.
    expect(
      await screen.findByText(/اگر این ایمیل حساب داشته باشد/),
    ).toBeTruthy();
    await user.type(await screen.findByLabelText("کد یک‌بارمصرف"), "123456");
    await user.click(screen.getByRole("button", { name: "تأیید کد" }));
    await user.type(await screen.findByLabelText("گذرواژهٔ جدید (حداقل ۸ نویسه)"), "brand-new-pass-2");
    await user.click(screen.getByRole("button", { name: "ثبت گذرواژهٔ جدید" }));
    expect(await screen.findByText(/گذرواژهٔ شما تغییر کرد/)).toBeTruthy();
  });

  it("reports a wrong recovery code without advancing", async () => {
    installFetch();
    const user = userEvent.setup();
    visit("/recovery");
    await screen.findByRole("heading", { name: "بازیابی حساب" });
    await user.type(screen.getByLabelText("ایمیل"), "sara@example.com");
    await user.click(screen.getByRole("button", { name: "ارسال کد بازیابی" }));
    await user.type(await screen.findByLabelText("کد یک‌بارمصرف"), "000000");
    await user.click(screen.getByRole("button", { name: "تأیید کد" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("کد واردشده درست یا معتبر نیست.");
  });

  it("shows the code lifetime and a cooldown-limited resend on the code step", async () => {
    installFetch();
    const user = userEvent.setup();
    visit("/recovery");
    await screen.findByRole("heading", { name: "بازیابی حساب" });
    await user.type(screen.getByLabelText("ایمیل"), "sara@example.com");
    await user.click(screen.getByRole("button", { name: "ارسال کد بازیابی" }));
    await screen.findByLabelText("کد یک‌بارمصرف");
    // Expiration feedback is visible before any mistake happens.
    expect(screen.getByText(/تا ۱۰ دقیقه پس از ارسال معتبر است/)).toBeTruthy();
    // Resend starts in cooldown: the button is present but not clickable.
    const resendButton = (await screen.findByRole("button", {
      name: /ارسال دوبارهٔ کد/,
    })) as HTMLButtonElement;
    expect(resendButton.disabled).toBe(true);
    expect(resendButton.textContent).toMatch(/ثانیه/);
  });

  it("renders the server's rate-limit message when throttled", async () => {
    installFetch({ throttled: true });
    const user = userEvent.setup();
    visit("/recovery");
    await screen.findByRole("heading", { name: "بازیابی حساب" });
    await user.type(screen.getByLabelText("ایمیل"), "sara@example.com");
    await user.click(screen.getByRole("button", { name: "ارسال کد بازیابی" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("تعداد درخواست‌ها بیش از حد مجاز است");
  });

  it("answers delivery_unavailable honestly when no provider exists", async () => {
    installFetch({ delivery: false });
    const user = userEvent.setup();
    visit("/recovery");
    await screen.findByRole("heading", { name: "بازیابی حساب" });
    await user.type(screen.getByLabelText("ایمیل"), "sara@example.com");
    await user.click(screen.getByRole("button", { name: "ارسال کد بازیابی" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("ارسال کد تأیید اکنون در دسترس نیست");
  });

  it("drops an expired session back to login with an honest notice", async () => {
    const state = installFetch();
    state.session = sessionFor(USER);
    // Once the workspace loads, every account endpoint starts answering 401:
    // the session expired mid-use.
    const user = userEvent.setup();
    visit("/app");
    await screen.findByText("اعتبار گاماس");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/v1/auth/session") {
          return Response.json({
            authenticated: false,
            user: null,
            csrf_token: "anon-token",
            session_expired: true,
          });
        }
        return Response.json({ error: "session_expired" }, { status: 401 });
      }),
    );
    await user.click(screen.getByRole("button", { name: "کیف پول" }));
    expect(await screen.findByText(/نشست شما به پایان رسیده است/)).toBeTruthy();
    expect(screen.getByRole("heading", { name: "ورود به گاماس" })).toBeTruthy();
  });

  it("logs out and protects the workspace again", async () => {
    const state = installFetch();
    state.session = sessionFor(USER);
    const user = userEvent.setup();
    visit("/app");
    await screen.findByText("اعتبار گاماس");
    await user.click(accountTrigger());
    await user.click(await screen.findByRole("button", { name: "خروج از حساب" }));
    expect(await screen.findByRole("heading", { level: 1 })).toBeTruthy();
    cleanup();
    visit("/app");
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "ورود به گاماس" })).toBeTruthy(),
    );
  });

  it("never consults localStorage for the session", async () => {
    installFetch();
    visit("/login");
    await screen.findByRole("heading", { name: "ورود به گاماس" });
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });
});
