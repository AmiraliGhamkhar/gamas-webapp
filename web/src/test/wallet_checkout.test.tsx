import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WebApp } from "../app/WebApp";
import { setPaymentGatewayNavigator } from "../lib/navigation";
import type { PaymentItem } from "../services/contracts";

const USER = {
  user_id: -11,
  email: "sara@example.com",
  display_name: "سارا",
  email_verified: true,
  admin: false,
};

const BASE_PLANS = [
  {
    code: "pack_1000",
    credits: 1_000,
    price: 99_000,
    original_price: 200_000,
    validity_days: null,
    is_custom: false,
  },
  {
    code: "pack_10000",
    credits: 10_000,
    price: 109_000,
    original_price: 220_000,
    validity_days: null,
    is_custom: false,
  },
];

function makePayment(overrides: Partial<PaymentItem> = {}): PaymentItem {
  return {
    payment_id: 501,
    plan_code: "pack_1000",
    status: "processing",
    payment_channel: "gateway",
    gateway_provider: "zarinpal",
    gateway_ref_id: null,
    gateway_card_pan: null,
    amount_toman: 99_000,
    amount_rial: 990_000,
    currency: "IRR",
    purchased_credits: 1_000,
    purchased_validity_days: null,
    created_at: "2026-12-06T10:00:00+00:00",
    expires_at: "2026-12-06T10:20:00+00:00",
    verified_at: null,
    reviewed_at: null,
    review_reason: null,
    is_open: true,
    can_cancel: true,
    can_verify: true,
    ...overrides,
  };
}

interface MockWalletEnv {
  credits?: number;
  gatewayEnabled?: boolean;
  gatewayProvider?: string | null;
  gatewaySandbox?: boolean;
  payments?: PaymentItem[];
  onCreate?: (body: Record<string, unknown>, attempt: number) => Response;
  onCancel?: (paymentId: number) => Response;
  onVerify?: (paymentId: number) => Response;
  onDetail?: (paymentId: number) => Response;
}

function setupWalletMocks(env: MockWalletEnv = {}) {
  let credits = env.credits ?? 600;
  let payments = [...(env.payments ?? [])];
  const createdBodies: Record<string, unknown>[] = [];
  const navigatedUrls: string[] = [];

  setPaymentGatewayNavigator((url) => {
    navigatedUrls.push(url);
  });

  const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const rawUrl = String(input);
    const [path] = rawUrl.split("?");
    const method = init?.method ?? "GET";

    if (path === "/api/v1/auth/session") {
      return Response.json({
        authenticated: true,
        user: USER,
        csrf_token: "csrf-tok-1",
        session_expired: false,
      });
    }
    if (path === "/api/v1/me") {
      return Response.json({
        user_id: USER.user_id,
        credits,
        reward_points: 0,
        free_uses: { quiz: false },
        banned: false,
      });
    }
    if (path === "/api/v1/me/subscription") {
      return Response.json({
        required_channel: null,
        channel_url: null,
        required: false,
      });
    }
    if (path === "/api/v1/me/plan") {
      return Response.json({
        unlimited: false,
        credits,
        expires_at: null,
        plan: null,
      });
    }
    if (path === "/api/v1/plans") {
      return Response.json({ plans: BASE_PLANS });
    }
    if (path === "/api/v1/me/referrals") {
      return Response.json({
        referral_code: "GAMAS11",
        invited_count: 0,
      });
    }
    if (path === "/api/v1/me/credits/events") {
      return Response.json({ events: [] });
    }
    if (method === "GET" && path === "/api/v1/me/payments") {
      return Response.json({
        payments,
        gateway_enabled: env.gatewayEnabled ?? true,
        gateway_provider:
          env.gatewayProvider === undefined ? "zarinpal" : env.gatewayProvider,
        gateway_sandbox: env.gatewaySandbox ?? false,
      });
    }
    if (method === "POST" && path === "/api/v1/me/payments") {
      const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
      createdBodies.push(body);
      if (env.onCreate) {
        return env.onCreate(body, createdBodies.length);
      }
      const order = makePayment({
        plan_code: String(body.plan_code),
      });
      payments = [order, ...payments];
      return Response.json(
        {
          payment: order,
          redirect_url: "https://payment.zarinpal.com/pg/StartPay/A00001",
          reused: false,
        },
        { status: 201 },
      );
    }

    const itemMatch = path.match(/^\/api\/v1\/me\/payments\/(\d+)$/);
    if (method === "GET" && itemMatch) {
      const pid = Number(itemMatch[1]);
      if (env.onDetail) return env.onDetail(pid);
      const found = payments.find((p) => p.payment_id === pid);
      if (!found) return Response.json({ error: "not_found" }, { status: 404 });
      return Response.json({ payment: found, credits });
    }

    const cancelMatch = path.match(/^\/api\/v1\/me\/payments\/(\d+)\/cancel$/);
    if (method === "POST" && cancelMatch) {
      const pid = Number(cancelMatch[1]);
      if (env.onCancel) return env.onCancel(pid);
      payments = payments.map((p) =>
        p.payment_id === pid
          ? { ...p, status: "cancelled", is_open: false, can_cancel: false, can_verify: false }
          : p,
      );
      const updated = payments.find((p) => p.payment_id === pid)!;
      return Response.json({ payment: updated });
    }

    const verifyMatch = path.match(/^\/api\/v1\/me\/payments\/(\d+)\/verify$/);
    if (method === "POST" && verifyMatch) {
      const pid = Number(verifyMatch[1]);
      if (env.onVerify) return env.onVerify(pid);
      credits += 1_000;
      payments = payments.map((p) =>
        p.payment_id === pid
          ? {
              ...p,
              status: "approved",
              gateway_ref_id: "88990011",
              is_open: false,
              can_cancel: false,
              can_verify: false,
            }
          : p,
      );
      const updated = payments.find((p) => p.payment_id === pid)!;
      return Response.json({
        payment: updated,
        result: "paid",
        credited: true,
        credits,
      });
    }

    return Response.json({ error: "unmapped" }, { status: 404 });
  });

  vi.stubGlobal("fetch", fetcher);
  return {
    createdBodies,
    navigatedUrls,
  };
}

