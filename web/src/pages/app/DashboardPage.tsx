import { useNavigate } from "react-router-dom";
import { api, type MeResponse, type PlanSummaryResponse } from "../../services/api";
import { formatDate, formatNumber, splitCredit, toFa } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import { BentoCard, BentoGrid } from "../../ui/BentoGrid";
import { Icon, type IconName } from "../../ui/Icon";
import { KeyTile } from "../../ui/KeyTile";
import { Button, Banner, ScreenHeader } from "../../ui/primitives";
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
      <div className="workspace-page space-y-4">
        <ScreenHeader title="داشبورد" />
        <ErrorState message={me.error ?? "خطای نامشخص"} onRetry={me.reload} />
      </div>
    );
  }

  const user = me.data;
  const credit = splitCredit(user.credit_seconds);
  const unlimited = Boolean(plan.data?.unlimited);

  return (
    <div className="workspace-page space-y-6">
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

      <Banner className="dashboard-credit-banner">
        <div className="dashboard-credit-main">
          <div>
            <p className="dashboard-overline">اعتبار گاماس</p>
            <p className="dashboard-credit-value">
              <span className="nums">{unlimited ? "نامحدود" : credit.value}</span>
              {!unlimited && (
                <span className="dashboard-credit-unit">
                  {credit.unit}
                  {credit.rest ? ` و ${credit.rest}` : ""}
                </span>
              )}
            </p>
          </div>
          <Button
            variant="secondary"
            icon="wallet"
            onClick={() => navigate("/app/wallet")}
            className="dashboard-wallet-action"
          >
            کیف پول
          </Button>
        </div>
        <div className="dashboard-credit-meta">
          <span>
            امتیاز پاداش: <bdi className="nums">{formatNumber(user.reward_points)}</bdi>
          </span>
          {plan.data?.plan && !unlimited && (
            <>
              <span aria-hidden="true">·</span>
              <span>
                بستهٔ <bdi className="nums">{toFa(plan.data.plan.hours ?? 0)}</bdi> ساعته
              </span>
            </>
          )}
          {plan.data && !plan.data.plan && !unlimited && (
            <>
              <span aria-hidden="true">·</span>
              <span>بستهٔ فعالی ندارید</span>
            </>
          )}
        </div>
      </Banner>

      <section className="workspace-section" aria-label="خلاصهٔ حساب">
        <div className="workspace-section-heading">
          <h2>خلاصهٔ حساب</h2>
          <p>اعتبار، پاداش و دعوت‌ها</p>
        </div>
        <BentoGrid className="dashboard-summary-grid">
          <SummaryCard
            icon="clock"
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
            icon="gift"
            label="امتیاز پاداش"
            loading={me.loading && !me.data}
            error={null}
            onRetry={me.reload}
            value={formatNumber(user.reward_points)}
          />
          <SummaryCard
            icon="send"
            label="دوستان دعوت‌شده"
            loading={refs.loading && !refs.data}
            error={refs.error && !refs.data ? refs.error : null}
            onRetry={refs.reload}
            value={refs.data ? toFa(refs.data.invited_count) : "—"}
          />
        </BentoGrid>
      </section>

      <section className="workspace-section" aria-label="شروع سریع">
        <div className="workspace-section-heading">
          <h2>شروع سریع</h2>
          <p>رفتن مستقیم به ابزارهای مطالعه</p>
        </div>
        <div className="dashboard-quick-grid">
          <KeyTile
            title="کتابخانه"
            description="بسته‌ها، جزوه‌ها و فایل‌ها"
            glyph={<Icon name="library" size={18} />}
            hot
            to="/app/library"
          />
          <KeyTile
            title="مرور"
            description="سؤال‌های ساخته‌شده از بسته‌ها"
            glyph={<Icon name="review" size={18} />}
            to="/app/review"
          />
          <KeyTile
            title="اکسپلور"
            description="پرسش‌های دانشگاهی منبع‌دار"
            glyph={<Icon name="explore" size={18} />}
            to="/app/explore"
          />
          <KeyTile
            title="گفتار محلی"
            description="رونویسی صوت روی همین دستگاه"
            glyph={<Icon name="audio" size={18} />}
            to="/app/tinyasr"
          />
        </div>
      </section>

      <p className="workspace-source-note">
        اعتبار، پرداخت و امتیاز از سرور گاماس خوانده می‌شود.
      </p>
    </div>
  );
}

function SummaryCard({
  icon,
  label,
  value,
  loading,
  error,
  onRetry,
}: {
  icon: IconName;
  label: string;
  value: string;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  return (
    <BentoCard className="dashboard-summary-card">
      <div className="dashboard-summary-label">
        <Icon name={icon} size={16} />
        <span>{label}</span>
      </div>
      {loading ? (
        <div className="skeleton mt-3 h-6 w-2/3" aria-busy="true" />
      ) : error ? (
        <div className="mt-3">
          <ErrorState compact message={error} onRetry={onRetry} />
        </div>
      ) : (
        <p className="dashboard-summary-value nums">{value}</p>
      )}
    </BentoCard>
  );
}
