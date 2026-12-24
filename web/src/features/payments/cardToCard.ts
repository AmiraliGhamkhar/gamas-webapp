/**
 * Pure helpers for the card-to-card (کارت به کارت) checkout. Nothing here
 * derives a price or a status: amounts and states come from the server.
 */
import type { PaymentItem } from "../../services/contracts";
import { formatDate } from "../../lib/format";

/** Image types the server accepts; it re-checks the signature and re-encodes. */
export const RECEIPT_ACCEPT = "image/jpeg,image/png,image/webp";
export const DEFAULT_RECEIPT_MAX_BYTES = 5 * 1024 * 1024;

const PERSIAN_DIGITS: Record<string, string> = {
  "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4", "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
  "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4", "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
};

/** Persian/Arabic-Indic digits → Latin, so pasted bank SMS text validates. */
export function toLatinDigits(value: string): string {
  return value.replace(/[۰-۹٠-٩]/g, (d) => PERSIAN_DIGITS[d] ?? d);
}

/** `5022291332906625` → `5022 2913 3290 6625` (always shown left-to-right). */
export function formatCardNumber(cardNumber: string): string {
  const digits = toLatinDigits(cardNumber).replace(/\D/g, "");
  return digits.replace(/(\d{4})(?=\d)/g, "$1 ").trim();
}

/** `IR820540102680020817909002` → `IR82 0540 1026 8002 0817 9090 02`. */
export function formatSheba(sheba: string): string {
  return sheba.replace(/\s+/g, "").replace(/(.{4})(?=.)/g, "$1 ").trim();
}

/** A `datetime-local` value (device time) → ISO 8601 with the device offset. */
export function localDateTimeToIso(value: string): string | undefined {
  if (!value) return undefined;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return undefined;
  return parsed.toISOString();
}

export type StepState = "done" | "current" | "todo" | "failed";

export interface TimelineStep {
  key: string;
  label: string;
  hint?: string;
  state: StepState;
}

/** The order's progress, derived only from the server's status fields. */
export function cardTimeline(payment: PaymentItem): TimelineStep[] {
  const submitted = Boolean(payment.has_receipt) || payment.status === "pending_review";
  const reviewed = payment.status === "approved" || payment.status === "rejected";
  const steps: TimelineStep[] = [
    { key: "created", label: "ثبت سفارش", hint: formatDate(payment.created_at), state: "done" },
    {
      key: "receipt",
      label: "ارسال رسید",
      hint: submitted
        ? payment.receipt_submitted_at
          ? formatDate(payment.receipt_submitted_at)
          : undefined
        : "در انتظار رسید شما",
      state: submitted || reviewed ? "done" : "current",
    },
    {
      key: "review",
      label: "بررسی پشتیبانی",
      hint: payment.status === "pending_review" ? "رسید شما در صف بررسی است" : undefined,
      state: reviewed ? "done" : submitted ? "current" : "todo",
    },
  ];
  if (payment.status === "rejected") {
    steps.push({ key: "result", label: "رد شد", hint: payment.review_reason ?? undefined, state: "failed" });
  } else if (payment.status === "cancelled") {
    steps.push({ key: "result", label: "لغو شد", state: "failed" });
  } else {
    steps.push({
      key: "result",
      label: "تأیید و افزودن اعتبار",
      hint: payment.status === "approved" && payment.reviewed_at ? formatDate(payment.reviewed_at) : undefined,
      state: payment.status === "approved" ? "done" : "todo",
    });
  }
  return steps;
}

