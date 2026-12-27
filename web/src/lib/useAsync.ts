import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../services/apiClient";

export interface AsyncState<T> {
  data: T | null;
  error: string | null;
  /** HTTP status of the failure, when it came from the API. */
  status: number | null;
  loading: boolean;
  reload: () => void;
}

/**
 * One loader, four honest states (loading, ready, empty-by-data, error).
 *
 * A stale response can never overwrite a newer one, and a reload keeps the last
 * good data on screen while it refreshes — the tab does not blink to a skeleton.
 */
export function useAsync<T>(
  loader: () => Promise<T>,
  deps: readonly unknown[] = [],
): AsyncState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [nonce, setNonce] = useState(0);
  const runRef = useRef(0);

  const reload = useCallback(() => setNonce((n) => n + 1), []);

  useEffect(() => {
    const run = ++runRef.current;
    let alive = true;
    setLoading(true);
    setError(null);
    setStatus(null);
    loader()
      .then((result) => {
        if (!alive || run !== runRef.current) return;
        setData(result);
      })
      .catch((err: unknown) => {
        if (!alive || run !== runRef.current) return;
        setError(describeError(err));
        setStatus(err instanceof ApiError ? err.status : null);
      })
      .finally(() => {
        if (!alive || run !== runRef.current) return;
        setLoading(false);
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, nonce]);

  return { data, error, status, loading, reload };
}

const NETWORK_MESSAGE =
  "اتصال به سرور برقرار نشد؛ اینترنت خود را بررسی کنید و دوباره تلاش کنید.";
const INVALID_RESPONSE_MESSAGE =
  "سرور گاماس پاسخ معتبری نداد؛ کمی بعد دوباره تلاش کنید.";

/** Server error strings the API can return, spoken in Persian to the user. */
const API_MESSAGES: Record<string, string> = {
  "insufficient points": "امتیاز شما برای این جایزه کافی نیست.",
  "usage limit reached": "سقف استفاده از این جایزه رسیده است.",
  "invalid or disabled reward_code": "این جایزه در دسترس نیست.",
  redemption_failed: "تبدیل امتیاز انجام نشد؛ چیزی از حساب شما کم نشد.",
  redemption_not_completed: "تبدیل امتیاز انجام نشد.",
  "invalid payload": "درخواست معتبر نبود؛ دوباره تلاش کنید.",
  "not found": "این مورد دیگر در دسترس نیست.",
  forbidden: "دسترسی به این بخش برای حساب شما باز نیست.",
  // Web session authentication (API_CONTRACT.md § Web sessions).
  invalid_credentials: "ایمیل یا گذرواژه درست نیست.",
  invalid_email: "ایمیل واردشده معتبر نیست.",
  weak_password: "گذرواژه باید حداقل ۸ نویسه باشد.",
  email_taken: "با این ایمیل قبلاً حسابی ساخته شده است.",
  locked: "به دلیل تلاش‌های ناموفق، ورود موقتاً قفل شده است؛ کمی بعد دوباره تلاش کنید.",
  user_banned: "دسترسی این حساب محدود شده است؛ برای پیگیری با پشتیبانی گاماس در تماس باشید.",
  invalid_code: "کد واردشده درست یا معتبر نیست.",
  invalid_token: "پیوند بازیابی معتبر نیست یا منقضی شده است.",
  delivery_unavailable: "ارسال کد تأیید اکنون در دسترس نیست؛ بعداً تلاش کنید.",
  rate_limited:
    "تعداد درخواست‌ها بیش از حد مجاز است؛ کمی صبر کنید و دوباره تلاش کنید.",
  csrf: "درخواست تأیید نشد؛ صفحه را تازه کنید و دوباره تلاش کنید.",
  // Web payment gateway (API_CONTRACT.md § Web payments).
  payment_gateway_unavailable:
    "درگاه پرداخت آنلاین در حال حاضر فعال نیست؛ لطفاً بعداً دوباره تلاش کنید.",
  invalid_plan: "بستهٔ انتخاب‌شده معتبر یا فعال نیست.",
  open_payment_exists:
    "یک سفارش باز در حساب شما وجود دارد؛ ابتدا وضعیت آن را تعیین تکلیف یا لغو کنید.",
  gateway_request_failed:
    "اتصال به درگاه بانکی برقرار نشد؛ مبلغی کسر نشده است، دوباره تلاش کنید.",
  payment_not_cancellable: "این سفارش دیگر قابل لغو نیست.",
  verification_failed:
    "استعلام وضعیت پرداخت از درگاه موقتاً ناموفق بود؛ کمی بعد دوباره استعلام بگیرید.",
  idempotency_conflict: "کلید یکتای درخواست با بستهٔ دیگری استفاده شده است؛ دوباره تلاش کنید.",
  client_price_forbidden: "مبلغ و اعتبار فقط توسط سرور تعیین می‌شود.",
  // Card-to-card receipts (API_CONTRACT.md § Card-to-card payments).
  card_payment_unavailable: "پرداخت کارت به کارت در حال حاضر فعال نیست.",
  invalid_method: "روش پرداخت انتخاب‌شده معتبر نیست.",
  invalid_resubmission: "ارسال مجدد فقط برای سفارش ردشدهٔ همین بسته ممکن است.",
  receipt_required: "تصویر رسید را انتخاب کنید.",
  receipt_too_large: "حجم تصویر رسید بیش از حد مجاز است.",
  unsupported_receipt_type: "فقط تصویر JPG، PNG یا WebP پذیرفته می‌شود.",
  unsupported_media_type: "فقط تصویر JPG، PNG یا WebP پذیرفته می‌شود.",
  invalid_receipt_image: "فایل انتخاب‌شده تصویر معتبری نیست؛ تصویر دیگری از رسید بفرستید.",
  invalid_upload: "ارسال فایل کامل نشد؛ دوباره تلاش کنید.",
  incomplete_upload: "ارسال فایل کامل نشد؛ دوباره تلاش کنید.",
  invalid_reference: "شمارهٔ پیگیری فقط می‌تواند شامل ۴ تا ۴۰ رقم یا حرف لاتین باشد.",
  invalid_card_last4: "چهار رقم آخر کارت را درست وارد کنید.",
  invalid_paid_at: "زمان پرداخت معتبر نیست؛ زمان واریز باید در ۳۰ روز گذشته باشد.",
  duplicate_receipt: "این رسید قبلاً برای سفارش دیگری ثبت شده است.",
  receipt_not_accepted: "این سفارش دیگر رسید تازه نمی‌پذیرد.",
  not_card_payment: "این سفارش کارت به کارت نیست.",
  receipt_not_found: "تصویر رسید در دسترس نیست.",
  // Booklet jobs, question generation and editing (API_CONTRACT.md § Jobs, § Editor).
  insufficient_balance: "اعتبار کافی نیست. لطفاً اعتبار حساب را افزایش دهید.",
  queue_capacity: "ظرفیت صف پردازش پر است؛ کمی بعد دوباره تلاش کنید.",
  no_source_sections: "این بسته هنوز منبعی ندارد؛ ابتدا متن یا فایل درس را اضافه کنید.",
  source_too_large: "منبع انتخاب‌شده برای یک درخواست بیش از حد بزرگ است؛ بخش‌های کمتری را انتخاب کنید.",
  unknown_section: "بخش انتخاب‌شده دیگر در جزوه وجود ندارد؛ صفحه را تازه کنید.",
  question_limit: "تعداد سؤال‌های این بسته به سقف مجاز رسیده است.",
  booklet_not_editable: "این جزوه هنوز ساختار قابل ویرایش ندارد.",
  payload_too_large: "حجم درخواست بیش از حد مجاز است.",
};

export function describeError(err: unknown): string {
  if (err instanceof ApiError) {
    // The server's machine code speaks first: a wrong password is not a dead
    // session, and a delivery outage is not a generic server error.
    const byCode = err.code ? API_MESSAGES[err.code] : undefined;
    if (byCode) return byCode;
    // Transport and protocol failures carry no HTTP status, so the status
    // checks below never see them; the reader still gets an honest Persian
    // sentence instead of the machine kind ("network", "csrf_required", ...).
    if (err.kind === "network") return NETWORK_MESSAGE;
    if (err.kind === "invalid_response") return INVALID_RESPONSE_MESSAGE;
    if (err.kind === "csrf_required") return API_MESSAGES.csrf;
    if (err.status === 401) return "نشست شما به پایان رسیده است؛ دوباره وارد شوید.";
    if (err.status === 403) return "دسترسی به این بخش برای حساب شما باز نیست.";
    if (err.status === 404) return "این مورد دیگر در دسترس نیست.";
    if (err.status === 429) return API_MESSAGES.locked;
    if (err.status !== null && err.status >= 500) return "سرور گاماس پاسخ نداد؛ کمی بعد دوباره تلاش کنید.";
    return API_MESSAGES[err.message] ?? err.message ?? "";
  }
  // A fetch that never reached the server throws TypeError with a browser-
  // specific English message; the user reads Persian, never "Failed to fetch".
  const raw = err instanceof Error ? err.message : "";
  if (
    err instanceof TypeError ||
    /failed to fetch|networkerror|network error|fetch failed/i.test(raw)
  ) {
    return NETWORK_MESSAGE;
  }
  if (raw) return raw;
  return "خطای نامشخص؛ دوباره تلاش کنید.";
}
