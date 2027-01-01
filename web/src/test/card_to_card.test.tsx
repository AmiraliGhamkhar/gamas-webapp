import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WebApp } from "../app/WebApp";
import {
  cardTimeline,
  formatCardNumber,
  formatSheba,
  localDateTimeToIso,
  toLatinDigits,
} from "../features/payments/cardToCard";
import { api } from "../services/api";
import type { AdminPaymentItem, PaymentItem } from "../services/contracts";

const USER = {
  user_id: -11,
  email: "sara@example.com",
  display_name: "سارا",
  email_verified: true,
  admin: false,
};

const ADMIN = { ...USER, user_id: -1, email: "root@example.com", admin: true, role: "super_admin" as const };

const PLANS = [
  { code: "pack_1000", credits: 1_000, price: 99_000, original_price: null, validity_days: null },
  { code: "pack_10000", credits: 10_000, price: 109_000, original_price: null, validity_days: null },
];

const CARD = {
  card_number: "5022291332906625",
  card_holder: "شرکت نمونه",
  bank_name: "بانک پاسارگاد",
  sheba: "IR820540102680020817909002",
};

function cardPayment(overrides: Partial<PaymentItem> = {}): PaymentItem {
  return {
    payment_id: 700,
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
  payments?: PaymentItem[];
  methods?: string[];
}

function installWallet(env: Env = {}) {
  let payments = [...(env.payments ?? [])];
  const created: Record<string, unknown>[] = [];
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
      const order = cardPayment({
        payment_id: 800 + created.length,
        plan_code: String(body.plan_code),
        resubmission_of: (body.resubmit_of as number | undefined) ?? null,
      });
      payments = [order, ...payments];
      return Response.json({ payment: order, card_transfer: CARD, redirect_url: null, reused: false }, { status: 201 });
    }
    return Response.json({ error: "unmapped" }, { status: 404 });
  });
  vi.stubGlobal("fetch", fetcher);
  return {
    created,
    setPayments: (next: PaymentItem[]) => {
      payments = next;
    },
  };
}

