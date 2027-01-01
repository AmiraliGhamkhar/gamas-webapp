import { useEffect, useId, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { useToast } from "../../ui/ToastProvider";
import { api } from "../../services/api";
import type { CardTransferDetails, PaymentItem, ReceiptMetadata } from "../../services/contracts";
import { formatMoney, formatNumber, formatSize, toFa } from "../../lib/format";
import { describeError } from "../../lib/useAsync";
import { Button, Chip, Progress } from "../../ui/primitives";
import {
  DEFAULT_RECEIPT_MAX_BYTES,
  RECEIPT_ACCEPT,
  cardTimeline,
  formatCardNumber,
  formatSheba,
  localDateTimeToIso,
  toLatinDigits,
  type StepState,
} from "./cardToCard";

const RECEIPT_TYPES = new Set(RECEIPT_ACCEPT.split(","));

const STEP_STYLE: Record<StepState, string> = {
  done: "border-ok bg-ok text-ink",
  current: "border-brand bg-brandSoft text-brand",
  todo: "border-line bg-surface text-faint",
  failed: "border-bad bg-badSoft text-bad",
};

const STEP_LABEL: Record<StepState, string> = {
  done: "انجام شد",
  current: "مرحلهٔ فعلی",
  todo: "در انتظار",
  failed: "ناموفق",
};

export function PaymentTimeline({ payment }: { payment: PaymentItem }) {
  const steps = cardTimeline(payment);
  return (
    <ol className="space-y-2" aria-label="مراحل پرداخت کارت به کارت">
      {steps.map((step, index) => (
        <li
          key={step.key}
          className="flex items-start gap-2.5"
          aria-current={step.state === "current" ? "step" : undefined}
        >
          <span
            className={`nums mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-[13px] font-semibold ${STEP_STYLE[step.state]}`}
            aria-hidden
          >
            {step.state === "done" ? "✓" : step.state === "failed" ? "✕" : toFa(index + 1)}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block text-xs font-medium text-text">
              {step.label}
              <span className="sr-only"> — {STEP_LABEL[step.state]}</span>
            </span>
            {step.hint && (
              <span
                className={`block text-[13px] leading-5 ${step.state === "failed" ? "text-bad" : "text-faint"}`}
              >
                {step.hint}
              </span>
            )}
          </span>
        </li>
      ))}
    </ol>
  );
}

function CopyField({
  label,
  value,
  display,
  copyLabel,
}: {
  label: string;
  value: string;
  display: string;
  copyLabel: string;
}) {
  const toast = useToast();
  const [copied, setCopied] = useState<"ok" | "fail" | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  const copy = async () => {
    try {
      if (!navigator.clipboard?.writeText) throw new Error("clipboard");
      await navigator.clipboard.writeText(value);
      setCopied("ok");
      toast.success("کپی شد", `${label} در کلیپ‌بورد ذخیره شد.`);
    } catch {
      setCopied("fail");
      toast.error("کپی انجام نشد", `امکان کپی خودکار ${label} وجود نداشت.`);
    }
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setCopied(null), 2500);
  };

  return (
    <div className="flex items-center justify-between gap-3 rounded-field border border-line2 bg-surface px-3 py-2">
      <div className="min-w-0">
        <p className="text-[13px] text-faint">{label}</p>
        <p dir="ltr" className="nums mt-0.5 select-all text-left font-mono text-sm tracking-wide text-text">
          {display}
        </p>
      </div>
      <Button
        variant="ghost"
        icon="copy"
        onClick={() => void copy()}
        className="shrink-0 px-2.5 text-xs"
        aria-label={copyLabel}
      >
        {copied === "ok" ? "کپی شد" : copied === "fail" ? "کپی نشد" : "کپی"}
      </Button>
      <span className="sr-only" role="status" aria-live="polite">
        {copied === "ok" ? `${label} کپی شد` : copied === "fail" ? `کپی ${label} انجام نشد` : ""}
      </span>
    </div>
  );
}

