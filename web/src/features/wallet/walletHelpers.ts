import { CreditTariffs, PaymentItem, PlanOption } from "../../services/api";
import { formatCredits, packLabel } from "../../lib/format";

export type WalletTone = "neutral" | "brand" | "ok" | "bad";
export type HistoryFilter = "all" | "open" | "approved" | "failed";

export const PAYMENT_STATUS: Record<string, { label: string; tone: WalletTone }> = {
  approved: { label: "تأییدشده", tone: "ok" },
  verified: { label: "تأییدشده", tone: "ok" },
  pending: { label: "در انتظار پرداخت", tone: "neutral" },
  processing: { label: "در انتظار درگاه", tone: "brand" },
  awaiting_payment: { label: "در انتظار پرداخت", tone: "neutral" },
  pending_review: { label: "در انتظار بررسی", tone: "brand" },
  verification_failed: { label: "نیازمند استعلام مجدد", tone: "brand" },
  failed: { label: "ناموفق", tone: "bad" },
  expired: { label: "منقضی‌شده", tone: "neutral" },
  rejected: { label: "ردشده", tone: "bad" },
  canceled: { label: "لغوشده", tone: "neutral" },
  cancelled: { label: "لغوشده", tone: "neutral" },
};

export const OPEN_STATUSES = new Set([
  "pending",
  "processing",
  "awaiting_payment",
  "pending_review",
  "verification_failed",
]);

export const FAILED_STATUSES = new Set(["failed", "rejected", "cancelled", "canceled", "expired"]);

export function planLabel(plan: Pick<PlanOption, "credits">): string {
  return packLabel(plan.credits);
}

export function tariffHint(tariffs: CreditTariffs | undefined): string {
  if (!tariffs) return "اعتبار هر بسته و هزینهٔ هر کار را سرور گاماس تعیین می‌کند.";
  const exportText =
    tariffs.export_credits > 0 ? `خروجی ${formatCredits(tariffs.export_credits)}` : "خروجی گرفتن رایگان است";
  return `ساخت هر کتابچه ${formatCredits(tariffs.booklet_credits)} و هر سؤال ${formatCredits(tariffs.question_credits)}؛ ${exportText}.`;
}

export function planTitle(payment: PaymentItem, options: PlanOption[]): string {
  if (payment.purchased_credits && payment.purchased_credits > 0) {
    return packLabel(payment.purchased_credits);
  }
  const matched = options.find((opt) => opt.code === payment.plan_code);
  if (matched) return planLabel(matched);
  return payment.plan_code ? `بستهٔ ${payment.plan_code}` : "بستهٔ اعتبار";
}

export function callbackFallbackBanner(code: string): {
  tone: WalletTone;
  title: string;
  body: string;
} {
  switch (code) {
    case "paid":
    case "already_paid":
      return {
        tone: "ok",
        title: "بازگشت از درگاه پرداخت",
        body: "وضعیت نهایی سفارش از سرور گاماس خوانده شد.",
      };
    case "cancelled":
      return {
        tone: "neutral",
        title: "پرداخت لغو شد",
        body: "عملیات پرداخت در درگاه لغو شد و مبلغی به عنوان خرید نهایی ثبت نگردید.",
      };
    case "amount_mismatch":
      return {
        tone: "bad",
        title: "عدم تطابق مبلغ تراکنش",
        body: "مبلغ گزارش‌شده توسط درگاه با مبلغ سفارش مطابقت نداشت و پرداخت تأیید نشد.",
      };
    case "verification_failed":
      return {
        tone: "brand",
        title: "در انتظار تأیید نهایی درگاه",
        body: "ارتباط با درگاه برای تأیید نهایی با تأخیر مواجه شد؛ از دکمهٔ «استعلام وضعیت» استفاده کنید.",
      };
    case "invalid_callback":
      return {
        tone: "bad",
        title: "پاسخ بازگشت نامعتبر بود",
        body: "پارامترهای بازگشت از درگاه معتبر نبودند. وضعیت واقعی سفارش را در فهرست زیر ببینید.",
      };
    default:
      return {
        tone: "bad",
        title: "پرداخت انجام نشد",
        body: "تراکنش در درگاه بانکی تأیید نشد. در صورت کسر وجه، مبلغ طبق ضوابط بانکی به کارت شما بازمی‌گردد.",
      };
  }
}
