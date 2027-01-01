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
 * good data on screen while it refreshes; the tab does not blink to a skeleton.
 */
export interface UseAsyncOptions {
  /** Optional cache key enabling stale-while-revalidate & in-flight deduplication. */
  cacheKey?: string;
  /** How long a cached entry is served fresh without refetching (default 15s). */
  ttlMs?: number;
}

interface CacheEntry {
  value: unknown;
  expiresAt: number;
}

const MAX_CACHE_ENTRIES = 64;
const _cache = new Map<string, CacheEntry>();
const _inflight = new Map<string, Promise<unknown>>();

function readCache<T>(key: string): { hit: boolean; fresh: boolean; value: T | null } {
  const entry = _cache.get(key);
  if (!entry) return { hit: false, fresh: false, value: null };
  return { hit: true, fresh: Date.now() < entry.expiresAt, value: entry.value as T };
}

function writeCache(key: string, value: unknown, ttlMs: number): void {
  if (_cache.size >= MAX_CACHE_ENTRIES && !_cache.has(key)) {
    const oldest = _cache.keys().next().value;
    if (oldest !== undefined) _cache.delete(oldest);
  }
  _cache.set(key, { value, expiresAt: Date.now() + ttlMs });
}

let _cacheEpoch = 0;

/** Drop cached entries (all entries, or those starting with `prefix`). */
export function invalidateAsyncCache(prefix?: string): void {
  _cacheEpoch += 1;
  if (!prefix) {
    _cache.clear();
    _inflight.clear();
    return;
  }
  for (const key of Array.from(_cache.keys())) {
    if (key.startsWith(prefix)) _cache.delete(key);
  }
  for (const key of Array.from(_inflight.keys())) {
    if (key.startsWith(prefix)) _inflight.delete(key);
  }
}

export function useAsync<T>(
  loader: () => Promise<T>,
  deps: readonly unknown[] = [],
  options?: UseAsyncOptions,
): AsyncState<T> {
  const cacheKey = options?.cacheKey;
  const ttlMs = options?.ttlMs ?? 15_000;
  const initial = cacheKey ? readCache<T>(cacheKey) : null;

  const [data, setData] = useState<T | null>(initial?.hit ? initial.value : null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<number | null>(null);
  const [loading, setLoading] = useState(!initial?.fresh);
  const [nonce, setNonce] = useState(0);
  const runRef = useRef(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  // Every call site passes primitive deps (ids, filters), so the serialized
  // key is exactly equivalent to spreading them — and it lets the effect
  // avoid a spread element, which the hook lint rules cannot verify.
  const depsKey = JSON.stringify(deps);

  const reload = useCallback(() => {
    if (cacheKey) _cache.delete(cacheKey);
    setNonce((n) => n + 1);
  }, [cacheKey]);

  useEffect(() => {
    const run = ++runRef.current;
    let alive = true;
    const force = nonce > 0;
    const cached = cacheKey && !force ? readCache<T>(cacheKey) : null;
    if (cached?.hit) {
      setData(cached.value);
      if (cached.fresh) {
        setError(null);
        setStatus(null);
        setLoading(false);
        return () => {
          alive = false;
        };
      }
    }

    setLoading(!cached?.hit);
    setError(null);
    setStatus(null);

    const epoch = _cacheEpoch;
    let pending: Promise<T>;
    if (cacheKey && !force && _inflight.has(cacheKey)) {
      pending = _inflight.get(cacheKey) as Promise<T>;
    } else {
      pending = loaderRef.current();
      if (cacheKey) {
        _inflight.set(cacheKey, pending);
        pending
          .finally(() => {
            if (_inflight.get(cacheKey) === pending) _inflight.delete(cacheKey);
          })
          .catch(() => {});
      }
    }

    pending
      .then((result) => {
        if (cacheKey && epoch === _cacheEpoch) writeCache(cacheKey, result, ttlMs);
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
  }, [depsKey, nonce, cacheKey, ttlMs]);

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
