import { useEffect, useId, useState, type FormEvent } from "react";
import { api, type AdminPaymentItem } from "../../services/api";
import { describeError, useAsync } from "../../lib/useAsync";
import { formatCredits, formatDate, formatNumber, toFa } from "../../lib/format";
import { Button, Chip, ScreenHeader, SectionTitle, Segmented } from "../../ui/primitives";
import { EmptyState, ErrorState, InlineNote, TableRowsSkeleton } from "../../ui/states";

type StatusFilter = "" | "pending_review" | "approved" | "rejected";

const STATUS_LABEL: Record<string, string> = {
  awaiting_payment: "در انتظار رسید",
  pending_review: "در انتظار بررسی",
  pending: "در انتظار بررسی",
  approved: "تأییدشده",
  rejected: "ردشده",
  cancelled: "لغوشده",
  processing: "در درگاه",
  failed: "ناموفق",
  expired: "منقضی",
  verification_failed: "نیازمند استعلام",
};

/** Encodes a fetched receipt as a data: URL, which the app's CSP allows for images. */
async function blobToDataUrl(blob: Blob): Promise<string> {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  // The admin endpoint only ever serves re-encoded JPEG receipts.
  return `data:image/jpeg;base64,${btoa(binary)}`;
}

/**
 * The private receipt image, fetched with the admin session through the
 * admin-only endpoint. It is never linked by a public path.
 */
function ReceiptViewer({ paymentId, onClose }: { paymentId: number; onClose: () => void }) {
  const [src, setSrc] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.admin
      .paymentReceipt(paymentId, controller.signal)
      .then(({ blob }) => blobToDataUrl(blob))
      .then((url) => {
        if (!controller.signal.aborted) setSrc(url);
      })
      .catch((err) => {
        if (!controller.signal.aborted) setError(describeError(err) || "تصویر رسید در دسترس نیست.");
      });
    return () => controller.abort();
  }, [paymentId]);

  return (
    <figure className="space-y-2 rounded-field border border-line2 bg-surface p-2" aria-live="polite">
      {!src && !error && <p className="px-1 text-[13px] text-muted">در حال بارگیری رسید…</p>}
      {error && (
        <p role="alert" className="px-1 text-[13px] text-bad">
          {error}
        </p>
      )}
      {src && (
        <img
          src={src}
          alt={`رسید پرداخت #${toFa(paymentId)}`}
          className="max-h-[480px] w-full rounded-field object-contain"
        />
      )}
      <figcaption className="flex justify-end">
        <Button variant="ghost" onClick={onClose} className="text-xs">
          بستن رسید
        </Button>
      </figcaption>
    </figure>
  );
}

function RejectForm({
  paymentId,
  busy,
  onSubmit,
  onCancel,
}: {
  paymentId: number;
  busy: boolean;
  onSubmit: (reason: string) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const [reason, setReason] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (reason.trim()) onSubmit(reason.trim());
  };
  return (
    <form className="w-full space-y-2" onSubmit={submit} aria-label={`رد پرداخت #${toFa(paymentId)}`}>
      <label htmlFor={id} className="block text-[13px] text-muted">
        دلیل رد (برای کاربر نمایش داده می‌شود)
      </label>
      <textarea
        id={id}
        required
        maxLength={400}
        rows={2}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        className="w-full rounded-field border border-line2 bg-surface px-3 py-2 text-sm text-text"
      />
      <div className="flex gap-2">
        <Button type="submit" variant="danger" icon="close" disabled={busy || !reason.trim()}>
          {busy ? "در حال ثبت…" : "ثبت رد"}
        </Button>
        <Button variant="ghost" onClick={onCancel} disabled={busy}>
          انصراف
        </Button>
      </div>
    </form>
  );
}

/**
 * Payment operations driven by the web administration API. Review is
 * restricted to manual receipts in a reviewable state; the server refuses
 * anything else with 409, and every decision is audited with the acting
 * session's id.
 */
