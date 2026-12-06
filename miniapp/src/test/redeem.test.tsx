import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { WebApp } from "../app/WebApp";
import { describeError } from "../lib/useAsync";
import { ApiError } from "../services/apiClient";

/**
 * Reward redemption must be retry-safe: one in-flight request at a time, and a
 * retried attempt re-sends the same idempotency key so the server can replay
 * instead of spending twice. Errors the user reads are Persian, never a raw
 * browser string like "Failed to fetch". The balance and the credited seconds
 * are always the server's committed values, never a client calculation.
 */

const USER = {
  user_id: -3,
  email: "sara@example.com",
  display_name: "سارا",
  email_verified: true,
  admin: false,
};

const ROUTES: Record<string, unknown> = {
  "/api/v1/me": {
    user_id: -3,
    credit_seconds: 5400,
    reward_points: 120,
    free_uses: { quiz: false },
    banned: false,
    bot_username: "GamasBot",
  },
  "/api/v1/rewards/balance": { balance: 120, history: [] },
  "/api/v1/rewards/catalog": {
    catalog: [
      { code: "credit_30", title: "۳۰ دقیقه اعتبار", cost_points: 100, credit_seconds: 1800 },
    ],
  },
};

function installFetch(
  redeem: (body: Record<string, unknown>, attempt: number) => Response,
) {
  const redeemBodies: Record<string, unknown>[] = [];
  const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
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
    if (method === "POST" && url === "/api/v1/rewards/redeem") {
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
      redeemBodies.push(body);
      return redeem(body, redeemBodies.length);
    }
    const payload = ROUTES[url] ?? ROUTES[url.split("?")[0]];
    if (payload === undefined) return Response.json({ error: "unmapped" }, { status: 404 });
    return Response.json(payload);
  });
  vi.stubGlobal("fetch", fetcher);
  return redeemBodies;
}

function visit(path: string) {
  window.history.pushState({}, "", path);
  return render(<WebApp />);
}

describe("reward redemption", () => {
  it("reports only what the server committed", async () => {
    installFetch(() =>
      Response.json({
        balance: 20,
        credit_seconds_granted: 1800,
        credited: true,
        reward_code: "credit_30",
        redemption_id: 12,
        ledger_id: 99,
        available_seconds: 7200,
        idempotent: false,
      }),
    );
    const user = userEvent.setup();
    visit("/app/rewards");
    await user.click(await screen.findByRole("button", { name: "تبدیل" }));
    expect(await screen.findByText(/۳۰ دقیقه اعتبار به حساب شما اضافه شد/)).toBeTruthy();
  });

  it("re-sends the same idempotency key when a retry follows a failure", async () => {
    const bodies = installFetch((_body, attempt) =>
      attempt === 1
        ? Response.json({ error: "redemption_failed" }, { status: 500 })
        : Response.json({
            balance: 20,
            credit_seconds_granted: 1800,
            credited: true,
            reward_code: "credit_30",
            redemption_id: 13,
            ledger_id: 100,
            available_seconds: 7200,
            idempotent: true,
          }),
    );
    const user = userEvent.setup();
    visit("/app/rewards");
    const button = await screen.findByRole("button", { name: "تبدیل" });
    await user.click(button);
    expect(await screen.findByText(/تبدیل امتیاز انجام نشد/)).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "تبدیل" }));
    expect(await screen.findByText(/۳۰ دقیقه اعتبار به حساب شما اضافه شد/)).toBeTruthy();
    expect(bodies).toHaveLength(2);
    expect(bodies[0].idempotency_key).toBeTruthy();
    expect(bodies[1].idempotency_key).toBe(bodies[0].idempotency_key);
  });

  it("allows only one in-flight redemption at a time", async () => {
    let resolveRedeem: (value: Response) => void = () => undefined;
    const bodies = installFetch(
      () =>
        new Promise<Response>((resolve) => {
          resolveRedeem = resolve;
        }) as unknown as Response,
    );
    const user = userEvent.setup();
    visit("/app/rewards");
    const button = await screen.findByRole("button", { name: "تبدیل" });
    await user.click(button);
    // While the request is in flight the button is disabled and no second
    // request may start.
    expect(screen.getByRole("button", { name: "در حال تبدیل…" })).toHaveProperty("disabled", true);
    expect(bodies).toHaveLength(1);
    resolveRedeem(
      Response.json({
        balance: 20,
        credit_seconds_granted: 0,
        credited: false,
        reward_code: "credit_30",
        redemption_id: 14,
        ledger_id: null,
        available_seconds: 5400,
        idempotent: false,
      }),
    );
    expect(await screen.findByText(/جایزه در حساب شما فعال شد/)).toBeTruthy();
  });

  it("speaks server and network errors in Persian", () => {
    expect(describeError(new ApiError("http", 400, "insufficient points"))).toBe(
      "امتیاز شما برای این جایزه کافی نیست.",
    );
    expect(describeError(new TypeError("Failed to fetch"))).toBe(
      "اتصال به سرور برقرار نشد؛ اینترنت خود را بررسی کنید و دوباره تلاش کنید.",
    );
    // The client's own transport failures carry no HTTP status either.
    expect(describeError(new ApiError("network"))).toBe(
      "اتصال به سرور برقرار نشد؛ اینترنت خود را بررسی کنید و دوباره تلاش کنید.",
    );
    expect(describeError(new ApiError("csrf_required"))).toBe(
      "درخواست تأیید نشد؛ صفحه را تازه کنید و دوباره تلاش کنید.",
    );
    expect(describeError(new ApiError("invalid_response", 200))).toBe(
      "سرور گاماس پاسخ معتبری نداد؛ کمی بعد دوباره تلاش کنید.",
    );
    expect(describeError(new ApiError("unauthorized", 401, "session_expired"))).toBe(
      "نشست شما به پایان رسیده است؛ دوباره وارد شوید.",
    );
  });
});