function visit(path: string) {
  window.history.pushState({}, "", path);
  return render(<WebApp />);
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("card-to-card helpers", () => {
  it("formats card numbers 4-4-4-4 and normalizes Persian digits", () => {
    expect(formatCardNumber("5022291332906625")).toBe("5022 2913 3290 6625");
    expect(formatCardNumber("۵۰۲۲-۲۹۱۳-۳۲۹۰-۶۶۲۵")).toBe("5022 2913 3290 6625");
    expect(toLatinDigits("۱۲۳٤")).toBe("1234");
    expect(formatSheba("IR820540102680020817909002")).toBe("IR82 0540 1026 8002 0817 9090 02");
  });

  it("converts a local datetime to ISO and ignores empty input", () => {
    expect(localDateTimeToIso("")).toBeUndefined();
    expect(localDateTimeToIso("2026-12-24T10:30")).toMatch(/^2026-12-2\dT\d\d:\d\d:00\.000Z$/);
  });

  it("derives the status timeline from server status only", () => {
    const states = (p: PaymentItem) => cardTimeline(p).map((s) => s.state);
    expect(states(cardPayment())).toEqual(["done", "current", "todo", "todo"]);
    expect(states(cardPayment({ status: "pending_review", has_receipt: true }))).toEqual([
      "done", "done", "current", "todo",
    ]);
    expect(states(cardPayment({ status: "approved", has_receipt: true }))).toEqual(["done", "done", "done", "done"]);
    const rejected = cardTimeline(cardPayment({ status: "rejected", has_receipt: true, review_reason: "مبلغ اشتباه" }));
    expect(rejected[3]).toMatchObject({ state: "failed", hint: "مبلغ اشتباه" });
  });
});

describe("wallet card-to-card checkout", () => {
  it("creates a card order with only plan_code + method and shows the destination card", async () => {
    const env = installWallet();
    const user = userEvent.setup();
    visit("/app/wallet");

    const methodGroup = await screen.findByRole("group", { name: "روش پرداخت" });
    await user.click(within(methodGroup).getByRole("button", { name: "کارت به کارت" }));
    await user.click(await screen.findByRole("button", { name: /پرداخت کارت به کارت/ }));

    await waitFor(() => expect(env.created).toHaveLength(1));
    expect(Object.keys(env.created[0]).sort()).toEqual(["idempotency_key", "method", "plan_code"]);
    expect(env.created[0].method).toBe("card");
    expect(env.created[0]).not.toHaveProperty("price");

    const number = await screen.findByText("5022 2913 3290 6625");
    expect(number.getAttribute("dir")).toBe("ltr");
    expect(screen.getByText("شرکت نمونه")).toBeTruthy();
    expect(screen.getByText("بانک پاسارگاد")).toBeTruthy();
    expect(screen.getByText("IR82 0540 1026 8002 0817 9090 02")).toBeTruthy();
    expect(screen.getByText("990,000")).toBeTruthy();
    expect(screen.getByText(/معادل ۹۹۰٬۰۰۰ ریال/)).toBeTruthy();
    expect(screen.getByRole("list", { name: "مراحل پرداخت کارت به کارت" })).toBeTruthy();
  });

  it("copies the raw card digits", async () => {
    installWallet({ payments: [cardPayment()] });
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText");
    visit("/app/wallet");
    await user.click(await screen.findByRole("button", { name: "کپی شمارهٔ کارت" }));
    expect(writeText).toHaveBeenCalledWith("5022291332906625");
    // The button label and the success toast both confirm the copy.
    expect((await screen.findAllByText("کپی شد")).length).toBeGreaterThan(0);
  });

  it("previews, validates and uploads a receipt with progress and optional fields", async () => {
    installWallet({ payments: [cardPayment()] });
    const upload = vi
      .spyOn(api, "uploadPaymentReceipt")
      .mockImplementation(async (paymentId, _file, _meta, options) => {
        options?.onProgress?.(0.5);
        return { payment: cardPayment({ payment_id: paymentId, status: "pending_review", has_receipt: true, can_upload_receipt: false, can_cancel: false }) };
      });
    const user = userEvent.setup({ applyAccept: false });
    visit("/app/wallet");

    const input = (await screen.findByLabelText("تصویر رسید (الزامی)")) as HTMLInputElement;
    const submit = screen.getByRole("button", { name: "ارسال رسید برای بررسی" });
    expect((submit as HTMLButtonElement).disabled).toBe(true);

    await user.upload(input, new File(["GIF89a"], "r.gif", { type: "image/gif" }));
    expect((await screen.findByRole("alert")).textContent).toContain("JPG");

    const png = new File([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])], "receipt.png", { type: "image/png" });
    await user.upload(input, png);
    expect(await screen.findByAltText("پیش‌نمایش رسید انتخاب‌شده")).toBeTruthy();

    await user.type(screen.getByLabelText("شمارهٔ پیگیری (اختیاری)"), "۱۲۳۴۵۶");
    await user.type(screen.getByLabelText("۴ رقم آخر کارت شما (اختیاری)"), "۶۶۲۵");
    await user.click(screen.getByRole("button", { name: "ارسال رسید برای بررسی" }));

    await waitFor(() => expect(upload).toHaveBeenCalledTimes(1));
    const [pid, file, meta] = upload.mock.calls[0];
    expect(pid).toBe(700);
    expect(file.name).toBe("receipt.png");
    expect(meta).toEqual({ reference: "123456", card_last4: "6625", paid_at: undefined });
    expect(await screen.findByText(/در صف بررسی قرار گرفت/)).toBeTruthy();
  });

  it("refuses an invalid last-4 value before uploading", async () => {
    installWallet({ payments: [cardPayment()] });
    const upload = vi.spyOn(api, "uploadPaymentReceipt");
    const user = userEvent.setup();
    visit("/app/wallet");
    const input = (await screen.findByLabelText("تصویر رسید (الزامی)")) as HTMLInputElement;
    await user.upload(input, new File(["x"], "r.jpg", { type: "image/jpeg" }));
    await user.type(screen.getByLabelText("۴ رقم آخر کارت شما (اختیاری)"), "12");
    await user.click(screen.getByRole("button", { name: "ارسال رسید برای بررسی" }));
    expect((await screen.findByRole("alert")).textContent).toContain("چهار رقم");
    expect(upload).not.toHaveBeenCalled();
  });

  it("shows the review state for a submitted receipt", async () => {
    installWallet({
      payments: [cardPayment({ status: "pending_review", has_receipt: true, can_upload_receipt: false, can_cancel: false, receipt_reference: "REF77", receipt_card_last4: "1234" })],
    });
    visit("/app/wallet");
    expect(await screen.findByText(/رسید شما ثبت شد/)).toBeTruthy();
    expect(screen.getByText("REF77")).toBeTruthy();
    expect(screen.getByText("****1234")).toBeTruthy();
    expect(screen.queryByLabelText("تصویر رسید (الزامی)")).toBeNull();
  });

  it("shows the rejection reason and resubmits as a new linked order", async () => {
    const env = installWallet({
      payments: [
        cardPayment({ status: "rejected", has_receipt: true, review_reason: "مبلغ واریزی کمتر بود", can_cancel: false, can_upload_receipt: false, can_resubmit: true }),
      ],
    });
    const user = userEvent.setup();
    visit("/app/wallet");
    expect((await screen.findAllByText(/مبلغ واریزی کمتر بود/)).length).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: "ارسال مجدد رسید" }));
    await waitFor(() => expect(env.created).toHaveLength(1));
    expect(env.created[0]).toMatchObject({ plan_code: "pack_1000", method: "card", resubmit_of: 700 });
  });

  it("offers only the configured method", async () => {
    installWallet({ methods: ["card"] });
    visit("/app/wallet");
    expect(await screen.findByRole("button", { name: /پرداخت کارت به کارت/ })).toBeTruthy();
    expect(screen.queryByRole("group", { name: "روش پرداخت" })).toBeNull();
    expect(screen.queryByRole("button", { name: /پرداخت آنلاین/ })).toBeNull();
  });
});

