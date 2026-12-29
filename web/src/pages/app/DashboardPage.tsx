import { useEffect } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type BookletJob, type MeResponse, type PlanSummaryResponse } from "../../services/api";
import { formatDate, formatNumber, packLabel, splitCredits, toFa } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import { BentoCard, BentoGrid } from "../../ui/BentoGrid";
import { Icon, type IconName } from "../../ui/Icon";
import { KeyTile } from "../../ui/KeyTile";
import { Banner, Button, Card, ScreenHeader } from "../../ui/primitives";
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
  const jobs = useAsync(() => api.listJobs(), []);
  const hasActiveJob = (jobs.data?.jobs ?? []).some((job) => ACTIVE_STATUSES.includes(job.status));
  const reloadJobs = jobs.reload;

  // Poll only while something is queued or running; idle accounts stay quiet.
  useEffect(() => {
    if (!hasActiveJob) return;
    const timer = window.setInterval(reloadJobs, 10000);
    return () => window.clearInterval(timer);
  }, [hasActiveJob, reloadJobs]);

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
  const credit = splitCredits(user.credits);
  const unlimited = Boolean(plan.data?.unlimited);

  return (
    <div className="workspace-page space-y-6">
      <ScreenHeader
        title="داشبورد"
        subtitle={
          plan.data
            ? unlimited
              ? "اعتبار نامحدود فعال است"
              : plan.data.expires_at
                ? `اعتبار فعال تا ${formatDate(plan.data.expires_at)}`
                : "اعتبار شما محدودیت زمانی ندارد"
            : undefined
        }
      />

      {user.banned && (
        <InlineNote>
          دسترسی این حساب محدود شده است؛ برای پیگیری با پشتیبانی گاماس در تماس باشید.
        </InlineNote>
      )}

      <Banner className="dashboard-credit-banner pb-3">
        <div className="dashboard-credit-main">
          <div>
            <p className="dashboard-overline">اعتبار گاماس</p>
            <p className="dashboard-credit-value">
              <span className="nums">{unlimited ? "نامحدود" : credit.value}</span>
              {!unlimited && (
                <span className="dashboard-credit-unit">{credit.unit}</span>
              )}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="primary"
              icon="spark"
              onClick={() => navigate("/app/library")}
            >
              ساخت جزوه
            </Button>
            <Button
              variant="secondary"
              icon="wallet"
              onClick={() => navigate("/app/wallet")}
              className="dashboard-wallet-action"
            >
              کیف پول
            </Button>
          </div>
        </div>
        <div className="dashboard-credit-meta">
          <span>
            امتیاز پاداش: <bdi className="nums">{formatNumber(user.reward_points)}</bdi>
          </span>
          {plan.data?.plan && !unlimited && (
            <>
              <span aria-hidden="true">·</span>
              <span>
                <bdi className="nums">{packLabel(plan.data.plan.credits ?? 0)}</bdi>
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
          <p>پاداش، دعوت‌ها و خروجی‌ها</p>
        </div>
        <BentoGrid className="dashboard-summary-grid">
          <SummaryCard
            icon="doc"
            label="کارهای تکمیل‌شده"
            loading={jobs.loading && !jobs.data}
            error={jobs.error && !jobs.data ? jobs.error : null}
            onRetry={jobs.reload}
            value={
              jobs.data
                ? toFa(jobs.data.jobs.filter((job) => job.status === "completed").length)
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

      <section className="workspace-section" aria-label="کارهای من">
        <div className="workspace-section-heading">
          <h2>کارهای من</h2>
          <p>وضعیت کتابچه‌های در صف و تکمیل‌شده</p>
        </div>
        <JobsOverview
          loading={jobs.loading && !jobs.data}
          error={jobs.error && !jobs.data ? jobs.error : null}
          jobs={jobs.data?.jobs ?? []}
          onRetry={jobs.reload}
        />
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

const ACTIVE_STATUSES = ["queued", "running", "retry_wait"];

const JOB_STATUS_LABEL: Record<string, string> = {
  queued: "در صف",
  running: "در حال پردازش",
  retry_wait: "انتظار تلاش مجدد",
  completed: "تکمیل شد",
  failed: "ناموفق",
  cancelled: "لغو شد",
};

function JobsOverview({
  loading,
  error,
  jobs,
  onRetry,
}: {
  loading: boolean;
  error: string | null;
  jobs: BookletJob[];
  onRetry: () => void;
}) {
  if (loading) return <ListSkeleton rows={2} />;
  if (error) return <ErrorState compact message={error} onRetry={onRetry} />;

  const count = (statuses: string[]) => jobs.filter((job) => statuses.includes(job.status)).length;
  const recent = [...jobs]
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .slice(0, 5);

  return (
    <Card className="space-y-4">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <JobCount label="در صف" value={count(["queued", "retry_wait"])} />
        <JobCount label="در حال پردازش" value={count(["running"])} />
        <JobCount label="تکمیل‌شده" value={count(["completed"])} />
        <JobCount label="ناموفق یا لغوشده" value={count(["failed", "cancelled"])} />
      </div>

      {recent.length === 0 ? (
        <InlineNote>هنوز کاری ثبت نکرده‌اید. از دکمهٔ AI شروع کنید.</InlineNote>
      ) : (
        <ul className="space-y-2">
          {recent.map((job) => (
            <li key={job.job_id} className="flex items-center justify-between gap-3 text-sm">
              <div className="min-w-0">
                <p className="truncate font-medium text-text">
                  {job.result_reference?.title || "کتابچهٔ متنی"}
                </p>
                <p className="text-faint">
                  {JOB_STATUS_LABEL[job.status] ?? job.status} · {formatDate(job.created_at)}
                </p>
              </div>
              {job.status === "completed" ? (
                <Link to="/app/library" className="shrink-0 text-brand">
                  کتابخانه
                </Link>
              ) : (
                <Link to="/app/ai" className="shrink-0 text-brand">
                  پیگیری
                </Link>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function JobCount({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-field border border-line bg-surface2 px-3 py-2">
      <p className="text-[13px] text-faint">{label}</p>
      <p className="nums text-lg font-semibold text-text">{toFa(value)}</p>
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
