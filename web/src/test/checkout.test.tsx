/**
 * BUG-01 regression tests: the fake `/checkout` page (hard-coded promo codes,
 * `setTimeout` mock success) is gone. The only checkout is the authenticated
 * wallet at `/app/wallet`, driven by the real payment API — deep-linked from
 * the pricing page with `?plan=`, redirecting gateway orders to the payment
 * gateway and creating card-to-card orders against the server.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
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

const PLANS = [
  { code: "pack_1000", credits: 1_000, price: 99_000, original_price: 149_000, validity_days: null },
  { code: "pack_10000", credits: 10_000, price: 109_000, original_price: 159_000, validity_days: null },
];

const CARD = {
  card_number: "5022291332906625",
  card_holder: "شرکت نمونه",
  bank_name: "بانک پاسارگاد",
  sheba: "IR820540102680020817909002",
};

function payment(overrides: Partial<PaymentItem> = {}): PaymentItem {
  return {
    payment_id: 501,
    plan_code: "pack_1000",
    status: "awaiting_payment",
    payment_channel: "manual",
    amount_toman: 99_000,
    amount_rial: 990_000,
    purchased_credits: 1_000,
    purchased_validity_days: null,
    created_at: "2026-12-20T10:00:00+00:00",
    reviewed_at: null,
    review_reason: null,
    has_receipt: false,
    can_cancel: true,
    can_verify: false,
    can_upload_receipt: true,
    can_resubmit: false,
    ...overrides,
  };
}

interface Env {
  methods?: string[];
  onCreate?: (body: Record<string, unknown>) => Response;
}

/**
 * Full wallet API stub: session, profile, plans, payment list and order
 * creation. `onCreate` intercepts POST /api/v1/me/payments (both gateway and
 * card orders) to simulate server-side failures.
 */
function installCheckout(env: Env = {}) {
  let payments: PaymentItem[] = [];
  const created: Record<string, unknown>[] = [];
  const navigatedUrls: string[] = [];

  setPaymentGatewayNavigator((url) => {
    navigatedUrls.push(url);
  });

  const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const [path] = String(input).split("?");
    const method = init?.method ?? "GET";
    if (path === "/api/v1/auth/session") {
      return Response.json({ authenticated: true, user: USER, csrf_token: "tok", session_expired: false });
    }
    if (path === "/api/v1/me") {
      return Response.json({ user_id: USER.user_id, credits: 0, reward_points: 0, free_uses: {}, banned: false });
    }
    if (path === "/api/v1/me/plan") {
      return Response.json({ unlimited: false, credits: 0, expires_at: null, plan: null });
    }
    if (path === "/api/v1/plans") return Response.json({ plans: PLANS });
    if (path === "/api/v1/me/payments" && method === "GET") {
      const methods = env.methods ?? ["gateway", "card"];
      return Response.json({
        payments,
        methods,
        gateway_enabled: methods.includes("gateway"),
        gateway_provider: methods.includes("gateway") ? "zarinpal" : null,
        gateway_sandbox: false,
        card_enabled: methods.includes("card"),
        card_transfer: methods.includes("card") ? CARD : null,
        receipt_max_bytes: 1_000_000,
      });
    }
    if (path === "/api/v1/me/payments" && method === "POST") {
      const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
      created.push(body);
      if (env.onCreate) return env.onCreate(body);
      const order = payment({
        payment_id: 800 + created.length,
        plan_code: String(body.plan_code),
        payment_channel: body.method === "card" ? "manual" : "gateway",
        status: body.method === "card" ? "awaiting_payment" : "processing",
      });
      payments = [order, ...payments];
      return Response.json(
        {
          payment: order,
          redirect_url: body.method === "card" ? null : "https://payment.zarinpal.com/pg/StartPay/A00001",
          reused: false,
          card_transfer: body.method === "card" ? CARD : undefined,
        },
        { status: 201 },
      );
    }
    return Response.json({ error: "unmapped" }, { status: 404 });
  });
  vi.stubGlobal("fetch", fetcher);
  return { created, navigatedUrls };
}

function visit(path: string) {
  window.history.pushState({}, "", path);
  return render(<WebApp />);
}