describe("admin card-to-card review", () => {
  const item: AdminPaymentItem = {
    payment_id: 700,
    user_id: -11,
    plan_code: "pack_1000",
    status: "pending_review",
    payment_channel: "manual",
    purchased_credits: 1_000,
    purchased_price: 99_000,
    currency: "IRR",
    created_at: "2026-12-20T10:00:00+00:00",
    reviewed_at: null,
    reviewed_by: null,
    review_reason: null,
    expires_at: null,
    gateway_provider: null,
    has_receipt: true,
    credit_ledger_id: null,
    amount_rial: 990_000,
    receipt_submitted_at: "2026-12-20T11:00:00+00:00",
    receipt_reference: "REF77",
    receipt_card_last4: "1234",
    receipt_paid_at: null,
    resubmission_of: null,
  };

  function installAdmin() {
    const reviews: Record<string, unknown>[] = [];
    const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url === "/api/v1/auth/session") {
        return Response.json({ authenticated: true, user: ADMIN, csrf_token: "tok", session_expired: false });
      }
      if (url.startsWith("/api/v1/admin/payments?")) {
        return Response.json({ payments: [item], limit: 25, offset: 0, total: 1, pending_review: 1 });
      }
      if (url === "/api/v1/admin/payments/700/receipt" && method === "GET") {
        return new Response(new Blob([new Uint8Array([255, 216, 255, 224])], { type: "image/jpeg" }), {
          headers: { "Content-Type": "image/jpeg" },
        });
      }
      if (url === "/api/v1/admin/payments/700/review" && method === "POST") {
        reviews.push(JSON.parse(String(init?.body ?? "{}")));
        return Response.json({ payment_id: 700, status: "rejected" });
      }
      return Response.json({}, { status: 200 });
    });
    vi.stubGlobal("fetch", fetcher);
    return { reviews, fetcher };
  }

  it("views the receipt through the admin API and rejects with a reason", async () => {
    const { reviews, fetcher } = installAdmin();
    const user = userEvent.setup();
    visit("/admin/payments");

    expect(await screen.findByText("REF77")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "مشاهدهٔ رسید" }));
    const img = await screen.findByAltText("رسید پرداخت #۷۰۰");
    expect(img.getAttribute("src")).toMatch(/^data:image\/jpeg;base64,/);
    expect(fetcher.mock.calls.some(([u]) => String(u) === "/api/v1/admin/payments/700/receipt")).toBe(true);

    await user.click(screen.getByRole("button", { name: "رد" }));
    const submit = screen.getByRole("button", { name: "ثبت رد" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    await user.type(screen.getByLabelText("دلیل رد (برای کاربر نمایش داده می‌شود)"), "رسید ناخوانا است");
    await user.click(submit);
    await waitFor(() => expect(reviews).toHaveLength(1));
    expect(reviews[0]).toEqual({ approved: false, reason: "رسید ناخوانا است" });
  });
});
