import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { Icon, type IconName } from "../../ui/Icon";

/**
 * The administrative shell. Section links are convenience only: every route
 * below renders what its API returned, and the server answers 403 for any
 * caller whose role does not meet the route's requirement.
 */
const SECTIONS: { to: string; label: string; icon: IconName; end?: boolean }[] = [
  { to: "/admin", label: "نمای کلی", icon: "home", end: true },
  { to: "/admin/users", label: "کاربران", icon: "account" },
  { to: "/admin/jobs", label: "پردازش", icon: "cards" },
  { to: "/admin/payments", label: "پرداخت‌ها", icon: "doc" },
  { to: "/admin/credits", label: "اعتبارها", icon: "wallet" },
  { to: "/admin/blog", label: "مجله", icon: "text" },
  { to: "/admin/explore", label: "اکسپلور", icon: "explore" },
  { to: "/admin/reports", label: "گزارش‌ها", icon: "trend" },
  { to: "/admin/status", label: "وضعیت", icon: "info" },
  { to: "/admin/audit", label: "ممیزی", icon: "clock" },
];

export function AdminLayout() {
  const { user } = useAuth();
  const roleLabel =
    user?.role === "super_admin"
      ? "مدیر ارشد"
      : user?.role === "admin"
        ? "مدیر"
        : "کاربر";
  return (
    <div className="mx-auto w-full max-w-[1240px] space-y-4 px-4 py-6 sm:px-6">
      <header className="flex flex-wrap items-center gap-3 border-b border-line pb-3">
        <NavLink to="/app" className="text-sm font-semibold text-text hover:text-brand">
          گاماس
        </NavLink>
        <span className="text-[10px] tracking-[0.18em] text-faint" dir="ltr">
          ADMIN
        </span>
        <span className="mr-auto rounded-pill border border-brand/35 bg-brandSoft px-2.5 py-1 text-[11px] font-medium text-brand">
          {roleLabel}
        </span>
      </header>

      <nav
        aria-label="بخش‌های مدیریت"
        className="flex gap-1 overflow-x-auto pb-1"
      >
        {SECTIONS.map((section) => (
          <NavLink
            key={section.to}
            to={section.to}
            end={section.end}
            className={({ isActive }) =>
              `pressable flex shrink-0 items-center gap-1.5 rounded-field px-3 py-2 text-xs font-medium transition-colors ${
                isActive ? "bg-brandSoft text-brand" : "text-muted hover:bg-surface2"
              }`
            }
          >
            <Icon name={section.icon} size={15} />
            {section.label}
          </NavLink>
        ))}
      </nav>

      <Outlet />
    </div>
  );
}
