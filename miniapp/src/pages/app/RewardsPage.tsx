import { useRef, useState } from "react";
import { api, RedeemResponse } from "../../services/api";
import { formatDate, formatNumber, toFa } from "../../lib/format";
import { describeError, useAsync } from "../../lib/useAsync";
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

/**
 * Rewards catalog and redemption. The balance, the catalog, the cost and the
 * credited seconds all come from the server's committed ledger rows — the
 * client only reports what the API says happened.
 */
export function RewardsPage() {
  const me = useAsync(api.getMe, []);
  const balance = useAsync(api.getRewardsBalance, []);
  const catalog = useAsync(api.getRewardCatalog, []);
  const [redeemState, setRedeemState] = useState<{
    code: string;
    message: string;
    ok: boolean;
  } | null>(null);
  // One in-flight redemption at a time, and one idempotency key per attempt:
  // a retry (double tap, flaky network) re-sends the same key so the server
  // replays the original result instead of spending the points twice.
  const [redeemingCode, setRedeemingCode] = useState<string | null>(null);
  const redeemKeys = useRef(new Map<string, string>());

  const redeem = async (code: string) => {
    if (redeemingCode !== null) return;
    setRedeemingCode(code);
    setRedeemState(null);
    let key = redeemKeys.current.get(code);
    if (!key) {
      key =
        typeof crypto !== "undefined" && "randomUUID" in crypto
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      redeemKeys.current.set(code, key);
    }
    try {
      const res: RedeemResponse = await api.redeemReward(code, key);
      // The key produced a committed redemption; the next one is a new attempt.
      redeemKeys.current.delete(code);
      const minutes = Math.floor(res.credit_seconds_granted / 60);
      setRedeemState({
        code,
        ok: true,
        message:
          minutes > 0
            ? `${toFa(minutes)} دقیقه اعتبار به حساب شما اضافه شد.`
            : "جایزه در حساب شما فعال شد.",
      });
      balance.reload();
    } catch (error) {
      // Keep the key: nothing was spent on the server (a failed redemption
      // never consumes it), so a retry must stay idempotent.
      setRedeemState({
        code,
        ok: false,
        message: describeError(error) || "تبدیل امتیاز انجام نشد.",
      });
    } finally {
      setRedeemingCode(null);
    }
  };

  const items = catalog.data?.catalog ?? [];
  const history = balance.data?.history ?? [];

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="جوایز و پاداش"
        subtitle="امتیازهای خود را به اعتبار مطالعاتی تبدیل کنید"
      />

      <Banner>
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs text-paper/70">موجودی امتیاز</p>
            <p className="mt-1.5 flex items-baseline gap-1.5">
              <span className="nums text-[30px] font-semibold leading-none text-paper">
                {balance.data ? formatNumber(balance.data.balance) : "—"}
              </span>
              <span className="text-xs text-paper/70">امتیاز</span>
            </p>
          </div>
          {me.data && (
            <div className="text-left">
              <p className="text-xs text-paper/70">اعتبار فعلی</p>
              <p className="nums mt-1 text-sm font-semibold text-paper">
                {formatNumber(Math.floor(me.data.credit_seconds / 60))} دقیقه
              </p>
            </div>
          )}
        </div>
      </Banner>

      {redeemState && (
        <InlineNote>
          <span className={redeemState.ok ? "text-ok" : "text-bad"}>
            {redeemState.message}
          </span>
        </InlineNote>
      )}

      <section className="space-y-2.5">
        <SectionTitle
          title="کاتالوگ جوایز"
          hint="هر جایزه را سرور تعریف کرده است؛ هزینه و امتیاز از همان‌جا خوانده می‌شود."
        />
        {catalog.loading && !catalog.data && <ListSkeleton rows={2} />}
        {catalog.error && !catalog.data && (
          <ErrorState message={catalog.error} onRetry={catalog.reload} />
        )}
        {!catalog.loading && !catalog.error && items.length === 0 && (
          <EmptyState
            emblem="capsule"
            title="در حال حاضر جایزه‌ای فعال نیست"
            description="جوایز جدید به‌زودی در همین بخش نمایش داده می‌شوند."
          />
        )}
        {items.length > 0 && (
          <Group listClassName="stagger">
            {items.map((item) => {
              const busy = redeemingCode === item.code;
              return (
                <Row
                  key={item.code}
                  icon="gift"
                  title={
                    <span className="flex items-center gap-2">
                      {item.title}
                      {item.credit_seconds > 0 && (
                        <Chip tone="brand">
                          {toFa(Math.floor(item.credit_seconds / 60))} دقیقه اعتبار
                        </Chip>
                      )}
                    </span>
                  }
                  meta={`هزینه: ${formatNumber(item.cost_points)} امتیاز`}
                  trailing={
                    <Button
                      variant="primary"
                      disabled={redeemingCode !== null || busy}
                      onClick={() => void redeem(item.code)}
                    >
                      {busy ? "در حال تبدیل…" : "تبدیل"}
                    </Button>
                  }
                />
              );
            })}
          </Group>
        )}
      </section>

      <section className="space-y-2.5">
        <SectionTitle title="تاریخچهٔ امتیازها" />
        {balance.loading && !balance.data && <ListSkeleton rows={2} />}
        {balance.error && !balance.data && (
          <ErrorState compact message={balance.error} onRetry={balance.reload} />
        )}
        {balance.data && history.length === 0 && (
          <EmptyState
            emblem="chart"
            title="هنوز تراکنش امتیازی ندارید"
            description="با پاسخ درست در اکسپلور امتیاز بگیرید."
          />
        )}
        {balance.data && history.length > 0 && (
          <Group>
            {history.map((entry) => (
              <Row
                key={entry.entry_id}
                icon={entry.delta >= 0 ? "trend" : "gift"}
                title={rewardReason(entry.reason)}
                meta={formatDate(entry.created_at)}
                trailing={
                  <span
                    className={`nums text-sm font-semibold ${
                      entry.delta >= 0 ? "text-ok" : "text-bad"
                    }`}
                  >
                    {entry.delta >= 0 ? "+" : "−"}
                    {formatNumber(Math.abs(entry.delta))}
                  </span>
                }
              />
            ))}
          </Group>
        )}
      </section>

      <p className="pt-1 text-center text-[10px] leading-5 text-faint">
        موجودی و تراکنش‌ها از دفتر امتیاز سرور خوانده می‌شوند.
      </p>
    </div>
  );
}

function rewardReason(reason: string): string {
  const labels: Record<string, string> = {
    explore_correct_answer: "پاسخ درست در اکسپلور",
    reward_redemption: "تبدیل امتیاز به جایزه",
    review_share: "اشتراک‌گذاری پرسش",
  };
  return labels[reason] ?? reason;
}
