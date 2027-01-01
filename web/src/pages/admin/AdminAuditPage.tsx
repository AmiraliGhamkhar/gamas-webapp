import { useState } from "react";
import { api } from "../../services/api";
import { useAsync } from "../../lib/useAsync";
import { toFa } from "../../lib/format";
import { Button, Chip, ScreenHeader, SectionTitle } from "../../ui/primitives";
import { EmptyState, ErrorState, TableRowsSkeleton } from "../../ui/states";

const ACTION_TONE: Record<string, "neutral" | "brand" | "ok" | "bad"> = {
  role_change: "brand",
  article_publish: "ok",
  article_delete: "bad",
  grant_credit: "brand",
  user_banned: "bad",
  user_unbanned: "ok",
  payment_approved: "ok",
  payment_rejected: "bad",
  explore_moderate: "brand",
  category_rename: "neutral",
  article_create: "neutral",
  article_update: "neutral",
  article_unpublish: "neutral",
  article_archive: "neutral",
};

/**
 * The audit trail (`GET /api/v1/admin/audit`): rows are written by the
 * repository inside the same transaction as the change they describe, so
 * this feed cannot be edited from any administrative screen.
 */
export function AdminAuditPage() {
  const [offset, setOffset] = useState(0);
  const audit = useAsync(() => api.admin.audit(50, offset), [offset]);
  const data = audit.data;

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="گزارش ممیزی"
        subtitle="اقدامات حساس؛ فقط‌خواندنی و قابل انتساب به نشست انجام‌دهنده"
      />

      {audit.loading && !data && <TableRowsSkeleton rows={6} />}
      {audit.error && !data && (
        <ErrorState message={audit.error} onRetry={audit.reload} />
      )}
      {data && data.entries.length === 0 && (
        <EmptyState
          emblem="chart"
          title="هنوز اقدامی ثبت نشده"
          description="تغییر نقش، انتشار مقاله، افزودن اعتبار و بررسی پرداخت اینجا دیده می‌شوند."
        />
      )}
      {data && data.entries.length > 0 && (
        <section className="space-y-2.5">
          <SectionTitle title={`${toFa(data.total)} رویداد ممیزی`} />
          <div className="overflow-x-auto rounded-card border border-line bg-surface">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-line text-faint">
                  <th className="px-3 py-2 text-start font-medium">زمان</th>
                  <th className="px-3 py-2 text-start font-medium">مدیر</th>
                  <th className="px-3 py-2 text-start font-medium">اقدام</th>
                  <th className="px-3 py-2 text-start font-medium">جزئیات</th>
                  <th className="px-3 py-2 text-start font-medium">موضوع</th>
                </tr>
              </thead>
              <tbody>
                {data.entries.map((entry, index) => (
                  <tr
                    key={`${entry.created_at}-${index}`}
                    className="border-b border-line/60 last:border-0"
                  >
                    <td className="nums px-3 py-2.5 text-faint" dir="ltr">
                      {entry.created_at.slice(0, 16).replace("T", " ")}
                    </td>
                    <td className="nums px-3 py-2.5 text-muted">
                      {toFa(entry.admin_id)}
                    </td>
                    <td className="px-3 py-2.5">
                      <Chip tone={ACTION_TONE[entry.action] ?? "neutral"}>
                        {entry.action}
                      </Chip>
                    </td>
                    <td className="max-w-[32ch] truncate px-3 py-2.5 text-muted">
                      {entry.detail ?? "—"}
                    </td>
                    <td className="nums px-3 py-2.5 text-faint">
                      {entry.subject_user !== null ? toFa(entry.subject_user) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex items-center justify-center gap-3">
            <Button
              variant="secondary"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - 50))}
            >
              قبلی
            </Button>
            <span className="text-[13px] text-faint">
              {toFa(offset + 1)}–{toFa(Math.min(offset + data.entries.length, data.total))} از{" "}
              {toFa(data.total)}
            </span>
            <Button
              variant="secondary"
              disabled={offset + 50 >= data.total}
              onClick={() => setOffset(offset + 50)}
            >
              بعدی
            </Button>
          </div>
        </section>
      )}
    </div>
  );
}