/** Destination card + exact amount for a card-to-card transfer. */
export function CardTransferPanel({
  details,
  amountToman,
}: {
  details: CardTransferDetails;
  amountToman: number;
}) {
  const amountRial = amountToman * 10;
  return (
    <div className="space-y-2" aria-label="مشخصات کارت مقصد">
      <CopyField
        label="شمارهٔ کارت مقصد"
        value={toLatinDigits(details.card_number).replace(/\D/g, "")}
        display={formatCardNumber(details.card_number)}
        copyLabel="کپی شمارهٔ کارت"
      />
      <div className="grid gap-2 sm:grid-cols-2">
        <div className="rounded-field border border-line2 bg-surface px-3 py-2">
          <p className="text-[13px] text-faint">به نام</p>
          <p className="mt-0.5 text-sm font-medium text-text">{details.card_holder}</p>
        </div>
        {details.bank_name && (
          <div className="rounded-field border border-line2 bg-surface px-3 py-2">
            <p className="text-[13px] text-faint">بانک</p>
            <p className="mt-0.5 text-sm font-medium text-text">{details.bank_name}</p>
          </div>
        )}
      </div>
      {details.sheba && (
        <CopyField
          label="شمارهٔ شبا"
          value={details.sheba}
          display={formatSheba(details.sheba)}
          copyLabel="کپی شمارهٔ شبا"
        />
      )}
      <div className="rounded-field border border-brand/35 bg-brandSoft/40 px-3 py-2">
        <p className="text-[13px] text-muted">مبلغ دقیق واریز</p>
        <p className="nums mt-0.5 text-base font-semibold text-text">{formatMoney(amountToman)}</p>
        <p className="nums text-[13px] text-muted">معادل {formatNumber(amountRial)} ریال</p>
      </div>
      <CopyField
        label="مبلغ به ریال"
        value={String(amountRial)}
        display={amountRial.toLocaleString("en-US")}
        copyLabel="کپی مبلغ به ریال"
      />
      <p className="px-1 text-[13px] leading-5 text-faint">
        دقیقاً همین مبلغ را واریز کنید؛ پرداخت با مبلغ متفاوت تأیید نمی‌شود. پس از واریز، تصویر رسید را ارسال کنید.
      </p>
    </div>
  );
}

type UploadState = { phase: "idle" } | { phase: "uploading"; fraction: number } | { phase: "error"; message: string };

