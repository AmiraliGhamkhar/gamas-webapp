import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  api,
  CheckoutMethod,
  MeResponse,
  PaymentItem,
  PlanOption,
} from "../../services/api";
import { CardOrderPanel } from "../../features/payments/CardToCardPayment";
import { OpenOrdersSection } from "../../features/wallet/OpenOrdersSection";
import { PaymentHistorySection } from "../../features/wallet/PaymentHistorySection";
import { PlanCatalogSection } from "../../features/wallet/PlanCatalogSection";
import {
  callbackFallbackBanner,
  FAILED_STATUSES,
  type HistoryFilter,
  OPEN_STATUSES,
  planLabel,
  planTitle,
  type WalletTone as Tone,
} from "../../features/wallet/walletHelpers";
import {
  formatCredits,
  formatDate,
  formatNumber,
  formatValidity,
  NO_TIME_LIMIT,
  splitCredits,
  toFa,
} from "../../lib/format";
import { navigateToPaymentGateway } from "../../lib/navigation";
import { describeError, useAsync } from "../../lib/useAsync";
import {
  Banner,
  Button,
  Card,
  Chip,
  Group,
  Row,
  ScreenHeader,
  SectionTitle,
} from "../../ui/primitives";
import { ErrorState, InlineNote, ListSkeleton } from "../../ui/states";
import { useToast } from "../../ui/ToastProvider";

