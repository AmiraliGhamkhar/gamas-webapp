import { useNavigate } from "react-router-dom";
import { api, MeResponse, PlanSummaryResponse } from "../../services/api";
import { formatDate, formatNumber, splitCredit, toFa } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import { Icon } from "../../ui/Icon";
import { Banner, Chip, Group, Row, ScreenHeader } from "../../ui/primitives";
import { ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

/**
 * The workspace home. Each block loads its own endpoint, so one failing
 * resource degrades to a retryable error for that block only (partial
 * results) instead of blanking the whole screen.
 */
export function DashboardPage() {
  const navigate = useNavigate();
  const me = useAsync<MeResponse>(api.getMe, []);
  const plan = useAsync<PlanSummaryResponse>(api.getPlan, []);
  const refs = useAsync(api.getReferrals, []);

  if (me.loading && !me.data) return <ListSkeleton rows={3} />;
  if (!me.data) {
    return (
      <div className="space-y-4">
        <ScreenHeader title="داشبورد" />
        <ErrorState message={me.error ?? "خطای نامشخص"} onRetry={me.reload} />
      </div>
    );
  }

  const user = me.data;
  const credit = splitCredit(user.credit_seconds);
  const unlimited = Boolean(plan.data?.unlimited);

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="داشبورد"
        subtitle={
          plan.data
            ? unlimited
              ? "اعتبار نامحدود فعال است."
              : plan.data.expires_at
                ? `اعتبار فعال تا ${formatDate(plan.data.expires_at)}`
                : "اعتبار شما بدون انقضاست."
            : undefined
        }
      />

      {user.banned && (
        <InlineNote>
          دسترسی این حساب محدود شده است؛ برای پیگیری با پشتیبانی گاماس در تماس باشید.
        </InlineNote>
      )}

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
          <button
            type="button"
            onClick={() => navigate("/app/wallet")}
            className="pressable -mt-1 inline-flex items-center gap-1.5 rounded-pill border border-brand/40 px-3 py-1.5 text-xs font-medium text-brand hover:bg-brandSoft"
          >
            <Icon name="wallet" size={15} />
            کیف پول
          </button>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-x-2.5 gap-y-1 pb-1.5 text-[11px] text-paper/70">
          <span>
            امتیاز پاداش: <span className="nums">{formatNumber(user.reward_points)}</span>
          </span>
          {plan.data?.plan && !unlimited && (
            <>
              <span aria-hidden>·</span>
              <span>
                بستهٔ <span className="nums">{toFa(plan.data.plan.hours ?? 0)}</span> ساعته
              </span>
            </>
          )}
          {plan.data && !plan.data.plan && !unlimited && (
            <>
              <span aria-hidden>·</span>
              <span>بستهٔ فعالی ندارید</span>
            </>
          )}
        </div>
      </Banner>

      {/* Partial results: each summary card owns its loading/error state. */}
      <div className="grid gap-3 sm:grid-cols-3">
        <SummaryCard
          label="اعتبار باقی‌مانده"
          loading={plan.loading && !plan.data}
          error={plan.error && !plan.data ? plan.error : null}
          onRetry={plan.reload}
          value={
            plan.data
              ? unlimited
                ? "نامحدود"
                : `${formatNumber(Math.floor(plan.data.credit_seconds / 60))} دقیقه`
              : "—"
          }
        />
        <SummaryCard
          label="امتیاز پاداش"
          loading={me.loading && !me.data}
          error={null}
          onRetry={me.reload}
          value={formatNumber(user.reward_points)}
        />
        <SummaryCard
          label="دوستان دعوت‌شده"
          loading={refs.loading && !refs.data}
          error={refs.error && !refs.data ? refs.error : null}
          onRetry={refs.reload}
          value={refs.data ? toFa(refs.data.invited_count) : "—"}
        />
      </div>

      <Group title="شروع سریع">
        <Row
          icon="library"
          title="کتابخانهٔ مطالعاتی"
          meta="بسته‌ها، خروجی‌ها و دانلودها"
          onClick={() => navigate("/app/library")}
        />
        <Row
          icon="review"
          title="مرور پرسش‌ها"
          meta="سؤال‌های ساخته‌شده از بسته‌های شما"
          onClick={() => navigate("/app/review")}
        />
        <Row
          icon="explore"
          title="اکسپلور"
          meta="بانک پرسش‌های تأییدشده"
          onClick={() => navigate("/app/explore")}
        />
        <Row
          icon="gift"
          title="تبدیل امتیاز به اعتبار"
          meta="جوایز و پاداش‌ها"
          onClick={() => navigate("/app/rewards")}
        />
      </Group>

      <p className="pt-1 text-center text-[10px] leading-5 text-faint">
        اعتبار، پرداخت و امتیاز از سرور گاماس خوانده می‌شود.
      </p>
    </div>
  );
}

function SummaryCard({
  label,
  value,
  loading,
  error,
  onRetry,
}: {
  label: string;
  value: string;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  return (
    <div className="rounded-card border border-line bg-surface p-4">
      <p className="text-[11px] text-faint">{label}</p>
      {loading ? (
        <div className="skeleton mt-2 h-5 w-2/3" aria-busy="true" />
      ) : error ? (
        <div className="mt-2">
          <ErrorState compact message={error} onRetry={onRetry} />
        </div>
      ) : (
        <p className="nums mt-1.5 text-lg font-semibold text-text">{value}</p>
      )}
    </div>
  );
}
