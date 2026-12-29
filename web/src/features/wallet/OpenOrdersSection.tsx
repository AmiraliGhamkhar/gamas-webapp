import { CardTransferDetails, PaymentItem, PlanOption } from "../../services/api";
import { CardOrderPanel } from "../payments/CardToCardPayment";
import { formatMoney, toFa } from "../../lib/format";
import { Button, Chip, Group, Row, SectionTitle } from "../../ui/primitives";
import { PAYMENT_STATUS, planTitle, type WalletTone } from "./walletHelpers";

interface OpenOrdersSectionProps {
  openOrders: PaymentItem[];
  options: PlanOption[];
  cardTransfer: CardTransferDetails | null;
  receiptMaxBytes: number | undefined;
  busyPaymentId: number | null;
  creatingOrder: boolean;
  onReceiptSubmitted: (updated: PaymentItem) => void;
  onVerifyOrder: (paymentId: number) => void;
  onCancelOrder: (paymentId: number) => void;
  onResubmitCard: (payment: PaymentItem) => void;
}

export function OpenOrdersSection({
  openOrders,
  options,
  cardTransfer,
  receiptMaxBytes,
  busyPaymentId,
  creatingOrder,
  onReceiptSubmitted,
  onVerifyOrder,
  onCancelOrder,
  onResubmitCard,
}: OpenOrdersSectionProps) {
  if (openOrders.length === 0) return null;

  const manualOrders = openOrders.filter((o) => o.payment_channel === "manual");
  const gatewayOrders = openOrders.filter((o) => o.payment_channel !== "manual");

  return (
    <section className="space-y-2.5">
      <SectionTitle
        title="سفارش در جریان"
        hint="پیش از ثبت سفارش تازه، وضعیت سفارش باز خود را تکمیل یا لغو کنید."
      />
      {manualOrders.map((cardOrder) => (
        <CardOrderPanel
          key={cardOrder.payment_id}
          payment={cardOrder}
          title={planTitle(cardOrder, options)}
          details={cardTransfer}
          maxBytes={receiptMaxBytes}
          busy={busyPaymentId === cardOrder.payment_id || creatingOrder}
          onChanged={onReceiptSubmitted}
          onCancel={onCancelOrder}
          onResubmit={onResubmitCard}
        />
      ))}
      {gatewayOrders.length > 0 && (
        <Group>
          {gatewayOrders.map((openOrder) => {
            const st = PAYMENT_STATUS[openOrder.status] ?? {
              label: openOrder.status,
              tone: "brand" as WalletTone,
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
                  canVerify || canCancel ? (
                    <div className="flex items-center gap-1.5">
                      {canVerify && (
                        <Button
                          variant="secondary"
                          disabled={busy || creatingOrder}
                          onClick={() => onVerifyOrder(openOrder.payment_id)}
                          className="min-h-[44px] px-3 text-xs"
                        >
                          {busy ? "در حال بررسی…" : "استعلام وضعیت"}
                        </Button>
                      )}
                      {canCancel && (
                        <Button
                          variant="danger"
                          disabled={busy || creatingOrder}
                          onClick={() => onCancelOrder(openOrder.payment_id)}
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
  );
}
