import { useState } from "react";
import { api } from "../../services/api";
import { useAsync } from "../../lib/useAsync";
import { toFa } from "../../lib/format";
import { Chip, ScreenHeader, SectionTitle, Segmented, Stat } from "../../ui/primitives";
import { EmptyState, ErrorState, TableRowsSkeleton } from "../../ui/states";

type StatusFilter = "" | "queued" | "running" | "retry_wait" | "completed" | "failed" | "cancelled";

/** Persian labels for durable job types; unknown types show their raw name. */
const JOB_TYPE_LABEL: Record<string, string> = {
  text_booklet: "جزوه از متن",
  media_transcription: "جزوه از صوت/ویدیو",
  document_ingestion: "جزوه از سند/ارائه",
  question_generation: "ساخت سؤال",
  booklet_export: "خروجی جزوه",
};
const STATUS_TONE: Record<string, "neutral" | "brand" | "ok" | "bad"> = {
  queued: "neutral",
  running: "brand",
  retry_wait: "neutral",
  completed: "ok",
  failed: "bad",
  cancelled: "neutral",
};

/** Durable job queue, read from `GET /api/v1/admin/jobs` + live queue stats. */
export function AdminJobsPage() {
  const [status, setStatus] = useState<StatusFilter>("");
  const jobs = useAsync(() => api.admin.jobs(status, 25, 0), [status]);
  const data = jobs.data;
  const queue = data?.queue ?? {};

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="پردازش"
        subtitle="صف کارهای پایدار و نتیجهٔ هر مورد"
        actions={
          <Segmented
            ariaLabel="فیلتر وضعیت"
            value={status}
            onChange={setStatus}
            options={[
              { value: "", label: "همه" },
              { value: "queued", label: "صف" },
              { value: "running", label: "اجرا" },
              { value: "completed", label: "تمام" },
              { value: "failed", label: "ناموفق" },
            ]}
          />
        }
      />

      {data && (
        <div className="grid grid-cols-2 gap-4 rounded-card border border-line bg-surface p-4 sm:grid-cols-4">
          <Stat label="در صف" value={toFa(Number(queue["pending"] ?? 0))} icon="clock" />
          <Stat label="در حال اجرا" value={toFa(Number(queue["running"] ?? 0))} icon="refresh" />
          <Stat label="کامل‌شده" value={toFa(Number(queue["completed"] ?? 0))} icon="check" />
          <Stat label="ناموفق" value={toFa(Number(queue["failed"] ?? 0))} icon="alert" />
        </div>
      )}

      {jobs.loading && !data && <TableRowsSkeleton rows={5} />}
      {jobs.error && !data && <ErrorState message={jobs.error} onRetry={jobs.reload} />}
      {data && data.jobs.length === 0 && (
        <EmptyState
          emblem="chart"
          title="کاری در این وضعیت نیست"
          description="صف خالی است؛ کارهای تازه به‌محض ثبت اینجا دیده می‌شوند."
        />
      )}
      {data && data.jobs.length > 0 && (
        <section className="space-y-2.5">
          <SectionTitle
            title={`${toFa(data.total)} کار`}
            hint="بدون payload خصوصی؛ فقط وضعیت و پیشرفت."
          />
          <div className="overflow-x-auto rounded-card border border-line bg-surface">
            <table className="w-full text-start text-xs">
              <thead>
                <tr className="border-b border-line text-faint">
                  <th className="px-3 py-2 text-start font-medium">کار</th>
                  <th className="px-3 py-2 text-start font-medium">کاربر</th>
                  <th className="px-3 py-2 text-start font-medium">وضعیت</th>
                  <th className="px-3 py-2 text-start font-medium">پیشرفت</th>
                  <th className="px-3 py-2 text-start font-medium">ثبت</th>
                </tr>
              </thead>
              <tbody>
                {data.jobs.map((job) => (
                  <tr key={job.job_id} className="border-b border-line/60 last:border-0">
                    <td className="px-3 py-2.5">
                      <span className="block truncate font-medium text-text">
                        {JOB_TYPE_LABEL[job.job_type] ?? job.job_type}
                      </span>
                      <span className="block truncate text-[13px] text-faint" dir="ltr">
                        {job.stage}
                      </span>
                    </td>
                    <td className="nums px-3 py-2.5 text-faint">{toFa(job.user_id)}</td>
                    <td className="px-3 py-2.5">
                      <Chip tone={STATUS_TONE[job.status] ?? "neutral"}>{job.status}</Chip>
                    </td>
                    <td className="nums px-3 py-2.5 text-muted">
                      {toFa(job.progress)}٪
                    </td>
                    <td className="nums px-3 py-2.5 text-faint" dir="ltr">
                      {job.created_at.slice(0, 16).replace("T", " ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
