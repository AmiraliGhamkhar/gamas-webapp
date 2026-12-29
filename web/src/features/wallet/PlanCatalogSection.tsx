import { CheckoutMethod, CreditTariffs, PlanOption } from "../../services/api";
import { formatCredits, formatMoney, formatValidity, toFa } from "../../lib/format";
import { Button, Chip, SectionTitle, Segmented } from "../../ui/primitives";
import { EmptyState, ErrorState, InlineNote, ListSkeleton } from "../../ui/states";
import { planLabel, tariffHint } from "./walletHelpers";

interface PlanCatalogSectionProps {
  loading: boolean;
  error: string | null;
  hasData: boolean;
  onRetry: () => void;
  tariffs: CreditTariffs | undefined;
  gatewaySandbox: boolean;
  gatewayEnabled: boolean;
  options: PlanOption[];
  chosenPlan: PlanOption | null;
  onSelectPlan: (code: string) => void;
  methods: CheckoutMethod[];
  method: CheckoutMethod | null;
  onChooseMethod: (method: CheckoutMethod) => void;
  creatingOrder: boolean;
  busyPaymentId: number | null;
  hasOpenOrders: boolean;
  onStartCardOrder: (planCode: string) => void;
  onStartGatewayCheckout: () => void;
}

export function PlanCatalogSection({
  loading,
  error,
  hasData,
  onRetry,
  tariffs,
  gatewaySandbox,
  gatewayEnabled,
  options,
  chosenPlan,
  onSelectPlan,
  methods,
  method,
  onChooseMethod,
  creatingOrder,
  busyPaymentId,
  hasOpenOrders,
  onStartCardOrder,
  onStartGatewayCheckout,
}: PlanCatalogSectionProps) {
  const maxCredits = options.length >= 3 ? Math.max(...options.map((o) => o.credits)) : 0;

  return (
    <section className="space-y-3">
      <SectionTitle
        title="بسته‌های اعتبار"
        hint={tariffHint(tariffs)}
        action={
          gatewaySandbox ? (
            <Chip tone="brand">محیط آزمایشی (Sandbox)</Chip>
          ) : undefined
        }
      />
      {loading && !hasData && <ListSkeleton rows={2} />}
      {error && !hasData && (
        <ErrorState compact message={error} onRetry={onRetry} />
      )}
      {!loading && !error && options.length === 0 && (
        <EmptyState
          emblem="capsule"
          title="فروش اشتراک در حال حاضر فعال نیست"
          description="در حال حاضر بستهٔ فعالی برای خرید تعریف نشده است؛ بعداً دوباره بررسی کنید."
        />
      )}
      {options.length > 0 && (
        <div className="space-y-3.5">
          <div
            className="space-y-2.5"
            role="radiogroup"
            aria-label="بسته‌های اعتبار"
          >
            {options.map((option) => {
              const active = chosenPlan?.code === option.code;
              const bestValue = maxCredits > 0 && option.credits === maxCredits;
              const hasDiscount =
                option.original_price !== null &&
                option.original_price !== undefined &&
                option.original_price > option.price;
              const discountPct = hasDiscount
                ? Math.round(((option.original_price! - option.price) / option.original_price!) * 100)
                : 0;

              return (
                <button
                  key={option.code}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  onClick={() => onSelectPlan(option.code)}
                  className={`pressable flex w-full items-center gap-3 rounded-card border px-4 py-3.5 text-start transition-colors ${
                    active
                      ? "border-brand bg-brandSoft/70 shadow-sm"
                      : "border-line2 bg-surface hover:border-brand/40 hover:bg-surface2"
                  }`}
                >
                  <span
                    className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition-colors ${
                      active ? "border-brand bg-brand text-brandInk" : "border-line2 bg-surface"
                    }`}
                    aria-hidden
                  >
                    {active && (
                      <svg
                        width="12"
                        height="12"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="3"
                      >
                        <path d="M5 12.5l4.5 4.5L19 7.5" />
                      </svg>
                    )}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="nums text-base sm:text-lg font-semibold leading-tight text-text">
                        {formatCredits(option.credits)}
                      </span>
                      {bestValue && <Chip tone="brand">بیشترین صرفه</Chip>}
                    </span>
                    <span className="mt-1 block text-[13px] text-faint">
                      {formatValidity(option.validity_days)}
                    </span>
                  </span>
                  {hasDiscount && discountPct > 0 && (
                    <span className="shrink-0 text-end">
                      <span className="nums inline-block rounded-full bg-okSoft px-2.5 py-0.5 text-[13px] font-semibold text-okInk">
                        {toFa(discountPct)}٪ تخفیف
                      </span>
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          {chosenPlan && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-field border border-line bg-surface2 px-3.5 py-2.5 text-[13px] text-muted">
              <span>مبلغ قابل پرداخت برای {planLabel(chosenPlan)}</span>
              <span className="nums">
                {chosenPlan.original_price && chosenPlan.original_price > chosenPlan.price && (
                  <span className="me-2 text-[13px] text-faint line-through">
                    {formatMoney(chosenPlan.original_price)}
                  </span>
                )}
                <span className="text-sm font-bold text-text">{formatMoney(chosenPlan.price)}</span>
              </span>
            </div>
          )}

          {methods.length > 1 && (
            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <span className="text-xs font-medium text-muted">روش پرداخت</span>
              <Segmented<CheckoutMethod>
                ariaLabel="روش پرداخت"
                value={method ?? "gateway"}
                onChange={onChooseMethod}
                options={[
                  { value: "gateway", label: "درگاه آنلاین" },
                  { value: "card", label: "کارت به کارت" },
                ]}
              />
            </div>
          )}

          {method === "card" ? (
            <div className="space-y-2 pt-1">
              <Button
                variant="primary"
                block
                icon="cards"
                disabled={!chosenPlan || creatingOrder || busyPaymentId !== null || hasOpenOrders}
                onClick={() => chosenPlan && onStartCardOrder(chosenPlan.code)}
              >
                {creatingOrder
                  ? "در حال ثبت سفارش…"
                  : chosenPlan
                    ? `پرداخت کارت به کارت ${planLabel(chosenPlan)} (${formatMoney(chosenPlan.price)})`
                    : "پرداخت کارت به کارت"}
              </Button>
              <p className="px-1 text-[13px] leading-5 text-faint">
                پس از ثبت سفارش، شمارهٔ کارت و مبلغ دقیق نمایش داده می‌شود. مبلغ را واریز کنید و تصویر رسید را بفرستید؛ اعتبار پس از تأیید پشتیبانی افزوده می‌شود.
              </p>
            </div>
          ) : gatewayEnabled && method === "gateway" ? (
            <div className="space-y-2 pt-1">
              <Button
                variant="primary"
                block
                icon="wallet"
                disabled={!chosenPlan || creatingOrder || busyPaymentId !== null}
                onClick={onStartGatewayCheckout}
              >
                {creatingOrder
                  ? "در حال اتصال به درگاه پرداخت…"
                  : chosenPlan
                    ? `پرداخت آنلاین ${planLabel(chosenPlan)} (${formatMoney(chosenPlan.price)})`
                    : "پرداخت آنلاین"}
              </Button>
              <p className="px-1 text-[13px] leading-5 text-faint">
                پس از تکمیل پرداخت در درگاه شاپرک، اعتبار بلافاصله پس از تأیید سرور به کیف پول شما اضافه می‌شود.
              </p>
            </div>
          ) : (
            <InlineNote>
              درگاه پرداخت آنلاین در حال حاضر روی این سرور فعال نشده است. قیمت‌ها و سوابق پرداخت از سرور خوانده می‌شوند.
            </InlineNote>
          )}
        </div>
      )}
    </section>
  );
}
