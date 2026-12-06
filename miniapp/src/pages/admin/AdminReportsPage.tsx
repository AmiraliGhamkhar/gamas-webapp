import { useState } from "react";
import { api } from "../../services/api";
import { useAsync } from "../../lib/useAsync";
import { toFa } from "../../lib/format";
import { Chip, ScreenHeader, SectionTitle, Segmented, Stat } from "../../ui/primitives";
import { ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

type Period = "7d" | "30d" | "all";

/** `GET /api/v1/admin/reports` — the same reporting repository the bot uses. */
export function AdminReportsPage() {
  const [period, setPeriod] = useState<Period>("7d");
  const reports = useAsync(() => api.admin.reports(period), [period]);
  const data = reports.data;
  const report = data?.report;

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="گزارش‌ها"
        subtitle="گزارش عملیاتی واقعی؛ همان مخزن گزارش ربات"
        actions={
          <Segmented
            ariaLabel="بازهٔ گزارش"
            value={period}
            onChange={setPeriod}
            options={[
              { value: "7d", label: "۷ روز" },
              { value: "30d", label: "۳۰ روز" },
              { value: "all", label: "کل" },
            ]}
          />
        }
      />

      {reports.loading && !data && <ListSkeleton rows={5} />}
      {reports.error && !data && (
        <ErrorState message={reports.error} onRetry={reports.reload} />
      )}
      {report && (
        <div className="space-y-5">
          <section className="rounded-card border border-line bg-surface p-4">
            <SectionTitle title="کاربران" />
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
              <Stat label="کل" value={toFa(Number(report.users.total ?? 0))} icon="account" />
              <Stat label="تازه" value={toFa(Number(report.users.new ?? 0))} icon="spark" />
              <Stat label="فعال" value={toFa(Number(report.users.active ?? 0))} icon="trend" />
              <Stat label="ممنوع" value={toFa(Number(report.users.banned ?? 0))} icon="lock" />
              <Stat label="نامحدود" value={toFa(Number(report.users.unlimited ?? 0))} icon="gift" />
            </div>
          </section>

          <section className="rounded-card border border-line bg-surface p-4 space-y-3">
            <SectionTitle
              title="پردازش"
              hint={`نرخ موفقیت: ${
                report.processing.success_rate === null
                  ? "—"
                  : toFa(Math.round(report.processing.success_rate * 100)) + "٪"
              }`}
            />
            <div className="flex flex-wrap gap-2">
              {Object.entries(report.processing.by_status).map(([status, count]) => (
                <Chip key={status} tone="neutral">
                  <span dir="ltr">{status}</span> · {toFa(count)}
                </Chip>
              ))}
            </div>
            {report.processing.errors.length > 0 && (
              <div className="space-y-1">
                <p className="text-[11px] font-medium text-faint">خطاها</p>
                {report.processing.errors.map((item) => (
                  <p key={item.kind} className="text-[11px] leading-6 text-muted">
                    <span dir="ltr">{item.kind}</span> · {toFa(item.count)}
                  </p>
                ))}
              </div>
            )}
            {report.processing.series.length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full text-[11px]">
                  <thead>
                    <tr className="border-b border-line text-faint">
                      <th className="px-2 py-1.5 text-start font-medium">روز</th>
                      <th className="px-2 py-1.5 text-start font-medium">کاربر تازه</th>
                      <th className="px-2 py-1.5 text-start font-medium">کار</th>
                      <th className="px-2 py-1.5 text-start font-medium">تحویل</th>
                      <th className="px-2 py-1.5 text-start font-medium">ناموفق</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.processing.series.map((row) => (
                      <tr key={row.day} className="border-b border-line/50 last:border-0">
                        <td className="nums px-2 py-1.5" dir="ltr">{row.day}</td>
                        <td className="nums px-2 py-1.5">{toFa(row.new_users)}</td>
                        <td className="nums px-2 py-1.5">{toFa(row.jobs)}</td>
                        <td className="nums px-2 py-1.5">{toFa(row.delivered)}</td>
                        <td className="nums px-2 py-1.5">{toFa(row.undelivered)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="rounded-card border border-line bg-surface p-4">
            <SectionTitle title="پرداخت‌ها" />
            <div className="flex flex-wrap gap-2">
              {Object.entries(report.payments.by_status).map(([status, value]) => (
                <Chip key={status} tone="neutral">
                  <span dir="ltr">{status}</span> · {toFa(value.count)} ·{" "}
                  {toFa(value.toman)} تومان
                </Chip>
              ))}
            </div>
          </section>

          {data.engines.length > 0 && (
            <section className="rounded-card border border-line bg-surface p-4">
              <SectionTitle title="موتورهای گفتار" />
              <div className="flex flex-wrap gap-2">
                {data.engines.map((engine) => (
                  <Chip key={engine.engine} tone="brand">
                    <span dir="ltr">{engine.engine}</span> · {toFa(engine.count)}
                  </Chip>
                ))}
              </div>
            </section>
          )}
        </div>
      )}
      {reports.error && report && <InlineNote>{reports.error}</InlineNote>}
    </div>
  );
}