/** Receipt picker with preview, client-side checks, progress and optional fields. */
export function ReceiptUploadForm({
  payment,
  maxBytes = DEFAULT_RECEIPT_MAX_BYTES,
  onSubmitted,
}: {
  payment: PaymentItem;
  maxBytes?: number;
  onSubmitted: (updated: PaymentItem) => void;
}) {
  const ids = useId();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [reference, setReference] = useState("");
  const [last4, setLast4] = useState("");
  const [paidAt, setPaidAt] = useState("");
  const [state, setState] = useState<UploadState>({ phase: "idle" });
  const controller = useRef<AbortController | null>(null);
  const readerRef = useRef<FileReader | null>(null);

  useEffect(() => () => controller.current?.abort(), []);

  const pick = (event: ChangeEvent<HTMLInputElement>) => {
    const chosen = event.target.files?.[0] ?? null;
    setPreview(null);
    if (!chosen) {
      setFile(null);
      return;
    }
    if (!RECEIPT_TYPES.has(chosen.type)) {
      setFile(null);
      setState({ phase: "error", message: "فقط تصویر JPG، PNG یا WebP پذیرفته می‌شود." });
      return;
    }
    if (chosen.size > maxBytes) {
      setFile(null);
      setState({ phase: "error", message: `حجم تصویر باید حداکثر ${formatSize(maxBytes)} باشد.` });
      return;
    }
    setFile(chosen);
    setState({ phase: "idle" });
    // A data: URL keeps the preview inside the app's CSP (no blob: images).
    readerRef.current?.abort();
    const reader = new FileReader();
    readerRef.current = reader;
    reader.onload = () => {
      if (readerRef.current === reader && typeof reader.result === "string") {
        setPreview(reader.result);
      }
    };
    reader.readAsDataURL(chosen);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!file || state.phase === "uploading") return;
    const cleanLast4 = toLatinDigits(last4).replace(/\s+/g, "");
    if (cleanLast4 && !/^\d{4}$/.test(cleanLast4)) {
      setState({ phase: "error", message: "چهار رقم آخر کارت را درست وارد کنید." });
      return;
    }
    const metadata: ReceiptMetadata = {
      reference: toLatinDigits(reference).replace(/\s+/g, "") || undefined,
      card_last4: cleanLast4 || undefined,
      paid_at: localDateTimeToIso(paidAt),
    };
    controller.current = new AbortController();
    setState({ phase: "uploading", fraction: 0 });
    try {
      const res = await api.uploadPaymentReceipt(payment.payment_id, file, metadata, {
        onProgress: (fraction) => setState({ phase: "uploading", fraction }),
        signal: controller.current.signal,
      });
      setState({ phase: "idle" });
      onSubmitted(res.payment);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      setState({ phase: "error", message: describeError(err) || "ارسال رسید انجام نشد." });
    }
  };

  const uploading = state.phase === "uploading";
  return (
    <form className="space-y-3" onSubmit={(event) => void submit(event)} aria-label="ارسال رسید پرداخت">
      <div className="space-y-1.5">
        <label htmlFor={`${ids}-file`} className="block text-xs font-medium text-text">
          تصویر رسید (الزامی)
        </label>
        <input
          id={`${ids}-file`}
          type="file"
          accept={RECEIPT_ACCEPT}
          onChange={pick}
          disabled={uploading}
          aria-describedby={`${ids}-file-hint`}
          className="block w-full text-xs text-muted file:ms-3 file:min-h-[44px] file:rounded-field file:border file:border-line2 file:bg-surface2 file:px-3 file:text-xs file:text-text"
        />
        <p id={`${ids}-file-hint`} className="text-[13px] text-faint">
          JPG، PNG یا WebP تا {formatSize(maxBytes)}. تصویر روی سرور به‌صورت خصوصی نگهداری می‌شود.
        </p>
      </div>
      {preview && file && (
        <figure className="overflow-hidden rounded-field border border-line2 bg-surface">
          <img src={preview} alt="پیش‌نمایش رسید انتخاب‌شده" className="max-h-64 w-full object-contain" />
          <figcaption className="px-3 py-1.5 text-[13px] text-faint">
            <span dir="ltr">{file.name}</span> · {formatSize(file.size)}
          </figcaption>
        </figure>
      )}
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="space-y-1">
          <label htmlFor={`${ids}-ref`} className="block text-[13px] text-muted">
            شمارهٔ پیگیری (اختیاری)
          </label>
          <input
            id={`${ids}-ref`}
            dir="ltr"
            inputMode="text"
            maxLength={40}
            value={reference}
            onChange={(e) => setReference(e.target.value)}
            disabled={uploading}
            className="min-h-[44px] w-full rounded-field border border-line2 bg-surface px-3 text-left text-sm text-text"
          />
        </div>
        <div className="space-y-1">
          <label htmlFor={`${ids}-last4`} className="block text-[13px] text-muted">
            ۴ رقم آخر کارت شما (اختیاری)
          </label>
          <input
            id={`${ids}-last4`}
            dir="ltr"
            inputMode="numeric"
            autoComplete="off"
            maxLength={4}
            value={last4}
            onChange={(e) => setLast4(e.target.value)}
            disabled={uploading}
            className="min-h-[44px] w-full rounded-field border border-line2 bg-surface px-3 text-left text-sm text-text"
          />
        </div>
        <div className="space-y-1">
          <label htmlFor={`${ids}-paid`} className="block text-[13px] text-muted">
            زمان واریز (اختیاری)
          </label>
          <input
            id={`${ids}-paid`}
            type="datetime-local"
            dir="ltr"
            value={paidAt}
            onChange={(e) => setPaidAt(e.target.value)}
            disabled={uploading}
            className="min-h-[44px] w-full rounded-field border border-line2 bg-surface px-3 text-left text-sm text-text"
          />
        </div>
      </div>
      {uploading && (
        <div className="space-y-1">
          <Progress value={Math.round(state.fraction * 100)} total={100} label="پیشرفت ارسال رسید" />
          <p className="nums text-[13px] text-muted" aria-live="polite">
            در حال ارسال… {toFa(Math.round(state.fraction * 100))}٪
          </p>
        </div>
      )}
      {state.phase === "error" && (
        <p role="alert" className="text-xs text-bad">
          {state.message}
        </p>
      )}
      <Button type="submit" variant="primary" block icon="send" disabled={!file || uploading}>
        {uploading ? "در حال ارسال رسید…" : "ارسال رسید برای بررسی"}
      </Button>
    </form>
  );
}

