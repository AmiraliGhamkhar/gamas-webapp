import { useState } from "react";
import { api, type AdminUserItem, type UserRole } from "../../services/api";
import { useAuth } from "../../auth/AuthContext";
import { describeError, useAsync } from "../../lib/useAsync";
import { toFa } from "../../lib/format";
import { Button, Chip, ScreenHeader, SectionTitle } from "../../ui/primitives";
import { EmptyState, ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

const ROLE_LABEL: Record<UserRole, string> = {
  user: "کاربر",
  admin: "مدیر",
  super_admin: "مدیر ارشد",
};

function roleTone(role: UserRole) {
  if (role === "super_admin") return "brand" as const;
  if (role === "admin") return "ok" as const;
  return "neutral" as const;
}

/**
 * User management backed by `/api/v1/admin/users*`: search, ban/unban and
 * role changes. Role controls render only for super admins — the server
 * enforces the same rule and answers 403 regardless of what is on screen.
 */
export function AdminUsersPage() {
  const { user: me } = useAuth();
  const isSuper = me?.role === "super_admin";
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const users = useAsync(() => api.admin.users(applied, 20, 0), [applied]);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const run = async (fn: () => Promise<void>) => {
    if (busyId !== null) return;
    setNote(null);
    setError(null);
    try {
      await fn();
      users.reload();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusyId(null);
    }
  };

  const toggleBan = (item: AdminUserItem) =>
    run(async () => {
      setBusyId(item.user_id);
      await api.admin.setUserBan(item.user_id, !item.banned);
      setNote(
        item.banned
          ? `دسترسی ${item.display_name || item.email} باز شد.`
          : `حساب ${item.display_name || item.email} ممنوع شد.`,
      );
    });

  const changeRole = (item: AdminUserItem, role: UserRole) =>
    run(async () => {
      setBusyId(item.user_id);
      await api.admin.setUserRole(item.user_id, role);
      setNote(`نقش ${item.display_name || item.email}: ${ROLE_LABEL[role]}`);
    });

  const items = users.data?.users ?? [];

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="کاربران"
        subtitle="جست‌وجو، ممنوعیت و تغییر نقش — تغییر نقش فقط برای مدیر ارشد"
      />

      <form
        className="flex gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          setApplied(query.trim());
        }}
      >
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="ایمیل، نام کاربری یا شناسه…"
          aria-label="جست‌وجوی کاربر"
          className="min-h-[44px] flex-1 rounded-field border border-line bg-surface px-3 text-sm text-text placeholder:text-faint focus:border-brand/50 focus:outline-none"
        />
        <Button type="submit" variant="secondary" icon="search">
          جست‌وجو
        </Button>
      </form>

      {note && <InlineNote>{note}</InlineNote>}
      {error && <InlineNote>{error}</InlineNote>}

      {users.loading && !users.data && <ListSkeleton rows={5} />}
      {users.error && !users.data && (
        <ErrorState message={users.error} onRetry={users.reload} />
      )}
      {users.data && items.length === 0 && (
        <EmptyState
          emblem="chart"
          title="کاربری پیدا نشد"
          description="عبارت دیگری را امتحان کنید."
        />
      )}
      {items.length > 0 && (
        <section className="space-y-2.5">
          <SectionTitle
            title={`${toFa(users.data?.total ?? 0)} کاربر`}
            hint="موجودی اعتبار از دفتر کل خوانده می‌شود."
          />
          {items.map((item) => (
            <div
              key={item.user_id}
              className="flex flex-wrap items-center gap-3 rounded-card border border-line bg-surface px-4 py-3"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="truncate text-sm font-medium text-text">
                    {item.display_name || item.username || item.email}
                  </span>
                  <Chip tone={roleTone(item.role)}>{ROLE_LABEL[item.role]}</Chip>
                  {item.banned && <Chip tone="bad">ممنوع</Chip>}
                  {item.is_unlimited && <Chip tone="brand">نامحدود</Chip>}
                </div>
                <p className="truncate text-[11px] text-faint" dir="auto">
                  {item.email} · شناسه <span className="nums">{toFa(item.user_id)}</span> ·
                  اعتبار {toFa(Math.round(item.available_seconds / 60))} دقیقه
                </p>
              </div>
              <div className="flex items-center gap-2">
                {isSuper && (
                  <label className="flex items-center gap-1.5 text-[11px] text-faint">
                    نقش
                    <select
                      value={item.role}
                      disabled={busyId === item.user_id}
                      onChange={(event) =>
                        changeRole(item, event.target.value as UserRole)
                      }
                      aria-label={`نقش ${item.email}`}
                      className="min-h-[36px] rounded-field border border-line bg-surface px-2 text-xs text-text focus:border-brand/50 focus:outline-none"
                    >
                      <option value="user">کاربر</option>
                      <option value="admin">مدیر</option>
                      <option value="super_admin">مدیر ارشد</option>
                    </select>
                  </label>
                )}
                <Button
                  variant={item.banned ? "secondary" : "danger"}
                  disabled={busyId === item.user_id}
                  onClick={() => toggleBan(item)}
                >
                  {busyId === item.user_id
                    ? "در حال ثبت…"
                    : item.banned
                      ? "رفع ممنوعیت"
                      : "ممنوعیت"}
                </Button>
              </div>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
