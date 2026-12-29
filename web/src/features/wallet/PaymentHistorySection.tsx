import { PaymentItem, PlanOption } from "../../services/api";
import { formatCredits, formatDate, formatMoney, toFa } from "../../lib/format";
import { Chip, Group, Row, SectionTitle, Segmented } from "../../ui/primitives";
import { EmptyState, ErrorState, InlineNote, ListSkeleton } from "../../ui/states";
import { HistoryFilter, PAYMENT_STATUS, planTitle } from "./walletHelpers";

interface PaymentHistorySectionProps {
  loading: boolean;
  error: string | null;
  hasData: boolean;
  onRetry: () => void;
  allPayments: PaymentItem[];
  filteredPayments: PaymentItem[];
  options: PlanOption[];
  historyFilter: HistoryFilter;
  onFilterChange: (filter: HistoryFilter) => void;
}

export function PaymentHistorySection({
  loading,
  error,
  hasData,
  onRetry,
  allPayments,
  filteredPayments,
  options,
  historyFilter,
  onFilterChange,
}: PaymentHistorySectionProps) {
  return (
    <section className="space-y-2.5">
      <SectionTitle
        title="تاریخچهٔ پرداخت‌ها"
        action={
          allPayments.length > 0 ? (
            <Segmented<HistoryFilter>
              ariaLabel="فیلتر پرداخت‌ها"
              value={historyFilter}
              onChange={onFilterChange}
              options={[
                { value: "all", label: "همه" },
                { value: "approved", label: "موفق" },
                { value: "open", label: "در انتظار" },
                { value: "failed", label: "ناموفق" },
              ]}
            />
          ) : undefined
        }
      />
      {loading && !hasData && <ListSkeleton rows={2} />}
      {error && !hasData && (
        <ErrorState compact message={error} onRetry={onRetry} />
      )}
      {hasData && allPayments.length === 0 && (
        <EmptyState
          emblem="capsule"
          title="هنوز پرداختی ثبت نشده است"
          description="پرداخت‌های آنلاین و سوابق خرید شما در این بخش نمایش داده می‌شوند."
        />
      )}
      {hasData && allPayments.length > 0 && filteredPayments.length === 0 && (
        <InlineNote>در این دسته‌بندی تراکنشی ثبت نشده است.</InlineNote>
      )}
      {hasData && filteredPayments.length > 0 && (
        <Group listClassName="stagger">
          {filteredPayments.map((payment: PaymentItem) => {
            const status = PAYMENT_STATUS[payment.status] ?? {
              label: payment.status,
              tone: "neutral" as const,
            };
            return (
              <Row
                key={payment.payment_id}
                icon="wallet"
                title={
                  <span className="flex flex-wrap items-center gap-2">
                    <span>{planTitle(payment, options)}</span>
                    <Chip tone={status.tone}>{status.label}</Chip>
                  </span>
                }
                meta={
                  <>
                    {payment.amount_toman != null && payment.amount_toman > 0 ? (
                      <span className="nums">{formatMoney(payment.amount_toman)}</span>
                    ) : (
                      <span>مبلغ ثبت‌نشده</span>
                    )}
                    {payment.purchased_credits != null && payment.purchased_credits > 0 && (
                      <>
                        {" · "}
                        <span className="nums">{formatCredits(payment.purchased_credits)}</span>
                      </>
                    )}
                    {payment.gateway_ref_id && (
                      <>
                        {" · "}
                        <span className="nums">پیگیری {toFa(payment.gateway_ref_id)}</span>
                      </>
                    )}
                    {payment.payment_channel === "manual" && (
                      <>
                        {" · "}
                        <span>کارت به کارت</span>
                      </>
                    )}
                    {" · "}
                    {formatDate(payment.created_at)}
                    {payment.status === "rejected" && payment.review_reason && (
                      <span className="block text-bad">دلیل رد: {payment.review_reason}</span>
                    )}
                  </>
                }
              />
            );
          })}
        </Group>
      )}
    </section>
  );
}