const CARD_STATUS: Record<string, { label: string; tone: "neutral" | "brand" | "ok" | "bad" }> = {
  awaiting_payment: { label: "در انتظار رسید", tone: "neutral" },
  pending: { label: "در انتظار رسید", tone: "neutral" },
  pending_review: { label: "در حال بررسی", tone: "brand" },
  approved: { label: "تأییدشده", tone: "ok" },
  rejected: { label: "ردشده", tone: "bad" },
  cancelled: { label: "لغوشده", tone: "neutral" },
};

/** One card-to-card order: status timeline, destination, receipt and actions. */
export function CardOrderPanel({
  payment,
  title,
  details,
  maxBytes,
  busy,
  onChanged,
  onCancel,
  onResubmit,
}: {
  payment: PaymentItem;
  title: string;
  details: CardTransferDetails | null;
  maxBytes?: number;
  busy: boolean;
  onChanged: (updated: PaymentItem) => void;
  onCancel: (paymentId: number) => void;
  onResubmit: (payment: PaymentItem) => void;
}) {
  const status = CARD_STATUS[payment.status] ?? { label: payment.status, tone: "neutral" as const };
  const awaitingReceipt = payment.can_upload_receipt ?? payment.status === "awaiting_payment";
  return (
    <section
      className="space-y-3 rounded-card border border-line bg-surface2 p-3"
      aria-label={`سفارش کارت به کارت #${toFa(payment.payment_id)}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium text-text">{title}</span>
          <Chip tone={status.tone}>{status.label}</Chip>
          <Chip tone="neutral">کارت به کارت</Chip>
        </div>
        <span className="nums text-[13px] text-faint">سفارش #{toFa(payment.payment_id)}</span>
      </div>

      <PaymentTimeline payment={payment} />

      {payment.status === "rejected" && (
        <div role="alert" className="rounded-field border border-bad/35 bg-badSoft/40 px-3 py-2">
          <p className="text-xs font-semibold text-bad">رسید این سفارش رد شد</p>
          {payment.review_reason && (
            <p className="mt-1 text-xs leading-6 text-text">دلیل: {payment.review_reason}</p>
          )}
          <p className="mt-1 text-[13px] text-muted">
            اعتباری بابت این سفارش افزوده نشد. اگر مبلغ را واریز کرده‌اید، رسید درست را دوباره ارسال کنید.
          </p>
        </div>
      )}

      {awaitingReceipt && details && <CardTransferPanel details={details} amountToman={payment.amount_toman} />}
      {awaitingReceipt && !details && (
        <p className="text-xs text-muted">
          مشخصات کارت مقصد در حال حاضر در دسترس نیست؛ لطفاً با پشتیبانی تماس بگیرید یا سفارش را لغو کنید.
        </p>
      )}
      {awaitingReceipt && <ReceiptUploadForm payment={payment} maxBytes={maxBytes} onSubmitted={onChanged} />}

      {payment.status === "pending_review" && (
        <div className="rounded-field border border-line2 bg-surface px-3 py-2 text-[13px] leading-6 text-muted">
          <p>رسید شما ثبت شد و پس از بررسی، اعتبار به کیف پول افزوده می‌شود.</p>
          <p className="nums">
            مبلغ: {formatMoney(payment.amount_toman)}
            {payment.receipt_reference ? (
              <>
                {" · پیگیری "}
                <span dir="ltr">{payment.receipt_reference}</span>
              </>
            ) : null}
            {payment.receipt_card_last4 ? (
              <>
                {" · کارت "}
                <span dir="ltr">****{payment.receipt_card_last4}</span>
              </>
            ) : null}
          </p>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {payment.can_cancel && (
          <Button variant="danger" disabled={busy} onClick={() => onCancel(payment.payment_id)} className="text-xs">
            لغو سفارش
          </Button>
        )}
        {payment.can_resubmit && (
          <Button variant="primary" icon="refresh" disabled={busy} onClick={() => onResubmit(payment)}>
            {busy ? "در حال ثبت…" : "ارسال مجدد رسید"}
          </Button>
        )}
      </div>
    </section>
  );
}
