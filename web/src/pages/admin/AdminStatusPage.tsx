import { api } from "../../services/api";
import { useAsync } from "../../lib/useAsync";
import { toFa } from "../../lib/format";
import { ScreenHeader, SectionTitle, Stat } from "../../ui/primitives";
import { ErrorState, InlineNote, ListSkeleton } from "../../ui/states";
import { ProviderStatusSection } from "./ProviderStatusSection";

function formatBytes(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${toFa(Math.round(bytes / 1024 / 1024))} مگابایت`;
  return `${toFa(Math.round(bytes / 1024))} کیلوبایت`;
}

/** `GET /api/v1/admin/status`: DB health probe, queue, schema, runtime totals. */
export function AdminStatusPage() {
  const status = useAsync(() => api.admin.status(), []);
  const data = status.data;

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="وضعیت عملیاتی"
        subtitle="کاوش سلامت پایگاه‌داده، صف کارها و نسخهٔ اسکیما"
        actions={
          <button
            type="button"
            onClick={status.reload}
            className="pressable rounded-field border border-line px-3 py-2 text-xs text-muted hover:bg-surface2"
          >
            تازه‌سازی
          </button>
        }
      />

      {status.loading && !data && <ListSkeleton rows={3} />}
      {status.error && !data && (
        <ErrorState message={status.error} onRetry={status.reload} />
      )}
      {data && (
        <div className="space-y-5">
          <section className="rounded-card border border-line bg-surface p-4">
            <SectionTitle title="پایگاه‌داده" />
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <Stat
                label="کاوش"
                value={
                  data.health.probe_ok === null
                    ? "—"
                    : data.health.probe_ok
                      ? "سالم"
                      : "خراب"
                }
                hint={
                  data.health.probe_seconds !== null
                    ? `${data.health.probe_seconds}s`
                    : undefined
                }
                icon="info"
              />
              <Stat label="حجم DB" value={formatBytes(data.health.db_bytes)} icon="doc" />
              <Stat label="WAL" value={formatBytes(data.health.wal_bytes)} icon="cards" />
              <Stat
                label="آخرین تحویل"
                value={data.health.last_success ? data.health.last_success.slice(0, 16).replace("T", " ") : "—"}
                icon="check"
              />
            </div>
            <p className="mt-3 text-[13px] text-faint">
              نسخهٔ اسکیما: <span className="nums" dir="ltr">{data.schema_version ?? "—"}</span>
            </p>
          </section>

          <section className="rounded-card border border-line bg-surface p-4">
            <SectionTitle title="صف کارها" />
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <Stat label="در صف" value={toFa(Number(data.queue["pending"] ?? 0))} icon="clock" />
              <Stat label="در حال اجرا" value={toFa(Number(data.queue["running"] ?? 0))} icon="refresh" />
              <Stat label="کامل" value={toFa(Number(data.queue["completed"] ?? 0))} icon="check" />
              <Stat label="ناموفق" value={toFa(Number(data.queue["failed"] ?? 0))} icon="alert" />
            </div>
            <p className="mt-3 text-[13px] text-faint">
              اجاره‌های منقضی: {toFa(Number(data.queue["expired_leases"] ?? 0))} ·
              قدیمی‌ترین صف:{" "}
              <span className="nums" dir="ltr">
                {String(data.queue["oldest_pending_at"] ?? "—")}
              </span>
            </p>
          </section>

          {data.providers && <ProviderStatusSection providers={data.providers} />}

          <section className="grid gap-4 sm:grid-cols-2">
            <div className="rounded-card border border-line bg-surface p-4 space-y-2">
              <SectionTitle title="مجله" />
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <Stat label="منتشر" value={toFa(data.blog.published)} icon="text" />
                <Stat label="پیش‌نویس" value={toFa(data.blog.draft)} icon="sheet" />
                <Stat label="بایگانی" value={toFa(data.blog.archived)} icon="library" />
              </div>
              <p className="text-[13px] text-faint">
                پرداخت در انتظار بررسی: {toFa(data.pending_review_payments)}
              </p>
            </div>
            <div className="rounded-card border border-line bg-surface p-4 space-y-2">
              <SectionTitle title="شمارنده‌های تجمعی" hint="از آخرین خاموشی مرتب" />
              {Object.keys(data.runtime_metrics).length === 0 ? (
                <InlineNote>هنوز شمارنده‌ای ثبت نشده است.</InlineNote>
              ) : (
                <ul className="space-y-1">
                  {Object.entries(data.runtime_metrics).map(([key, value]) => (
                    <li
                      key={key}
                      className="flex items-center justify-between text-[13px] text-muted"
                    >
                      <span dir="ltr">{key}</span>
                      <span className="nums">{toFa(value)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
