import { useState } from "react";
import { api } from "../../services/api";
import { useAsync } from "../../lib/useAsync";
import { toFa } from "../../lib/format";
import { ScreenHeader, SectionTitle, Segmented, Stat } from "../../ui/primitives";
import { ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

type Period = "24h" | "7d" | "30d";

/**
 * Real operational numbers from `GET /api/v1/admin/overview` — user counts,
 * processing outcomes, queue depth, payment backlog and blog inventory. Every
 * figure is computed by the server's reporting repository; nothing here is
 * simulated on the client.
 */
export function AdminOverviewPage() {
  const [period, setPeriod] = useState<Period>("7d");
  const overview = useAsync(() => api.admin.overview(period), [period]);
  const data = overview.data;

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="نمای کلی"
        subtitle="آمار واقعی سامانه در بازهٔ انتخابی"
        actions={
          <Segmented
            ariaLabel="بازهٔ زمانی"
            value={period}
            onChange={setPeriod}
            options={[
              { value: "24h", label: "۲۴ ساعت" },
              { value: "7d", label: "۷ روز" },
              { value: "30d", label: "۳۰ روز" },
            ]}
          />
        }
      />

      {overview.loading && !data && <ListSkeleton rows={4} />}
      {overview.error && !data && (
        <ErrorState message={overview.error} onRetry={overview.reload} />
      )}
      {data && (
        <div className="space-y-5">
          <section className="rounded-card border border-line bg-surface p-4">
            <SectionTitle title="کاربران" />
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
              <Stat label="کل کاربران" value={toFa(data.users.total)} icon="account" />
              <Stat label="تازه در بازه" value={toFa(data.users.new)} icon="spark" />
              <Stat label="فعال در بازه" value={toFa(data.users.active)} icon="trend" />
              <Stat label="ممنوع‌شده" value={toFa(data.users.banned)} icon="lock" />
              <Stat
                label="نامحدود"
                value={toFa(data.users.unlimited)}
                icon="gift"
              />
            </div>
          </section>

          <section className="rounded-card border border-line bg-surface p-4">
            <SectionTitle title="پردازش" hint="وضعیت ارسال‌ها در بازهٔ انتخابی" />
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <Stat
                label="کل"
                value={toFa(data.processing.terminal + 0)}
                icon="cards"
              />
              <Stat label="تحویل‌شده" value={toFa(data.processing.delivered)} icon="check" />
              <Stat label="ناقص" value={toFa(data.processing.partial)} icon="alert" />
              <Stat label="ناموفق" value={toFa(data.processing.undelivered)} icon="close" />
            </div>
            <p className="mt-3 text-[11px] leading-6 text-faint">
              نرخ موفقیت:{" "}
              {data.processing.success_rate === null
                ? "—"
                : toFa(Math.round(data.processing.success_rate * 100)) + "٪"}
              {Object.keys(data.processing.by_status).length > 0 && (
                <span className="nums" dir="ltr">
                  {" · "}
                  {Object.entries(data.processing.by_status)
                    .map(([status, count]) => `${status}=${count}`)
                    .join("  ")}
                </span>
              )}
            </p>
          </section>

          <section className="grid gap-4 sm:grid-cols-2">
            <div className="rounded-card border border-line bg-surface p-4 space-y-3">
              <SectionTitle title="صف پردازش" />
              <div className="grid grid-cols-2 gap-4">
                <Stat
                  label="در صف"
                  value={toFa(Number(data.queue["pending"] ?? 0))}
                  icon="clock"
                />
                <Stat
                  label="در حال اجرا"
                  value={toFa(Number(data.queue["running"] ?? 0))}
                  icon="refresh"
                />
                <Stat
                  label="ناموفق"
                  value={toFa(Number(data.queue["failed"] ?? 0))}
                  icon="alert"
                />
                <Stat
                  label="کهنه‌ترین صف"
                  value={data.queue["oldest_pending_at"] ? String(data.queue["oldest_pending_at"]).slice(11, 16) : "—"}
                  hint={data.queue["oldest_pending_at"] ? String(data.queue["oldest_pending_at"]).slice(0, 10) : undefined}
                  icon="info"
                />
              </div>
            </div>
            <div className="rounded-card border border-line bg-surface p-4 space-y-3">
              <SectionTitle title="پرداخت‌ها و مجله" />
              <div className="grid grid-cols-2 gap-4">
                <Stat
                  label="در انتظار بررسی"
                  value={toFa(data.pending_review_payments)}
                  icon="doc"
                />
                <Stat
                  label="انقضای اعتبار"
                  value={toFa(data.payments.expiring.count)}
                  hint={`تا ${toFa(data.payments.expiring.within_days)} روز`}
                  icon="wallet"
                />
                <Stat label="مقالهٔ منتشرشده" value={toFa(data.blog.published)} icon="text" />
                <Stat label="پیش‌نویس" value={toFa(data.blog.draft)} icon="sheet" />
              </div>
            </div>
          </section>

          <InlineNote>
            این اعداد مستقیم از پایگاه‌داده و صف کارها خوانده می‌شوند؛ آخرین
            تحویل موفق: {data.health.last_success ?? "—"} · حجم DB:{" "}
            {toFa(Math.round(data.health.db_bytes / 1024))} کیلوبایت
          </InlineNote>
        </div>
      )}
    </div>
  );
}