export function AdminPaymentsPage() {
  const [status, setStatus] = useState<StatusFilter>("");
  const payments = useAsync(() => api.admin.payments(status, 25, 0), [status]);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [viewing, setViewing] = useState<number | null>(null);
  const [rejecting, setRejecting] = useState<number | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const review = async (item: AdminPaymentItem, approved: boolean, reason = "") => {
    if (busyId !== null) return;
    setBusyId(item.payment_id);
    setNote(null);
    setError(null);
    try {
      await api.admin.reviewPayment(item.payment_id, approved, reason);
      setNote(
        approved
          ? `پرداخت #${toFa(item.payment_id)} تأیید شد و اعتبار افزوده شد.`
          : `پرداخت #${toFa(item.payment_id)} رد شد.`,
      );
      setRejecting(null);
      payments.reload();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusyId(null);
    }
  };

  const data = payments.data;
  const items = data?.payments ?? [];
  const reviewable = (item: AdminPaymentItem) =>
    item.payment_channel === "manual" &&
    (item.status === "pending_review" || item.status === "pending") &&
    item.has_receipt;

  const tone = (value: string) =>
    value === "approved" ? ("ok" as const)
    : value === "rejected" || value === "failed" ? ("bad" as const)
    : value === "pending_review" || value === "pending" ? ("brand" as const)
    : ("neutral" as const);

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="پرداخت‌ها"
        subtitle="اینجا فقط رسیدهای کارت‌به‌کارت بررسی می‌شوند؛ پرداخت‌های آنلاین خودکار ثبت می‌شوند"
        actions={
          <Segmented
            ariaLabel="فیلتر وضعیت پرداخت"
            value={status}
            onChange={setStatus}
            options={[
              { value: "", label: "همه" },
              { value: "pending_review", label: "در انتظار" },
              { value: "approved", label: "تأییدشده" },
              { value: "rejected", label: "ردشده" },
            ]}
          />
        }
      />

      {note && <InlineNote>{note}</InlineNote>}
      {error && (
        <InlineNote>
          <span role="alert" className="text-bad">{error}</span>
        </InlineNote>
      )}

      {payments.loading && !data && <TableRowsSkeleton rows={5} />}
      {payments.error && !data && (
        <ErrorState message={payments.error} onRetry={payments.reload} />
      )}
      {data && items.length === 0 && (
        <EmptyState
          emblem="chart"
          title="پرداختی در این وضعیت نیست"
          description="پرداخت‌های تازه به‌محض ثبت رسید اینجا دیده می‌شوند."
        />
      )}
      {items.length > 0 && (
        <section className="space-y-2.5">
          <SectionTitle
            title={`${toFa(data?.total ?? 0)} پرداخت`}
            hint={`${toFa(data?.pending_review ?? 0)} مورد در انتظار بررسی`}
          />
          {items.map((item) => (
            <article
              key={item.payment_id}
              className="flex flex-wrap items-center gap-3 rounded-card border border-line bg-surface px-4 py-3"
              aria-label={`پرداخت #${toFa(item.payment_id)}`}
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="nums text-sm font-medium text-text" dir="ltr">
                    #{item.payment_id}
                  </span>
                  <Chip tone={tone(item.status)}>{STATUS_LABEL[item.status] ?? item.status}</Chip>
                  <Chip tone="neutral">
                    {item.payment_channel === "manual" ? "کارت به کارت" : "درگاه"}
                  </Chip>
                  {item.has_receipt && <Chip tone="neutral">رسید</Chip>}
                  {item.resubmission_of && (
                    <Chip tone="neutral">ارسال مجدد #{toFa(item.resubmission_of)}</Chip>
                  )}
                </div>
                <p className="text-[13px] text-faint">
                  کاربر <span className="nums">{toFa(item.user_id)}</span> · طرح{" "}
                  <span className="nums" dir="ltr">{item.plan_code}</span> ·{" "}
                  {formatNumber(item.purchased_price)} تومان
                  {item.amount_rial ? ` (${formatNumber(item.amount_rial)} ریال)` : ""} برای{" "}
                  {formatCredits(item.purchased_credits)}
                </p>
                {item.payment_channel === "manual" && item.has_receipt && (
                  <p className="text-[13px] text-muted">
                    {item.receipt_submitted_at ? `ارسال رسید: ${formatDate(item.receipt_submitted_at)}` : "رسید ثبت شده"}
                    {item.receipt_reference && (
                      <>
                        {" · پیگیری "}
                        <span dir="ltr" className="nums">{item.receipt_reference}</span>
                      </>
                    )}
                    {item.receipt_card_last4 && (
                      <>
                        {" · کارت پرداخت‌کننده "}
                        <span dir="ltr" className="nums">****{item.receipt_card_last4}</span>
                      </>
                    )}
                    {item.receipt_paid_at && ` · زمان واریز: ${formatDate(item.receipt_paid_at)}`}
                  </p>
                )}
                {item.review_reason && (
                  <p className="text-[13px] text-muted">دلیل: {item.review_reason}</p>
                )}
              </div>
              <div className="flex flex-wrap gap-2">
                {item.payment_channel === "manual" && item.has_receipt && (
                  <Button
                    variant="secondary"
                    icon="doc"
                    aria-expanded={viewing === item.payment_id}
                    onClick={() => setViewing(viewing === item.payment_id ? null : item.payment_id)}
                  >
                    {viewing === item.payment_id ? "پنهان کردن رسید" : "مشاهدهٔ رسید"}
                  </Button>
                )}
                {reviewable(item) && rejecting !== item.payment_id && (
                  <>
                    <Button
                      variant="primary"
                      icon="check"
                      disabled={busyId !== null}
                      onClick={() => void review(item, true)}
                    >
                      {busyId === item.payment_id ? "در حال ثبت…" : "تأیید"}
                    </Button>
                    <Button
                      variant="danger"
                      icon="close"
                      disabled={busyId !== null}
                      onClick={() => setRejecting(item.payment_id)}
                    >
                      رد
                    </Button>
                  </>
                )}
              </div>
              {viewing === item.payment_id && (
                <div className="w-full">
                  <ReceiptViewer paymentId={item.payment_id} onClose={() => setViewing(null)} />
                </div>
              )}
              {rejecting === item.payment_id && reviewable(item) && (
                <RejectForm
                  paymentId={item.payment_id}
                  busy={busyId !== null}
                  onSubmit={(reason) => void review(item, false, reason)}
                  onCancel={() => setRejecting(null)}
                />
              )}
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