export function WalletPage() {
  const toast = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const me = useAsync<MeResponse>(api.getMe, []);
  const plan = useAsync(api.getPlan, []);
  const plans = useAsync(api.getPlans, [], { cacheKey: "wallet:plans", ttlMs: 30_000 });
  const pays = useAsync(api.getPayments, []);
  // The reload callbacks are stable; the gateway-callback effect depends on
  // them directly instead of the fresh wrapper objects useAsync returns.
  const reloadMe = me.reload;
  const reloadPlan = plan.reload;
  const reloadPays = pays.reload;

  // Deep link from the pricing page: /app/wallet?plan=<code> preselects that
  // pack. The value is read once at mount (an unknown code simply falls
  // through to the catalog default); the parameter is scrubbed afterwards so
  // refresh/back stay neutral.
  const [selectedPlan, setSelectedPlan] = useState<string | null>(() => searchParams.get("plan"));
  useEffect(() => {
    if (!searchParams.has("plan")) return;
    const nextParams = new URLSearchParams(searchParams);
    nextParams.delete("plan");
    setSearchParams(nextParams, { replace: true });
  }, [searchParams, setSearchParams]);
  const [chosenMethod, setChosenMethod] = useState<CheckoutMethod | null>(null);
  const [historyFilter, setHistoryFilter] = useState<HistoryFilter>("all");
  const [creatingOrder, setCreatingOrder] = useState(false);
  const [busyPaymentId, setBusyPaymentId] = useState<number | null>(null);
  const [actionNotice, setActionNotice] = useState<{
    ok: boolean;
    message: string;
  } | null>(null);
  const [callbackBanner, setCallbackBanner] = useState<{
    tone: Tone;
    title: string;
    body: string;
    refId?: string | null;
    paymentId?: number;
  } | null>(null);

  // Stable idempotency key per selected plan attempt so double-clicks or
  // network retries replay the same order instead of creating duplicates.
  const orderKeys = useRef(new Map<string, string>());
  const handledCallbackRef = useRef<string | null>(null);

  const reloadAll = () => {
    me.reload();
    plan.reload();
    pays.reload();
  };

  // Reconcile gateway return query parameters against the authoritative server
  // order endpoint, then scrub query parameters with `replace: true` so Back
  // and Refresh never re-trigger callback handling.
  useEffect(() => {
    const resultParam = searchParams.get("payment_result");
    const pidParam = searchParams.get("payment_id");
    if (!resultParam && !pidParam) return;

    const sig = `${pidParam ?? ""}:${resultParam ?? ""}`;
    if (handledCallbackRef.current === sig) return;
    handledCallbackRef.current = sig;

    const nextParams = new URLSearchParams(searchParams);
    nextParams.delete("payment_result");
    nextParams.delete("payment_id");
    setSearchParams(nextParams, { replace: true });

    const parsedId = pidParam && /^\d+$/.test(pidParam) ? Number(pidParam) : null;
    if (!parsedId) {
      setCallbackBanner(callbackFallbackBanner(resultParam ?? "failed"));
      return;
    }

    let cancelled = false;
    void api
      .getPayment(parsedId)
      .then((res) => {
        if (cancelled) return;
        const p = res.payment;
        if (p.status === "approved") {
          const granted = p.purchased_credits ?? null;
          setCallbackBanner({
            tone: "ok",
            title: "پرداخت با موفقیت تأیید شد",
            body: granted
              ? `${formatCredits(granted)} به کیف پول شما افزوده شد.`
              : "اعتبار بستهٔ خریداری‌شده به حساب شما افزوده شد.",
            refId: p.gateway_ref_id,
            paymentId: p.payment_id,
          });
          toast.success(
            "پرداخت تأیید شد",
            granted ? `${formatCredits(granted)} به کیف پول شما افزوده شد.` : "اعتبار بستهٔ خریداری‌شده به حساب شما افزوده شد.",
          );
        } else if (p.status === "cancelled") {
          setCallbackBanner({
            tone: "neutral",
            title: "پرداخت لغو شد",
            body: "این سفارش بدون پرداخت نهایی بسته شد و مبلغی ثبت نگردید.",
            paymentId: p.payment_id,
          });
          toast.info("پرداخت لغو شد", "این سفارش بدون پرداخت نهایی بسته شد.");
        } else if (p.status === "verification_failed" || p.status === "processing") {
          setCallbackBanner({
            tone: "brand",
            title: "در انتظار تأیید درگاه پرداخت",
            body: "تأیید نهایی از سمت درگاه هنوز کامل نشده است. می‌توانید با دکمهٔ «استعلام وضعیت» آن را بررسی کنید.",
            paymentId: p.payment_id,
          });
          toast.warning("در انتظار تأیید درگاه", "تأیید نهایی از سمت درگاه هنوز کامل نشده است.");
        } else if (resultParam === "amount_mismatch") {
          setCallbackBanner({
            ...callbackFallbackBanner("amount_mismatch"),
            paymentId: p.payment_id,
          });
        } else {
          setCallbackBanner({
            tone: "bad",
            title: "پرداخت تأیید نشد",
            body: "تراکنش در درگاه بانکی ناموفق بود و اعتباری صادر نشد.",
            paymentId: p.payment_id,
          });
          toast.error("پرداخت تأیید نشد", "تراکنش در درگاه بانکی ناموفق بود و اعتباری صادر نشد.");
        }
        reloadMe();
        reloadPlan();
        reloadPays();
      })
      .catch(() => {
        if (cancelled) return;
        setCallbackBanner(callbackFallbackBanner(resultParam ?? "failed"));
      });

    return () => {
      cancelled = true;
    };
  }, [searchParams, setSearchParams, toast, reloadMe, reloadPlan, reloadPays]);

  const options = plans.data?.plans ?? [];
  const chosenPlan: PlanOption | null = useMemo(() => {
    if (!options.length) return null;
    return options.find((p) => p.code === selectedPlan) ?? options[0];
  }, [options, selectedPlan]);

  const allPayments = pays.data?.payments ?? [];
  const openOrders = useMemo(
    () => allPayments.filter((p) => OPEN_STATUSES.has(p.status)),
    [allPayments],
  );
  const filteredPayments = useMemo(() => {
    if (historyFilter === "open") {
      return allPayments.filter((p) => OPEN_STATUSES.has(p.status));
    }
    if (historyFilter === "approved") {
      return allPayments.filter((p) => p.status === "approved");
    }
    if (historyFilter === "failed") {
      return allPayments.filter((p) => FAILED_STATUSES.has(p.status));
    }
    return allPayments;
  }, [allPayments, historyFilter]);

  const gatewayEnabled = pays.data?.gateway_enabled !== false;
  const gatewaySandbox = Boolean(pays.data?.gateway_sandbox);
  const cardTransfer = pays.data?.card_transfer ?? null;
  // Older servers omit ``methods``; they only ever offered the gateway.
  const methods: CheckoutMethod[] = (
    pays.data?.methods ?? (gatewayEnabled ? ["gateway"] : [])
  ).filter((m) => (m === "card" ? Boolean(cardTransfer) : m === "gateway" ? gatewayEnabled : false));
  const method: CheckoutMethod | null =
    chosenMethod && methods.includes(chosenMethod) ? chosenMethod : (methods[0] ?? null);
  // The most recent card order that was rejected and not yet followed by a
  // newer order: it carries the reviewer's reason and the resubmit action.
  const latestRejectedCard =
    openOrders.length === 0 &&
    allPayments[0]?.payment_channel === "manual" &&
    allPayments[0]?.status === "rejected"
      ? allPayments[0]
      : null;

  const newIdempotencyKey = () =>
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

  const startCardOrder = async (planCode: string, resubmitOf?: number) => {
    if (creatingOrder || busyPaymentId !== null) return;
    setCreatingOrder(true);
    setActionNotice(null);
    const slot = `card:${planCode}:${resubmitOf ?? ""}`;
    let key = orderKeys.current.get(slot);
    if (!key) {
      key = newIdempotencyKey();
      orderKeys.current.set(slot, key);
    }
    try {
      const res = await api.createCardOrder(planCode, key, resubmitOf);
      orderKeys.current.delete(slot);
      setActionNotice({
        ok: true,
        message: `سفارش کارت به کارت #${toFa(res.payment.payment_id)} ثبت شد؛ مبلغ را به کارت زیر واریز و رسید را ارسال کنید.`,
      });
      pays.reload();
    } catch (err) {
      setActionNotice({
        ok: false,
        message: describeError(err) || "ثبت سفارش کارت به کارت انجام نشد.",
      });
      pays.reload();
    } finally {
      setCreatingOrder(false);
    }
  };

  const handleReceiptSubmitted = (updated: PaymentItem) => {
    setActionNotice({
      ok: true,
      message: `رسید سفارش #${toFa(updated.payment_id)} ثبت شد و در صف بررسی قرار گرفت.`,
    });
    pays.reload();
  };

  const startCheckout = async () => {
    if (!chosenPlan || creatingOrder || busyPaymentId !== null) return;
    setCreatingOrder(true);
    setActionNotice(null);
    let key = orderKeys.current.get(chosenPlan.code);
    if (!key) {
      key =
        typeof crypto !== "undefined" && "randomUUID" in crypto
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      orderKeys.current.set(chosenPlan.code, key);
    }
    try {
      const res = await api.createPaymentOrder(chosenPlan.code, key);
      orderKeys.current.delete(chosenPlan.code);
      pays.reload();
      if (res.redirect_url) {
        navigateToPaymentGateway(res.redirect_url);
        return;
      }
      setActionNotice({
        ok: false,
        message: "نشانی انتقال به درگاه دریافت نشد؛ وضعیت سفارش را بررسی کنید.",
      });
    } catch (err) {
      setActionNotice({
        ok: false,
        message: describeError(err) || "ثبت سفارش پرداخت انجام نشد.",
      });
      pays.reload();
    } finally {
      setCreatingOrder(false);
    }
  };

  const handleVerifyOrder = async (paymentId: number) => {
    if (busyPaymentId !== null || creatingOrder) return;
    setBusyPaymentId(paymentId);
    setActionNotice(null);
    try {
      const res = await api.verifyPaymentOrder(paymentId);
      if (res.payment.status === "approved") {
        setActionNotice({
          ok: true,
          message: "پرداخت شما توسط درگاه تأیید شد و اعتبار به کیف پول اضافه گردید.",
        });
      } else if (res.payment.status === "verification_failed") {
        setActionNotice({
          ok: false,
          message: "درگاه پرداخت هنوز پاسخ قطعی نداد؛ کمی بعد دوباره تلاش کنید.",
        });
      } else {
        setActionNotice({
          ok: false,
          message: "این سفارش در درگاه پرداخت تأیید نشده است.",
        });
      }
      reloadAll();
    } catch (err) {
      setActionNotice({
        ok: false,
        message: describeError(err) || "استعلام وضعیت سفارش انجام نشد.",
      });
    } finally {
      setBusyPaymentId(null);
    }
  };

  const handleCancelOrder = async (paymentId: number) => {
    if (busyPaymentId !== null || creatingOrder) return;
    setBusyPaymentId(paymentId);
    setActionNotice(null);
    try {
      await api.cancelPaymentOrder(paymentId);
      setActionNotice({
        ok: true,
        message: `سفارش #${toFa(paymentId)} لغو شد. اکنون می‌توانید بستهٔ دلخواه را انتخاب کنید.`,
      });
      pays.reload();
    } catch (err) {
      setActionNotice({
        ok: false,
        message: describeError(err) || "لغو سفارش انجام نشد.",
      });
      pays.reload();
    } finally {
      setBusyPaymentId(null);
    }
  };

  if (me.loading && !me.data) return <ListSkeleton rows={3} />;
  if (!me.data) {
    return (
      <div className="space-y-4">
        <ScreenHeader title="کیف پول" />
        <ErrorState message={me.error ?? "خطای نامشخص"} onRetry={me.reload} />
      </div>
    );
  }

  const credit = splitCredits(me.data.credits);
  const unlimited = Boolean(plan.data?.unlimited);
  const currentPlan = plan.data?.plan ?? null;

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="کیف پول"
        subtitle="اعتبار، خرید آنلاین بسته و تاریخچهٔ پرداخت‌های شما"
      />

      {callbackBanner && (
        <Card
          as="section"
          className={
            callbackBanner.tone === "ok"
              ? "border-ok/35 bg-okSoft/40"
              : callbackBanner.tone === "bad"
                ? "border-bad/35 bg-badSoft/40"
                : callbackBanner.tone === "brand"
                  ? "border-brand/35 bg-brandSoft/40"
                  : ""
          }
        >
          <div className="flex items-start justify-between gap-3">
            <div className="space-y-1">
              <p className="text-sm font-semibold text-text">{callbackBanner.title}</p>
              <p className="text-xs leading-6 text-muted">{callbackBanner.body}</p>
              {(callbackBanner.refId || callbackBanner.paymentId) && (
                <p className="nums pt-1 text-[13px] text-faint">
                  {callbackBanner.paymentId
                    ? `سفارش #${toFa(callbackBanner.paymentId)}`
                    : ""}
                  {callbackBanner.paymentId && callbackBanner.refId ? " · " : ""}
                  {callbackBanner.refId
                    ? `کد پیگیری: ${toFa(callbackBanner.refId)}`
                    : ""}
                </p>
              )}
            </div>
            <Button
              variant="ghost"
              onClick={() => setCallbackBanner(null)}
              className="min-h-[44px] px-2.5 text-xs"
            >
              بستن
            </Button>
          </div>
        </Card>
      )}

      <Banner>
        <div className="flex flex-col gap-4 pb-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-xs font-medium text-muted">اعتبار گاماس</p>
              {unlimited && <Chip tone="brand">ویژه</Chip>}
            </div>
            <p className="mt-2 flex items-baseline gap-2">
              <span className="nums text-[34px] font-semibold leading-none text-text">
                {unlimited ? "نامحدود" : credit.value}
              </span>
              {!unlimited && (
                <span className="text-sm text-muted">{credit.unit}</span>
              )}
            </p>
          </div>
          <div className="grid grid-cols-1 gap-3 border-t border-line pt-3 sm:grid-cols-3 sm:border-t-0 sm:border-s sm:pt-0 sm:ps-5">
            <div>
              <p className="text-[13px] text-faint">امتیاز پاداش</p>
              <p className="nums mt-0.5 text-sm font-semibold text-text">
                {formatNumber(me.data.reward_points)}
              </p>
            </div>
            <div>
              <p className="text-[13px] text-faint">سفارش باز</p>
              <p className="nums mt-0.5 text-sm font-semibold text-text">
                {formatNumber(openOrders.length)}
              </p>
            </div>
            <div>
              <p className="text-[13px] text-faint">وضعیت اعتبار</p>
              <p className="mt-0.5 text-xs font-semibold text-text">
                {unlimited
                  ? "نامحدود"
                  : plan.data?.expires_at
                    ? `تا ${formatDate(plan.data.expires_at)}`
                    : NO_TIME_LIMIT}
              </p>
            </div>
          </div>
        </div>
      </Banner>

      {actionNotice && (
        <InlineNote>
          <span className={actionNotice.ok ? "text-ok" : "text-bad"}>
            {actionNotice.message}
          </span>
        </InlineNote>
      )}

      <OpenOrdersSection
        openOrders={openOrders}
        options={options}
        cardTransfer={cardTransfer}
        receiptMaxBytes={pays.data?.receipt_max_bytes}
        busyPaymentId={busyPaymentId}
        creatingOrder={creatingOrder}
        onReceiptSubmitted={handleReceiptSubmitted}
        onVerifyOrder={(pid) => void handleVerifyOrder(pid)}
        onCancelOrder={(pid) => void handleCancelOrder(pid)}
        onResubmitCard={(item) => void startCardOrder(item.plan_code, item.payment_id)}
      />

      {latestRejectedCard && (
        <section className="space-y-2.5">
          <SectionTitle
            title="رسید ردشده"
            hint="دلیل رد را بررسی کنید و در صورت واریز، رسید درست را دوباره بفرستید."
          />
          <CardOrderPanel
            payment={latestRejectedCard}
            title={planTitle(latestRejectedCard, options)}
            details={cardTransfer}
            maxBytes={pays.data?.receipt_max_bytes}
            busy={creatingOrder || busyPaymentId !== null}
            onChanged={handleReceiptSubmitted}
            onCancel={(pid) => void handleCancelOrder(pid)}
            onResubmit={(p) =>
              cardTransfer
                ? void startCardOrder(p.plan_code, p.payment_id)
                : setActionNotice({ ok: false, message: "پرداخت کارت به کارت در حال حاضر فعال نیست." })
            }
          />
        </section>
      )}

      <div className="grid gap-5 lg:grid-cols-12 lg:items-start">
        <div className="lg:col-span-7">
      <PlanCatalogSection
        loading={plans.loading}
        error={plans.error}
        hasData={Boolean(plans.data)}
        onRetry={plans.reload}
        tariffs={plans.data?.tariffs}
        gatewaySandbox={gatewaySandbox}
        gatewayEnabled={gatewayEnabled}
        options={options}
        chosenPlan={chosenPlan}
        onSelectPlan={setSelectedPlan}
        methods={methods}
        method={method}
        onChooseMethod={setChosenMethod}
        creatingOrder={creatingOrder}
        busyPaymentId={busyPaymentId}
        hasOpenOrders={openOrders.length > 0}
        onStartCardOrder={(code) => void startCardOrder(code)}
        onStartGatewayCheckout={() => void startCheckout()}
      />

        </div>
        <div className="space-y-4 lg:col-span-5">
      {/* Current plan, straight from the API. */}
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
                  ? planLabel({ credits: currentPlan.credits ?? 0 })
                  : "بدون بستهٔ فعال"
            }
            meta={
              currentPlan
                ? `${formatValidity(currentPlan.validity_days)} · خریداری‌شده در ${formatDate(currentPlan.purchased_at)}`
                : "در حال حاضر بسته‌ای فعال ندارید."
            }
          />
        )}
      </Group>

          <div className="rounded-card border border-line bg-surface2/70 p-4 space-y-2">
            <p className="text-xs font-semibold text-text">ضمانت شفافیت پرداخت</p>
            <ul className="space-y-1.5 text-[13px] leading-5 text-muted">
              <li>مبلغ و اعتبار هر سفارش فقط از سرور گاماس خوانده می‌شود.</li>
              <li>اعتبار بسته‌های خریداری‌شده پس از تأیید تراکنش بلافاصله فعال می‌شود.</li>
              <li>سوابق و کد پیگیری تمام پرداخت‌ها همیشه در دسترس است.</li>
            </ul>
          </div>
        </div>
      </div>

      <PaymentHistorySection
        loading={pays.loading}
        error={pays.error}
        hasData={Boolean(pays.data)}
        onRetry={pays.reload}
        allPayments={allPayments}
        filteredPayments={filteredPayments}
        options={options}
        historyFilter={historyFilter}
        onFilterChange={setHistoryFilter}
      />

      <p className="pt-1 text-center text-[13px] leading-5 text-faint">
        قیمت، اعتبار و وضعیت پرداخت را سرور گاماس تعیین می‌کند.
      </p>
    </div>
  );
}
