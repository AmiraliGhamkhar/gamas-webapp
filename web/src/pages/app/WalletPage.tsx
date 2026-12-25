import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  api,
  CheckoutMethod,
  CreditTariffs,
  MeResponse,
  PaymentItem,
  PlanOption,
} from "../../services/api";
import { CardOrderPanel } from "../../features/payments/CardToCardPayment";
import {
  formatCredits,
  formatDate,
  formatMoney,
  formatNumber,
  packLabel,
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
  Segmented,
} from "../../ui/primitives";
import { EmptyState, ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

type Tone = "neutral" | "brand" | "ok" | "bad";
type HistoryFilter = "all" | "open" | "approved" | "failed";

const PAYMENT_STATUS: Record<string, { label: string; tone: Tone }> = {
  approved: { label: "تأییدشده", tone: "ok" },
  pending: { label: "در انتظار پرداخت", tone: "neutral" },
  processing: { label: "در انتظار درگاه", tone: "brand" },
  awaiting_payment: { label: "در انتظار پرداخت", tone: "neutral" },
  pending_review: { label: "در انتظار بررسی", tone: "brand" },
  verification_failed: { label: "نیازمند استعلام مجدد", tone: "brand" },
  failed: { label: "ناموفق", tone: "bad" },
  expired: { label: "منقضی‌شده", tone: "neutral" },
  rejected: { label: "ردشده", tone: "bad" },
  canceled: { label: "لغوشده", tone: "neutral" },
  cancelled: { label: "لغوشده", tone: "neutral" },
};

const OPEN_STATUSES = new Set([
  "pending",
  "processing",
  "awaiting_payment",
  "pending_review",
  "verification_failed",
]);
const FAILED_STATUSES = new Set(["failed", "rejected", "cancelled", "canceled", "expired"]);

function planLabel(plan: Pick<PlanOption, "credits">): string {
  return packLabel(plan.credits);
}

function tariffHint(tariffs: CreditTariffs | undefined): string {
  if (!tariffs) return "اعتبار هر بسته و هزینهٔ هر کار را سرور گاماس تعیین می‌کند.";
  const exportText =
    tariffs.export_credits > 0 ? `خروجی ${formatCredits(tariffs.export_credits)}` : "خروجی گرفتن رایگان است";
  return `ساخت هر کتابچه ${formatCredits(tariffs.booklet_credits)} و هر سؤال ${formatCredits(tariffs.question_credits)}؛ ${exportText}.`;
}

function validityLabel(days: number | null | undefined): string {
  if (days === null || days === undefined) return "بدون انقضا";
  return `اعتبار ${toFa(days)} روزه`;
}

function planTitle(payment: PaymentItem, options: PlanOption[]): string {
  if (payment.purchased_credits && payment.purchased_credits > 0) {
    return packLabel(payment.purchased_credits);
  }
  const matched = options.find((opt) => opt.code === payment.plan_code);
  if (matched) return planLabel(matched);
  return payment.plan_code ? `بستهٔ ${payment.plan_code}` : "بستهٔ اعتبار";
}

function callbackFallbackBanner(code: string): {
  tone: Tone;
  title: string;
  body: string;
} {
  switch (code) {
    case "paid":
    case "already_paid":
      return {
        tone: "ok",
        title: "بازگشت از درگاه پرداخت",
        body: "وضعیت نهایی سفارش از سرور گاماس خوانده شد.",
      };
    case "cancelled":
      return {
        tone: "neutral",
        title: "پرداخت لغو شد",
        body: "عملیات پرداخت در درگاه لغو شد و مبلغی به عنوان خرید نهایی ثبت نگردید.",
      };
    case "amount_mismatch":
      return {
        tone: "bad",
        title: "عدم تطابق مبلغ تراکنش",
        body: "مبلغ گزارش‌شده توسط درگاه با مبلغ سفارش مطابقت نداشت و پرداخت تأیید نشد.",
      };
    case "verification_failed":
      return {
        tone: "brand",
        title: "در انتظار تأیید نهایی درگاه",
        body: "ارتباط با درگاه برای تأیید نهایی با تأخیر مواجه شد؛ از دکمهٔ «استعلام وضعیت» استفاده کنید.",
      };
    case "invalid_callback":
      return {
        tone: "bad",
        title: "پاسخ بازگشت نامعتبر بود",
        body: "پارامترهای بازگشت از درگاه معتبر نبودند. وضعیت واقعی سفارش را در فهرست زیر ببینید.",
      };
    default:
      return {
        tone: "bad",
        title: "پرداخت انجام نشد",
        body: "تراکنش در درگاه بانکی تأیید نشد. در صورت کسر وجه، مبلغ طبق ضوابط بانکی به کارت شما بازمی‌گردد.",
      };
  }
}

/**
 * Credits, online web payment checkout, callback verification display, and
 * transaction history. All prices, credit balances, and verification outcomes
 * come strictly from the server; browser query parameters are never trusted as
 * proof of payment.
 */
export function WalletPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const me = useAsync<MeResponse>(api.getMe, []);
  const plan = useAsync(api.getPlan, []);
  const plans = useAsync(api.getPlans, []);
  const pays = useAsync(api.getPayments, []);

  const [selectedPlan, setSelectedPlan] = useState<string | null>(null);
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
        } else if (p.status === "cancelled") {
          setCallbackBanner({
            tone: "neutral",
            title: "پرداخت لغو شد",
            body: "این سفارش بدون پرداخت نهایی بسته شد و مبلغی ثبت نگردید.",
            paymentId: p.payment_id,
          });
        } else if (p.status === "verification_failed" || p.status === "processing") {
          setCallbackBanner({
            tone: "brand",
            title: "در انتظار تأیید درگاه پرداخت",
            body: "تأیید نهایی از سمت درگاه هنوز کامل نشده است. می‌توانید با دکمهٔ «استعلام وضعیت» آن را بررسی کنید.",
            paymentId: p.payment_id,
          });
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
        }
        me.reload();
        plan.reload();
        pays.reload();
      })
      .catch(() => {
        if (cancelled) return;
        setCallbackBanner(callbackFallbackBanner(resultParam ?? "failed"));
      });

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams, setSearchParams]);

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
                <p className="nums pt-1 text-[11px] text-faint">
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
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs text-muted">اعتبار گاماس</p>
            <p className="mt-1.5 flex items-baseline gap-1.5">
              <span className="nums text-[30px] font-semibold leading-none text-text">
                {unlimited ? "نامحدود" : credit.value}
              </span>
              {!unlimited && (
                <span className="text-xs text-muted">{credit.unit}</span>
              )}
            </p>
          </div>
          {unlimited && <Chip tone="brand">ویژه</Chip>}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-x-2.5 gap-y-1 pb-1.5 text-[11px] text-muted">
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

      {actionNotice && (
        <InlineNote>
          <span className={actionNotice.ok ? "text-ok" : "text-bad"}>
            {actionNotice.message}
          </span>
        </InlineNote>
      )}

      {/* Open / pending orders requiring user attention */}
      {openOrders.length > 0 && (
        <section className="space-y-2.5">
          <SectionTitle
            title="سفارش در جریان"
            hint="پیش از ثبت سفارش تازه، وضعیت سفارش باز خود را تکمیل یا لغو کنید."
          />
          {openOrders
            .filter((o) => o.payment_channel === "manual")
            .map((cardOrder) => (
              <CardOrderPanel
                key={cardOrder.payment_id}
                payment={cardOrder}
                title={planTitle(cardOrder, options)}
                details={cardTransfer}
                maxBytes={pays.data?.receipt_max_bytes}
                busy={busyPaymentId === cardOrder.payment_id || creatingOrder}
                onChanged={handleReceiptSubmitted}
                onCancel={(pid) => void handleCancelOrder(pid)}
                onResubmit={(p) => void startCardOrder(p.plan_code, p.payment_id)}
              />
            ))}
          {openOrders.some((o) => o.payment_channel !== "manual") && (
          <Group>
            {openOrders.filter((o) => o.payment_channel !== "manual").map((openOrder) => {
              const st = PAYMENT_STATUS[openOrder.status] ?? {
                label: openOrder.status,
                tone: "brand" as Tone,
              };
              const busy = busyPaymentId === openOrder.payment_id;
              const isGateway = openOrder.payment_channel === "gateway";
              const canVerify =
                openOrder.can_verify ??
                (isGateway &&
                  (openOrder.status === "processing" ||
                    openOrder.status === "verification_failed"));
              const canCancel =
                openOrder.can_cancel ??
                (isGateway &&
                  (openOrder.status === "pending" ||
                    openOrder.status === "processing"));
              return (
                <Row
                  key={openOrder.payment_id}
                  icon="clock"
                  title={
                    <span className="flex flex-wrap items-center gap-2">
                      <span>{planTitle(openOrder, options)}</span>
                      <Chip tone={st.tone}>{st.label}</Chip>
                    </span>
                  }
                  meta={
                    <>
                      <span className="nums">سفارش #{toFa(openOrder.payment_id)}</span>
                      {" · "}
                      <span className="nums">{formatMoney(openOrder.amount_toman)}</span>
                    </>
                  }
                  trailing={
                    (canVerify || canCancel) ? (
                      <div className="flex items-center gap-1.5">
                        {canVerify && (
                          <Button
                            variant="secondary"
                            disabled={busy || creatingOrder}
                            onClick={() => void handleVerifyOrder(openOrder.payment_id)}
                            className="min-h-[44px] px-3 text-xs"
                          >
                            {busy ? "در حال بررسی…" : "استعلام وضعیت"}
                          </Button>
                        )}
                        {canCancel && (
                          <Button
                            variant="danger"
                            disabled={busy || creatingOrder}
                            onClick={() => void handleCancelOrder(openOrder.payment_id)}
                            className="min-h-[44px] px-3 text-xs"
                          >
                            لغو
                          </Button>
                        )}
                      </div>
                    ) : undefined
                  }
                />
              );
            })}
          </Group>
          )}
        </section>
      )}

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
                ? `${validityLabel(currentPlan.validity_days)} · خریداری‌شده در ${formatDate(currentPlan.purchased_at)}`
                : "در حال حاضر بسته‌ای فعال ندارید."
            }
          />
        )}
      </Group>

      {/* Purchase options: server-priced catalog. */}
      <section className="space-y-2.5">
        <SectionTitle
          title="بسته‌های اعتبار"
          hint={tariffHint(plans.data?.tariffs)}
          action={
            gatewaySandbox ? (
              <Chip tone="brand">محیط آزمایشی (Sandbox)</Chip>
            ) : undefined
          }
        />
        {plans.loading && !plans.data && <ListSkeleton rows={1} />}
        {plans.error && !plans.data && (
          <ErrorState compact message={plans.error} onRetry={plans.reload} />
        )}
        {!plans.loading && !plans.error && options.length === 0 && (
          <EmptyState
            emblem="capsule"
            title="فروش اشتراک در حال حاضر فعال نیست"
            description="در حال حاضر بستهٔ فعالی برای خرید تعریف نشده است؛ بعداً دوباره بررسی کنید."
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
                      <span className="nums block text-lg font-semibold leading-tight text-text">
                        {formatCredits(option.credits)}
                      </span>
                      <span className="mt-0.5 block text-[11px] text-faint">
                        {validityLabel(option.validity_days)}
                      </span>
                    </span>
                  </button>
                );
              })}
            </div>

            {chosenPlan && (
              <p className="flex flex-wrap items-baseline justify-between gap-2 px-1 text-xs text-muted">
                <span>مبلغ قابل پرداخت برای {planLabel(chosenPlan)}</span>
                <span className="nums">
                  {chosenPlan.original_price && chosenPlan.original_price > chosenPlan.price && (
                    <span className="me-1.5 text-[10px] text-faint line-through">
                      {formatMoney(chosenPlan.original_price)}
                    </span>
                  )}
                  <span className="font-semibold text-text">{formatMoney(chosenPlan.price)}</span>
                </span>
              </p>
            )}

            {methods.length > 1 && (
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs text-muted">روش پرداخت</span>
                <Segmented<CheckoutMethod>
                  ariaLabel="روش پرداخت"
                  value={method ?? "gateway"}
                  onChange={setChosenMethod}
                  options={[
                    { value: "gateway", label: "درگاه آنلاین" },
                    { value: "card", label: "کارت به کارت" },
                  ]}
                />
              </div>
            )}
            {method === "card" ? (
              <div className="space-y-2">
                <Button
                  variant="primary"
                  block
                  icon="cards"
                  disabled={!chosenPlan || creatingOrder || busyPaymentId !== null || openOrders.length > 0}
                  onClick={() => chosenPlan && void startCardOrder(chosenPlan.code)}
                >
                  {creatingOrder
                    ? "در حال ثبت سفارش…"
                    : chosenPlan
                      ? `پرداخت کارت به کارت ${planLabel(chosenPlan)} (${formatMoney(chosenPlan.price)})`
                      : "پرداخت کارت به کارت"}
                </Button>
                <p className="px-1 text-[11px] leading-5 text-faint">
                  پس از ثبت سفارش، شمارهٔ کارت و مبلغ دقیق نمایش داده می‌شود. مبلغ را واریز کنید و تصویر رسید را بفرستید؛ اعتبار پس از تأیید پشتیبانی افزوده می‌شود.
                </p>
              </div>
            ) : gatewayEnabled && method === "gateway" ? (
              <div className="space-y-2">
                <Button
                  variant="primary"
                  block
                  icon="wallet"
                  disabled={!chosenPlan || creatingOrder || busyPaymentId !== null}
                  onClick={() => void startCheckout()}
                >
                  {creatingOrder
                    ? "در حال اتصال به درگاه پرداخت…"
                    : chosenPlan
                      ? `پرداخت آنلاین ${planLabel(chosenPlan)} (${formatMoney(chosenPlan.price)})`
                      : "پرداخت آنلاین"}
                </Button>
                <p className="px-1 text-[11px] leading-5 text-faint">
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

      {/* Transaction history: the order-time snapshot the server stores. */}
      <section className="space-y-2.5">
        <SectionTitle
          title="تاریخچهٔ پرداخت‌ها"
          action={
            allPayments.length > 0 ? (
              <Segmented<HistoryFilter>
                ariaLabel="فیلتر پرداخت‌ها"
                value={historyFilter}
                onChange={setHistoryFilter}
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
        {pays.loading && !pays.data && <ListSkeleton rows={2} />}
        {pays.error && !pays.data && (
          <ErrorState compact message={pays.error} onRetry={pays.reload} />
        )}
        {pays.data && allPayments.length === 0 && (
          <EmptyState
            emblem="capsule"
            title="هنوز پرداختی ثبت نشده است"
            description="پرداخت‌های آنلاین و سوابق خرید شما در این بخش نمایش داده می‌شوند."
          />
        )}
        {pays.data && allPayments.length > 0 && filteredPayments.length === 0 && (
          <InlineNote>در این دسته‌بندی تراکنشی ثبت نشده است.</InlineNote>
        )}
        {pays.data && filteredPayments.length > 0 && (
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
                      <span className="nums">{formatMoney(payment.amount_toman)}</span>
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

      <p className="pt-1 text-center text-[10px] leading-5 text-faint">
        قیمت، اعتبار و وضعیت پرداخت را سرور گاماس تعیین می‌کند.
      </p>
    </div>
  );
}
