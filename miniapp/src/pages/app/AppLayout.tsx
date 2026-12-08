import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useState } from "react";
import monogram from "../../assets/brand/monogram.png";
import { useAuth } from "../../auth/AuthContext";
import { toFa } from "../../lib/format";
import { describeError } from "../../lib/useAsync";
import { Icon, type IconName } from "../../ui/Icon";
import { Button } from "../../ui/primitives";

const NAV: { to: string; label: string; icon: IconName; end?: boolean }[] = [
  { to: "/app", label: "داشبورد", icon: "home", end: true },
  { to: "/app/library", label: "کتابخانه", icon: "library" },
  { to: "/app/review", label: "مرور", icon: "review" },
  { to: "/app/explore", label: "اکسپلور", icon: "explore" },
  { to: "/app/tinyasr", label: "گفتار محلی", icon: "audio" },
  { to: "/app/wallet", label: "کیف پول", icon: "wallet" },
  { to: "/app/rewards", label: "جوایز", icon: "gift" },
  { to: "/app/referrals", label: "دعوت دوستان", icon: "send" },
  { to: "/app/profile", label: "پروفایل", icon: "account" },
];

/**
 * The authenticated workspace shell (Stitch application register): quiet navy
 * chrome, study-first navigation, and admin tools only for admin accounts —
 * the server is the authority on permissions; this only hides what it must.
 */
export function AppLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [menuOpen, setMenuOpen] = useState(false);
  const [logoutBusy, setLogoutBusy] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);

  return (
    <div className="relative min-h-[100dvh] bg-bg text-text">
      <div
        aria-hidden
        className="pointer-events-none fixed inset-0 z-0 hidden items-center justify-center sm:flex"
      >
        <img src={monogram} alt="" className="h-[min(72vw,520px)] w-auto opacity-[0.035]" />
      </div>

      <header className="sticky top-0 z-20 border-b border-line bg-bg/95">
        <div className="mx-auto flex w-full max-w-5xl items-center gap-3 px-4 py-3">
          <NavLink to="/app" className="flex items-center gap-2.5" aria-label="گاماس">
            <img src={monogram} alt="" width={34} height={34} className="rounded-[10px]" />
            <span className="text-sm font-semibold">گاماس</span>
            <span className="text-[10px] tracking-[0.18em] text-faint" dir="ltr">
              GAMAS
            </span>
          </NavLink>
          <nav className="mr-auto hidden items-center gap-1 md:flex" aria-label="بخش‌های فضای کار">
            {NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `pressable flex items-center gap-1.5 rounded-field px-3 py-2 text-xs font-medium transition-colors ${
                    isActive ? "bg-brandSoft text-brand" : "text-muted hover:bg-surface2"
                  }`
                }
              >
                <Icon name={item.icon} size={16} />
                {item.label}
              </NavLink>
            ))}
          </nav>
          <div className="mr-auto flex items-center gap-2 md:mr-0">
            {user?.admin && (
              <NavLink
                to="/admin"
                className="pressable rounded-field border border-brand/40 px-3 py-2 text-xs font-medium text-brand hover:bg-brandSoft"
              >
                مدیریت
              </NavLink>
            )}
            <button
              type="button"
              onClick={() => setMenuOpen((open) => !open)}
              className="pressable flex items-center gap-2 rounded-field border border-line px-2.5 py-1.5 text-xs"
              aria-expanded={menuOpen}
              aria-label="حساب کاربری"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-full bg-brandSoft text-sm font-semibold text-brand">
                {(user?.display_name || "گ").trim().slice(0, 1)}
              </span>
              <span className="hidden max-w-[12ch] truncate sm:inline">
                {user?.display_name || user?.email}
              </span>
            </button>
          </div>
        </div>
        {menuOpen && (
          <div className="border-t border-line bg-surface px-4 py-3">
            <div className="mx-auto flex w-full max-w-5xl flex-wrap items-center gap-2">
              <span className="text-[11px] text-faint" dir="ltr">
                {user?.email}
              </span>
              <span className="text-[11px] text-faint">
                شناسه: <span className="nums">{toFa(user?.user_id ?? 0)}</span>
              </span>
              <Button
                variant="ghost"
                icon="account"
                className="mr-auto"
                onClick={() => {
                  setMenuOpen(false);
                  navigate("/app/profile");
                }}
              >
                پروفایل
              </Button>
              {logoutError && (
                <p className="w-full text-xs text-bad" role="alert">{logoutError}</p>
              )}
              <Button
                variant="secondary"
                icon="lock"
                disabled={logoutBusy}
                onClick={async () => {
                  setLogoutError(null);
                  setLogoutBusy(true);
                  try {
                    await logout();
                    setMenuOpen(false);
                    navigate("/", { replace: true });
                  } catch (error) {
                    setLogoutError(describeError(error));
                  } finally {
                    setLogoutBusy(false);
                  }
                }}
              >
                {logoutBusy ? "در حال خروج…" : "خروج از حساب"}
              </Button>
            </div>
          </div>
        )}
      </header>

      {/* Mobile bottom navigation mirrors the study-first tab bar. */}
      <nav
        className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-bg md:hidden"
        style={{ paddingBottom: "calc(env(safe-area-inset-bottom, 0px) + 6px)" }}
        aria-label="بخش‌های گاماس"
      >
        <div className="mx-auto flex w-full items-stretch justify-between gap-0.5 px-2 pt-2">
          {NAV.slice(0, 5).map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `pressable flex min-h-[48px] flex-1 flex-col items-center justify-center gap-1 rounded-field px-1 py-1.5 ${
                  isActive ? "text-brand" : "text-faint"
                }`
              }
            >
              <Icon name={item.icon} size={20} />
              <span className="text-[10px] font-medium leading-none">{item.label}</span>
            </NavLink>
          ))}
        </div>
      </nav>

      <main className="relative z-10 mx-auto w-full max-w-5xl px-4 pb-28 pt-5 md:pb-12">
        <Outlet />
      </main>
    </div>
  );
}
