import { useMemo, useState } from "react";
import {
  api,
  MeResponse,
  PaymentItem,
  PlanOption,
} from "../../services/api";
import { formatDate, formatMoney, formatNumber, splitCredit, toFa } from "../../lib/format";
import { describeError, useAsync } from "../../lib/useAsync";
import { openExternal } from "../../lib/share";
import {
  Banner,
  Button,
  Chip,
  Group,
  Row,
  ScreenHeader,
  SectionTitle,
} from "../../ui/primitives";
import { EmptyState, ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

const PAYMENT_STATUS: Record<string, { label: string; tone: "neutral" | "brand" | "ok" | "bad" }> = {
  approved: { label: "تأییدشده", tone: "ok" },
  pending: { label: "در انتظار پرداخت", tone: "neutral" },
  awaiting_payment: { label: "در انتظار پرداخت", tone: "neutral" },
  pending_review: { label: "در انتظار بررسی", tone: "brand" },
  rejected: { label: "ردشده", tone: "bad" },
  canceled: { label: "لغوشده", tone: "neutral" },
  cancelled: { label: "لغوشده", tone: "neutral" },
};

function planLabel(plan: PlanOption): string {
  return `بستهٔ ${toFa(plan.hours)} ساعته`;
}

function validityLabel(days: number | null): string {
  if (days === null || days === undefined) return "بدون انقضا";
  return `اعتبار ${toFa(days)} روزه`;
}

/**
 * Credits, subscription and the payment ledger. Prices and statuses come
 * verbatim from the API — nothing is computed or granted here, and no
 * purchase is ever fabricated client-side.
 */
export function WalletPage() {
  const me = useAsync<MeResponse>(api.getMe, []);
  const plan = useAsync(api.getPlan, []);
  const plans = useAsync(api.getPlans, []);
  const pays = useAsync(api.getPayments, []);
  const sub = useAsync(api.getSubscription, []);
  const [selectedPlan, setSelectedPlan] = useState<string | null>(null);

  const options = plans.data?.plans ?? [];
  const chosenPlan: PlanOption | null = useMemo(() => {
    if (!options.length) return null;
    return options.find((p) => p.code === selectedPlan) ?? options[0];
  }, [options, selectedPlan]);

  if (me.loading && !me.data) return <ListSkeleton rows={3} />;
  if (!me.data) {
    return (
      <div className="space-y-4">
        <ScreenHeader title="کیف پول" />
        <ErrorState message={me.error ?? "خطای نامشخص"} onRetry={me.reload} />
      </div>
    );
  }

  const credit = splitCredit(me.data.credit_seconds);
  const unlimited = Boolean(plan.data?.unlimited);
  const currentPlan = plan.data?.plan ?? null;

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="کیف پول"
        subtitle="اعتبار، اشتراک و تاریخچهٔ پرداخت‌های شما"
      />

      <Banner>
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs text-paper/70">اعتبار گاماس</p>
            <p className="mt-1.5 flex items-baseline gap-1.5">
              <span className="nums text-[30px] font-semibold leading-none text-paper">
                {unlimited ? "نامحدود" : credit.value}
              </span>
              {!unlimited && (
                <span className="text-xs text-paper/70">
                  {credit.unit}
                  {credit.rest ? ` و ${credit.rest}` : ""}
                </span>
              )}
            </p>
          </div>
          {unlimited && <Chip tone="brand">ویژه</Chip>}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-x-2.5 gap-y-1 pb-1.5 text-[11px] text-paper/70">
          <span>
            امتیاز پاداش:{" "}
            <span className="nums">{formatNumber(me.data.reward_points)}</span>
          </span>
          <span aria-hidden>·</span>
          <span>
            {unlimited
              ? "اعتبار نامحدود"
              : plan.data?.expires_at
                ? `فعال تا ${formatDate(plan.data.expires_at)}`
                : "بدون انقضا"}
          </span>
        </div>
      </Banner>

      {/* Current plan + subscription gate, straight from the API. */}
      <Group title="اشتراک فعلی">
        {plan.loading && !plan.data && <ListSkeleton rows={1} />}
        {plan.error && !plan.data && (
          <ErrorState compact message={plan.error} onRetry={plan.reload} />
        )}
        {plan.data && (
          <Row
            icon="clock"
            title={
              unlimited
                ? "اشتراک نامحدود"
                : currentPlan
                  ? planLabel({
                      code: currentPlan.code ?? "",
                      hours: currentPlan.hours ?? 0,
                      price: currentPlan.price ?? 0,
                      original_price: currentPlan.original_price,
                      validity_days: currentPlan.validity_days,
                    })
                  : "بدون بستهٔ فعال"
            }
            meta={
              currentPlan
                ? `${validityLabel(currentPlan.validity_days)} · خریداری‌شده در ${formatDate(currentPlan.purchased_at)}`
                : "در حال حاضر بسته‌ای فعال ندارید."
            }
          />
        )}
        {sub.data?.required && sub.data.required_channel && (
          <Row
            icon="lock"
            title={`عضویت در ${sub.data.required_channel}`}
            meta="برای استفاده از امکانات، عضویت در کانال لازم است."
            trailing={<span className="text-[11px] text-brand">مشاهده</span>}
            onClick={() => sub.data?.channel_url && openExternal(sub.data.channel_url)}
          />
        )}
      </Group>

      {/* Purchase options: server-priced catalog. */}
      <section className="space-y-2.5">
        <SectionTitle
          title="بسته‌های اعتبار"
          hint="قیمت‌ها همان چیزی است که سرور گاماس اعلام می‌کند."
        />
        {plans.loading && !plans.data && <ListSkeleton rows={1} />}
        {plans.error && !plans.data && (
          <ErrorState compact message={plans.error} onRetry={plans.reload} />
        )}
        {!plans.loading && !plans.error && options.length === 0 && (
          <EmptyState
            emblem="capsule"
            title="فروش اشتراک در حال حاضر فعال نیست"
            description="به‌زودی بسته‌های اعتبار در همین بخش نمایش داده می‌شوند."
          />
        )}
        {options.length > 0 && (
          <div className="space-y-3">
            <div
              className="divide-y divide-line2 overflow-hidden rounded-card border border-line bg-surface2"
              role="radiogroup"
              aria-label="بسته‌های اعتبار"
            >
              {options.map((option) => {
                const active = chosenPlan?.code === option.code;
                return (
                  <button
                    key={option.code}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    onClick={() => setSelectedPlan(option.code)}
                    className={`pressable flex w-full items-center gap-3 px-3 py-3 text-right transition-colors ${
                      active ? "bg-brandSoft" : "hover:bg-surface3"
                    }`}
                  >
                    <span
                      className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border ${
                        active ? "border-brand bg-brand text-brandInk" : "border-line"
                      }`}
                      aria-hidden
                    >
                      {active && (
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3">
                          <path d="M5 12.5l4.5 4.5L19 7.5" />
                        </svg>
                      )}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block text-sm font-medium text-text">
                        {planLabel(option)}
                      </span>
                      <span className="mt-0.5 block text-[11px] text-faint">
                        {validityLabel(option.validity_days)}
                      </span>
                    </span>
                    <span className="shrink-0 text-left">
                      <span className="nums block text-sm font-semibold text-text">
                        {formatMoney(option.price)} تومان
                      </span>
                      {option.original_price && option.original_price > option.price && (
                        <span className="nums block text-[10px] text-faint line-through">
                          {formatMoney(option.original_price)}
                        </span>
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
            {/* The API contract has no web payment creation route yet; the
                client never fabricates one or routes purchase through a bot. */}
            <InlineNote>
              پرداخت آنلاین هنوز در نسخهٔ وب فعال نشده است. قیمت‌ها و وضعیت پرداخت‌ها
              دقیقاً از سرور خوانده می‌شوند و تا فعال‌شدن درگاه، خریدی در این صفحه
              انجام نمی‌شود.
            </InlineNote>
          </div>
        )}
      </section>

      {/* Transaction history: the order-time snapshot the server stores. */}
      <section className="space-y-2.5">
        <SectionTitle title="تاریخچهٔ پرداخت‌ها" />
        {pays.loading && !pays.data && <ListSkeleton rows={2} />}
        {pays.error && !pays.data && (
          <ErrorState compact message={pays.error} onRetry={pays.reload} />
        )}
        {pays.data && pays.data.payments.length === 0 && (
          <EmptyState
            emblem="capsule"
            title="هنوز پرداختی ثبت نشده است"
            description="پرداخت‌های تأییدشده و در انتظار بررسی این‌جا نمایش داده می‌شوند."
          />
        )}
        {pays.data && pays.data.payments.length > 0 && (
          <Group listClassName="stagger">
            {pays.data.payments.map((payment: PaymentItem) => {
              const status = PAYMENT_STATUS[payment.status] ?? {
                label: payment.status,
                tone: "neutral" as const,
              };
              return (
                <Row
                  key={payment.payment_id}
                  icon="wallet"
                  title={
                    <span className="flex items-center gap-2">
                      {planTitle(payment.plan_code)}
                      <Chip tone={status.tone}>{status.label}</Chip>
                    </span>
                  }
                  meta={
                    <>
                      <span className="nums">{formatMoney(payment.amount_toman)} تومان</span>
                      {payment.purchased_seconds !== null && (
                        <>
                          {" · "}
                          <span className="nums">
                            {toFa(Math.floor(payment.purchased_seconds / 3600))} ساعت اعتبار
                          </span>
                        </>
                      )}
                      {" · "}
                      {formatDate(payment.created_at)}
                    </>
                  }
                />
              );
            })}
          </Group>
        )}
      </section>

      <p className="pt-1 text-center text-[10px] leading-5 text-faint">
        قیمت، اعتبار و وضعیت پرداخت را سرور گاماس تعیین می‌کند.
      </p>
    </div>
  );
}

function planTitle(code: string | null): string {
  return code ? `بستهٔ ${code}` : "بستهٔ اعتبار";
}