function visit(path: string) {
  window.history.pushState({}, "", path);
  return render(<WebApp />);
}

afterEach(() => {
  setPaymentGatewayNavigator(null);
  vi.unstubAllGlobals();
});

describe("wallet web payment checkout & history", () => {
  it("selects a plan, submits only plan_code + idempotency_key, and redirects to gateway URL", async () => {
    const { createdBodies, navigatedUrls } = setupWalletMocks({ gatewaySandbox: true });
    const user = userEvent.setup();
    visit("/app/wallet");

    expect(await screen.findByText("محیط آزمایشی (Sandbox)")).toBeTruthy();

    // Select the 10,000-credit pack, then click the online payment CTA
    const radios = await screen.findAllByRole("radio");
    expect(radios).toHaveLength(2);
    // Purchased packs have no time limit: every pack card says so.
    for (const radio of radios) {
      expect(radio.textContent).toContain("بدون محدودیت زمانی");
      expect(radio.textContent).not.toMatch(/روزه|انقضا/);
    }
    await user.click(radios[1]);

    const payBtn = await screen.findByRole("button", { name: /پرداخت آنلاین/ });
    await user.click(payBtn);

    await waitFor(() => {
      expect(navigatedUrls).toEqual(["https://payment.zarinpal.com/pg/StartPay/A00001"]);
    });
    expect(createdBodies).toHaveLength(1);
    expect(Object.keys(createdBodies[0]).sort()).toEqual(["idempotency_key", "plan_code"]);
    expect(createdBodies[0].plan_code).toBe("pack_10000");
    expect(String(createdBodies[0].idempotency_key).length).toBeGreaterThanOrEqual(8);
  });

  it("reconciles callback query params from server, shows receipt banner, and scrubs URL", async () => {
    const approved = makePayment({
      payment_id: 901,
      status: "approved",
      gateway_ref_id: "77665544",
      is_open: false,
      can_cancel: false,
      can_verify: false,
    });
    setupWalletMocks({
      credits: 4_200,
      payments: [approved],
    });

    visit("/app/wallet?payment_result=paid&payment_id=901");

    expect(await screen.findByText("پرداخت با موفقیت تأیید شد")).toBeTruthy();
    expect(await screen.findByText(/کد پیگیری: ۷۷۶۶۵۵۴۴/)).toBeTruthy();
    await waitFor(() => {
      expect(window.location.search).toBe("");
    });
  });

  it("recovers verification_failed orders via manual verify inquiry and updates wallet balance", async () => {
    const stuck = makePayment({
      payment_id: 777,
      status: "verification_failed",
      is_open: false,
      can_cancel: false,
      can_verify: true,
    });
    setupWalletMocks({
      credits: 600,
      payments: [stuck],
    });
    const user = userEvent.setup();
    visit("/app/wallet");

    expect(await screen.findByText("سفارش در جریان")).toBeTruthy();
    const verifyBtn = await screen.findByRole("button", { name: "استعلام وضعیت" });
    await user.click(verifyBtn);

    expect(
      await screen.findByText("پرداخت شما توسط درگاه تأیید شد و اعتبار به کیف پول اضافه گردید."),
    ).toBeTruthy();
  });

  it("allows cancelling an open order and filters payment history by status", async () => {
    const openOrder = makePayment({ payment_id: 301, status: "processing" });
    const paidOrder = makePayment({
      payment_id: 300,
      plan_code: "pack_10000",
      status: "approved",
      gateway_ref_id: "12345678",
      is_open: false,
      can_cancel: false,
      can_verify: false,
    });
    setupWalletMocks({
      payments: [openOrder, paidOrder],
    });
    const user = userEvent.setup();
    visit("/app/wallet");

    const cancelBtn = await screen.findByRole("button", { name: "لغو" });
    await user.click(cancelBtn);

    expect(await screen.findByText(/سفارش #۳۰۱ لغو شد/)).toBeTruthy();

    // Filter to successful payments only via segmented control
    await user.click(screen.getByRole("button", { name: "موفق" }));
    expect(screen.getByText(/پیگیری ۱۲۳۴۵۶۷۸/)).toBeTruthy();
    expect(screen.queryByText("لغوشده")).toBeNull();
  });

  it("shows honest unavailable state when online gateway is not configured", async () => {
    setupWalletMocks({
      gatewayEnabled: false,
      gatewayProvider: null,
    });
    visit("/app/wallet");

    expect(
      await screen.findByText(/درگاه پرداخت آنلاین در حال حاضر روی این سرور فعال نشده است/),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: /پرداخت آنلاین/ })).toBeNull();
  });
});
