import { useState } from "react";
import { api, AdminPendingItem } from "../../services/api";
import { describeError, useAsync } from "../../lib/useAsync";
import { Button, Chip, Group, Row, ScreenHeader, SectionTitle } from "../../ui/primitives";
import { EmptyState, ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

/**
 * Admin moderation for the Explore question bank. Admin permission is decided
 * by the server (`ADMIN_IDS`); this screen only renders what the API returns
 * and reports the outcome it was given.
 */
export function AdminPage() {
  const pending = useAsync(api.admin.pendingExplore, []);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const moderate = async (item: AdminPendingItem, action: "approve" | "reject") => {
    if (busyId !== null) return;
    setBusyId(item.question_id);
    setNote(null);
    setError(null);
    try {
      const result = await api.admin.moderateExplore(item.question_id, action);
      setNote(
        action === "approve"
          ? `پرسش #${result.question_id} تأیید شد.`
          : `پرسش #${result.question_id} رد شد.`,
      );
      pending.reload();
    } catch (err) {
      setError(describeError(err) || "انجام عملیات ممکن نشد.");
    } finally {
      setBusyId(null);
    }
  };

  const items = pending.data?.items ?? [];

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="مدیریت محتوا"
        subtitle="بررسی پرسش‌های در انتظار تأیید اکسپلور"
        onBack={() => window.history.back()}
      />

      {note && <InlineNote>{note}</InlineNote>}
      {error && <InlineNote>{error}</InlineNote>}

      <section className="space-y-2.5">
        <SectionTitle
          title="در انتظار بررسی"
          hint="پس از تأیید، پرسش در فید اکسپلور نمایش داده می‌شود."
        />
        {pending.loading && !pending.data && <ListSkeleton rows={3} />}
        {pending.error && !pending.data && (
          <ErrorState message={pending.error} onRetry={pending.reload} />
        )}
        {pending.data && items.length === 0 && (
          <EmptyState
            emblem="chart"
            title="پرسشی در انتظار بررسی نیست"
            description="همهٔ پرسش‌های ارسال‌شده بررسی شده‌اند."
          />
        )}
        {pending.data && items.length > 0 && (
          <Group listClassName="stagger">
            {items.map((item) => (
              <div key={item.question_id} className="space-y-2.5 px-4 py-4">
                <div className="flex flex-wrap items-center gap-2">
                  <Chip tone="brand">
                    #{item.question_id} · {item.topic || "بدون موضوع"}
                  </Chip>
                  <Chip tone="neutral">{item.difficulty}</Chip>
                </div>
                <p className="text-sm leading-7 text-text">{item.question_text}</p>
                <ul className="space-y-1">
                  {item.options.map((option, index) => (
                    <li
                      key={index}
                      className={`rounded-field border px-3 py-2 text-xs leading-6 ${
                        index === item.correct_index
                          ? "border-ok/35 bg-okSoft/40 text-okInk"
                          : "border-line bg-surface2 text-muted"
                      }`}
                    >
                      {index + 1}. {option}
                    </li>
                  ))}
                </ul>
                {item.explanation && (
                  <p className="rounded-field bg-surface2 px-3 py-2 text-[11px] leading-6 text-faint">
                    {item.explanation}
                  </p>
                )}
                <div className="flex items-center gap-2">
                  <Button
                    variant="primary"
                    icon="check"
                    disabled={busyId !== null}
                    onClick={() => void moderate(item, "approve")}
                  >
                    {busyId === item.question_id ? "در حال ارسال…" : "تأیید"}
                  </Button>
                  <Button
                    variant="danger"
                    icon="close"
                    disabled={busyId !== null}
                    onClick={() => void moderate(item, "reject")}
                  >
                    رد
                  </Button>
                </div>
              </div>
            ))}
          </Group>
        )}
      </section>

      <p className="pt-1 text-center text-[10px] leading-5 text-faint">
        مجوز مدیریت را سرور تعیین می‌کند؛ درخواست‌های بدون مجوز ۴۰۳ می‌شوند.
      </p>
    </div>
  );
}
