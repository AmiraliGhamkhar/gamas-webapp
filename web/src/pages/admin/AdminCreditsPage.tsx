import { useState } from "react";
import { api } from "../../services/api";
import { useAuth } from "../../auth/AuthContext";
import { describeError, useAsync } from "../../lib/useAsync";
import { formatCredits, formatNumber, toFa } from "../../lib/format";
import { Button, ScreenHeader, SectionTitle } from "../../ui/primitives";
import { EmptyState, ErrorState, InlineNote, TableRowsSkeleton } from "../../ui/states";

/**
 * Credit transactions across accounts (`GET /api/v1/admin/credit-events`) and
 * super-admin-only grants (`POST /api/v1/admin/credits/grant`). The ledger is
 * append-only: a grant inserts one lot plus one audit row; there is no
 * silent balance edit anywhere.
 */
export function AdminCreditsPage() {
  const { user: me } = useAuth();
  const isSuper = me?.role === "super_admin";
  const [userFilter, setUserFilter] = useState("");
  const [applied, setApplied] = useState<number | null>(null);
  const events = useAsync(
    () => api.admin.creditEvents(applied, 50, 0),
    [applied],
  );

  const [grant, setGrant] = useState({ user_id: "", credits: "100", note: "" });
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const submitGrant = async () => {
    if (busy) return;
    setNote(null);
    setError(null);
    setBusy(true);
    try {
      const result = await api.admin.grantCredit({
        user_id: Number(grant.user_id),
        credits: Number(grant.credits),
        note: grant.note.trim(),
      });
      setNote(
        `${formatCredits(result.credits)} به کاربر ${toFa(result.user_id)} اضافه شد؛ ماندهٔ فعلی ${formatCredits(result.available_credits)}.`,
      );
      setGrant({ user_id: "", credits: "100", note: "" });
      events.reload();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const data = events.data;
  const items = data?.events ?? [];

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="تراکنش‌های اعتباری"
        subtitle="دفتر کل فقط افزودنی است؛ هر افزایش با شناسهٔ مدیر ثبت می‌شود"
      />

      {isSuper && (
        <section className="rounded-card border border-brand/30 bg-brandSoft/30 p-4 space-y-3">
          <SectionTitle
            title="افزودن اعتبار"
            hint="فقط مدیر ارشد؛ شناسهٔ کاربر باید موجود باشد."
          />
          <div className="grid gap-2 sm:grid-cols-4">
            <input
              value={grant.user_id}
              onChange={(event) =>
                setGrant({ ...grant, user_id: event.target.value.replace(/[^\d-]/g, "") })
              }
              placeholder="شناسهٔ کاربر"
              aria-label="شناسهٔ کاربر"
              className="nums min-h-[44px] rounded-field border border-line bg-surface px-3 text-sm focus:border-brand/50 focus:outline-none"
              dir="ltr"
            />
            <input
              value={grant.credits}
              onChange={(event) =>
                setGrant({ ...grant, credits: event.target.value.replace(/\D/g, "") })
              }
              placeholder="اعتبار"
              aria-label="اعتبار"
              className="nums min-h-[44px] rounded-field border border-line bg-surface px-3 text-sm focus:border-brand/50 focus:outline-none"
              dir="ltr"
            />
            <input
              value={grant.note}
              onChange={(event) => setGrant({ ...grant, note: event.target.value })}
              placeholder="دلیل (در ردیف ممیزی ثبت می‌شود)"
              aria-label="دلیل افزودن اعتبار"
              className="min-h-[44px] rounded-field border border-line bg-surface px-3 text-sm focus:border-brand/50 focus:outline-none"
            />
            <Button
              variant="primary"
              disabled={
                busy ||
                !grant.user_id ||
                !grant.credits ||
                !grant.note.trim()
              }
              onClick={() => void submitGrant()}
            >
              {busy ? "در حال ثبت…" : "افزودن"}
            </Button>
          </div>
        </section>
      )}

      {note && <InlineNote>{note}</InlineNote>}
      {error && <InlineNote>{error}</InlineNote>}

      <form
        className="flex gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          const raw = userFilter.trim();
          setUserFilter(raw);
          setApplied(raw ? Number(raw) : null);
        }}
      >
        <input
          value={userFilter}
          onChange={(event) => setUserFilter(event.target.value)}
          placeholder="فیلتر با شناسهٔ کاربر…"
          aria-label="فیلتر کاربر"
          className="nums min-h-[44px] flex-1 rounded-field border border-line bg-surface px-3 text-sm focus:border-brand/50 focus:outline-none"
          dir="ltr"
        />
        <Button type="submit" variant="secondary" icon="search">
          اعمال
        </Button>
      </form>

      {events.loading && !data && <TableRowsSkeleton rows={5} />}
      {events.error && !data && (
        <ErrorState message={events.error} onRetry={events.reload} />
      )}
      {data && items.length === 0 && (
        <EmptyState
          emblem="chart"
          title="تراکنشی ثبت نشده"
          description="افزایش‌ها و مصرف‌های اعتبار اینجا دیده می‌شوند."
        />
      )}
      {items.length > 0 && (
        <section className="space-y-2.5">
          <SectionTitle title={`${toFa(data?.total ?? 0)} رویداد`} />
          <div className="overflow-x-auto rounded-card border border-line bg-surface">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-line text-faint">
                  <th className="px-3 py-2 text-start font-medium">کاربر</th>
                  <th className="px-3 py-2 text-start font-medium">اعتبار</th>
                  <th className="px-3 py-2 text-start font-medium">نوع</th>
                  <th className="px-3 py-2 text-start font-medium">شرح</th>
                  <th className="px-3 py-2 text-start font-medium">زمان</th>
                </tr>
              </thead>
              <tbody>
                {items.map((event) => (
                  <tr key={event.event_id} className="border-b border-line/60 last:border-0">
                    <td className="nums px-3 py-2.5 text-muted">{toFa(event.user_id)}</td>
                    <td
                      className={`nums px-3 py-2.5 font-medium ${
                        event.amount_credits >= 0 ? "text-ok" : "text-bad"
                      }`}
                    >
                      {event.amount_credits >= 0 ? "+" : "−"}
                      {formatNumber(Math.abs(event.amount_credits))}
                    </td>
                    <td className="px-3 py-2.5 text-muted" dir="ltr">
                      {event.transaction_type}
                    </td>
                    <td className="max-w-[24ch] truncate px-3 py-2.5 text-faint">
                      {event.description ?? "—"}
                    </td>
                    <td className="nums px-3 py-2.5 text-faint" dir="ltr">
                      {event.created_at.slice(0, 16).replace("T", " ")}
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