afterEach(() => {
  setPaymentGatewayNavigator(null);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("checkout entry points (BUG-01)", () => {
  it("removes the fake /checkout page: unauthenticated visits see the 404 page", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({ authenticated: false, user: null, csrf_token: "tok", session_expired: false }),
      ),
    );
    visit("/checkout?plan=pack_1500");

    expect(await screen.findByText("صفحه پیدا نشد (خطای ۴۰۴)")).toBeTruthy();
    // No mock checkout leftovers: no hard-coded promo codes, no fallback packs.
    expect(screen.queryByText(/GAMAS10|STUDENT10/)).toBeNull();
    expect(screen.queryByText(/کد تخفیف/)).toBeNull();
    expect(screen.queryByText(/pack_1500/)).toBeNull();
  });

  it("points the pricing CTA at the authenticated wallet and keeps anonymous users out", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: RequestInfo | URL) => {
        const target = String(url);
        if (target === "/api/v1/auth/session") {
          return Response.json({ authenticated: false, user: null, csrf_token: "tok", session_expired: false });
        }
        if (target === "/api/v1/plans") return Response.json({ plans: PLANS });
        return Response.json({ error: "unmapped" }, { status: 404 });
      }),
    );
    const user = userEvent.setup();
    visit("/pricing");

    const ctas = await screen.findAllByRole("link", { name: "انتخاب و خرید" });
    expect(ctas.length).toBe(PLANS.length);
    for (const plan of PLANS) {
      expect(
        ctas.some((cta) => cta.getAttribute("href") === `/app/wallet?plan=${plan.code}`),
        `missing CTA for ${plan.code}`,
      ).toBe(true);
    }
    expect(ctas.every((cta) => !cta.getAttribute("href")!.startsWith("/checkout"))).toBe(true);

    // The real checkout is behind RequireAuth: an anonymous visitor is sent to
    // the login page instead of a fake order form.
    await user.click(ctas[0]);
    expect(await screen.findByRole("heading", { name: "ورود به گاماس" })).toBeTruthy();
    expect(window.location.pathname).toBe("/login");
  });
});

describe("real wallet checkout (BUG-01)", () => {
  it("preselects the ?plan= pack and redirects gateway orders to the payment gateway", async () => {
    const { created, navigatedUrls } = installCheckout();
    const user = userEvent.setup();
    visit("/app/wallet?plan=pack_10000");

    // The pack_10000 price (۱۰۹٬۰۰۰ تومان) proves the deep link preselected it
    // over the first catalog entry (۹۹٬۰۰۰).
    const payBtn = await screen.findByRole("button", { name: /پرداخت آنلاین/ });
    expect(payBtn.textContent).toContain("۱۰۹٬۰۰۰");

    await user.click(payBtn);

    await waitFor(() => {
      expect(navigatedUrls).toEqual(["https://payment.zarinpal.com/pg/StartPay/A00001"]);
    });
    expect(created).toHaveLength(1);
    expect(Object.keys(created[0]).sort()).toEqual(["idempotency_key", "plan_code"]);
    expect(created[0].plan_code).toBe("pack_10000");
    expect(String(created[0].idempotency_key).length).toBeGreaterThanOrEqual(8);
    // The deep-link parameter is scrubbed after preselection.
    await waitFor(() => expect(window.location.search).toBe(""));
  });

  it("creates a card-to-card order from the deep link and shows the destination card", async () => {
    const { created } = installCheckout();
    const user = userEvent.setup();
    visit("/app/wallet?plan=pack_1000");

    const methodGroup = await screen.findByRole("group", { name: "روش پرداخت" });
    await user.click(within(methodGroup).getByRole("button", { name: "کارت به کارت" }));
    await user.click(await screen.findByRole("button", { name: /پرداخت کارت به کارت/ }));

    await waitFor(() => expect(created).toHaveLength(1));
    expect(Object.keys(created[0]).sort()).toEqual(["idempotency_key", "method", "plan_code"]);
    expect(created[0]).toMatchObject({ plan_code: "pack_1000", method: "card" });

    expect(await screen.findByText("5022 2913 3290 6625")).toBeTruthy();
    expect(screen.getByText("شرکت نمونه")).toBeTruthy();
    expect(screen.getByText("بانک پاسارگاد")).toBeTruthy();
  });

  it("surfaces a server rejection of a gateway order as an inline error and stays on the wallet", async () => {
    const { created, navigatedUrls } = installCheckout({
      onCreate: () => Response.json({ error: "gateway_request_failed" }, { status: 503 }),
    });
    const user = userEvent.setup();
    visit("/app/wallet?plan=pack_1000");

    const payBtn = await screen.findByRole("button", { name: /پرداخت آنلاین/ });
    await user.click(payBtn);

    expect(await screen.findByText(/اتصال به درگاه بانکی برقرار نشد/)).toBeTruthy();
    expect(created).toHaveLength(1);
    expect(navigatedUrls).toEqual([]);
    expect(window.location.pathname).toBe("/app/wallet");
  });

  it("surfaces a server rejection of a card-to-card order as an inline error", async () => {
    const { created } = installCheckout({
      onCreate: () => Response.json({ error: "open_payment_exists" }, { status: 409 }),
    });
    const user = userEvent.setup();
    visit("/app/wallet?plan=pack_1000");

    const methodGroup = await screen.findByRole("group", { name: "روش پرداخت" });
    await user.click(within(methodGroup).getByRole("button", { name: "کارت به کارت" }));
    await user.click(await screen.findByRole("button", { name: /پرداخت کارت به کارت/ }));

    expect(await screen.findByText(/سفارش باز در حساب شما وجود دارد/)).toBeTruthy();
    expect(created).toHaveLength(1);
    expect(screen.queryByText("5022 2913 3290 6625")).toBeNull();
  });
});
