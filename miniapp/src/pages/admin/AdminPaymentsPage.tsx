import { useState } from "react";
import { api, type AdminPaymentItem } from "../../services/api";
import { describeError, useAsync } from "../../lib/useAsync";
import { toFa } from "../../lib/format";
import { Button, Chip, ScreenHeader, SectionTitle, Segmented } from "../../ui/primitives";
import { EmptyState, ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

type StatusFilter = "" | "pending_review" | "approved" | "rejected";

/**
 * Payment operations: the same state machine the bot admin uses. Review is
 * restricted to manual receipts in a reviewable state — the server refuses
 * anything else with 409, and every decision is audited with the acting
 * session's id.
 */
export function AdminPaymentsPage() {
  const [status, setStatus] = useState<StatusFilter>("");
  const payments = useAsync(() => api.admin.payments(status, 25, 0), [status]);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const review = async (item: AdminPaymentItem, approved: boolean) => {
    if (busyId !== null) return;
    setBusyId(item.payment_id);
    setNote(null);
    setError(null);
    try {
      let reason = "";
      if (!approved) {
        reason = window.prompt("دلیل رد پرداخت:")?.trim() ?? "";
        if (!reason) {
          setNote("رد پرداخت بدون دلیل ثبت نشد.");
          return;
        }
      }
      await api.admin.reviewPayment(item.payment_id, approved, reason);
      setNote(
        approved
          ? `پرداخت #${toFa(item.payment_id)} تأیید شد.`
          : `پرداخت #${toFa(item.payment_id)} رد شد.`,
      );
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
        subtitle="فقط رسید دستی قابل بررسی است؛ وضعیت درگاه از مسیر خودش ثبت می‌شود"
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
      {error && <InlineNote>{error}</InlineNote>}

      {payments.loading && !data && <ListSkeleton rows={5} />}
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
            <div
              key={item.payment_id}
              className="flex flex-wrap items-center gap-3 rounded-card border border-line bg-surface px-4 py-3"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="nums text-sm font-medium text-text" dir="ltr">
                    #{item.payment_id}
                  </span>
                  <Chip tone={tone(item.status)}>{item.status}</Chip>
                  <Chip tone="neutral">{item.payment_channel}</Chip>
                  {item.has_receipt && <Chip tone="neutral">رسید</Chip>}
                </div>
                <p className="text-[11px] text-faint">
                  کاربر <span className="nums">{toFa(item.user_id)}</span> · طرح{" "}
                  <span className="nums" dir="ltr">{item.plan_code}</span> ·{" "}
                  {toFa(item.purchased_price)} تومان برای{" "}
                  {toFa(Math.round(item.purchased_seconds / 3600))} ساعت
                </p>
                {item.review_reason && (
                  <p className="text-[11px] text-muted">دلیل: {item.review_reason}</p>
                )}
              </div>
              {reviewable(item) && (
                <div className="flex gap-2">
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
                    onClick={() => void review(item, false)}
                  >
                    رد
                  </Button>
                </div>
              )}
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
