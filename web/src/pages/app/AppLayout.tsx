import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import monogramSvg from "../../assets/brand/monogram.svg";
import { useAuth } from "../../auth/AuthContext";
import { toFa } from "../../lib/format";
import { describeError } from "../../lib/useAsync";
import { useCommandPalette } from "../../ui/CommandPaletteProvider";
import { AnimatedThemeToggler } from "../../components/ui/animated-theme-toggler";
import { Icon, type IconName } from "../../ui/Icon";
import { Kbd } from "../../ui/Kbd";
import { Button } from "../../ui/primitives";

const STUDIO_PATHS = ["/app/ai", "/app/media", "/app/review", "/app/tinyasr"];

const PRIMARY_NAV: { to: string; label: string; icon: IconName; end?: boolean; matchPaths?: string[] }[] = [
  { to: "/app", label: "داشبورد", icon: "home", end: true },
  { to: "/app/ai", label: "استودیو AI", icon: "spark", matchPaths: STUDIO_PATHS },
  { to: "/app/library", label: "کتابخانه", icon: "library" },
  { to: "/app/explore", label: "اکسپلور", icon: "explore" },
];

const ACCOUNT_LINKS: { to: string; label: string; icon: IconName }[] = [
  { to: "/app/wallet", label: "کیف پول و اعتبار", icon: "wallet" },
  { to: "/app/rewards", label: "جوایز و امتیازها", icon: "gift" },
  { to: "/app/referrals", label: "دعوت دوستان", icon: "send" },
  { to: "/app/profile", label: "پروفایل و امنیت", icon: "account" },
];

const SECTION_LABELS: { prefix: string; label: string; exact?: boolean }[] = [
  { prefix: "/app", label: "داشبورد", exact: true },
  { prefix: "/app/ai", label: "استودیو AI" },
  { prefix: "/app/media", label: "استودیو AI" },
  { prefix: "/app/review", label: "استودیو AI" },
  { prefix: "/app/tinyasr-models", label: "مدل‌های محلی", exact: true },
  { prefix: "/app/tinyasr", label: "استودیو AI" },
  { prefix: "/app/library", label: "کتابخانه" },
  { prefix: "/app/booklets", label: "جزوه" },
  { prefix: "/app/explore", label: "اکسپلور" },
  { prefix: "/app/wallet", label: "کیف پول" },
  { prefix: "/app/rewards", label: "جوایز" },
  { prefix: "/app/referrals", label: "دعوت دوستان" },
  { prefix: "/app/profile", label: "پروفایل" },
];

const MOBILE_NAV: { to: string; label: string; icon: IconName; end?: boolean }[] = [
  { to: "/app/profile", label: "پروفایل", icon: "account" },
  { to: "/app", label: "خانه", icon: "home", end: true },
  { to: "/app/wallet", label: "کیف پول", icon: "wallet" },
  { to: "/app/referrals", label: "دعوت دوستان", icon: "send" },
];

function currentSection(pathname: string): string {
  for (const entry of SECTION_LABELS) {
    if (entry.exact ? pathname === entry.prefix : pathname === entry.prefix || pathname.startsWith(`${entry.prefix}/`)) {
      return entry.label;
    }
  }
  return "فضای کار";
}

function isPrimaryActive(pathname: string, item: (typeof PRIMARY_NAV)[number]): boolean {
  if (item.matchPaths) {
    return item.matchPaths.some((p) => pathname === p || pathname.startsWith(`${p}/`));
  }
  if (item.end) return pathname === item.to;
  return pathname === item.to || pathname.startsWith(`${item.to}/`);
}

/**
 * Obsidian Sculpted Workspace Shell:
 * - Zero desktop sidebar; top pill navigation dock (4 core pills + command search + account/wallet trigger).
 * - Preserves compact mobile bottom dock with centered tangerine AI button.
 */
export function AppLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { openCommandPalette } = useCommandPalette();
  const [accountOpen, setAccountOpen] = useState(false);
  const [logoutBusy, setLogoutBusy] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);

  const shortcutKey =
    typeof navigator !== "undefined" && /Mac|iPhone|iPad|iPod/.test(navigator.platform)
      ? "⌘"
      : "Ctrl";

  useEffect(() => {
    setAccountOpen(false);
  }, [pathname]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setAccountOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const sectionTitle = currentSection(pathname);

  const accountPopover = accountOpen ? (
    <div
      id="workspace-account-popover"
      className="gamas-dash-account-popover"
      role="region"
      aria-label="حساب کاربری"
    >
      <div className="gamas-dash-account-head">
        <strong>{user?.display_name || "کاربر گاماس"}</strong>
        <span dir="ltr">{user?.email}</span>
        <small>
          شناسه: <bdi className="nums" dir="ltr">{toFa(user?.user_id ?? 0)}</bdi>
        </small>
      </div>

      <div className="gamas-dash-account-links">
        {ACCOUNT_LINKS.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            className={({ isActive }) => `gamas-dash-popover-link${isActive ? " is-active" : ""}`}
            onClick={() => setAccountOpen(false)}
          >
            <Icon name={item.icon} size={16} />
            <span>{item.label}</span>
          </NavLink>
        ))}
        {user?.admin && (
          <NavLink
            to="/admin"
            className="gamas-dash-popover-link"
            onClick={() => setAccountOpen(false)}
          >
            <Icon name="lock" size={16} />
            <span>مدیریت</span>
          </NavLink>
        )}
      </div>

      {logoutError && (
        <p className="workspace-logout-error" role="alert">
          {logoutError}
        </p>
      )}

      <Button
        variant="secondary"
        icon="lock"
        disabled={logoutBusy}
        className="workspace-logout-button"
        onClick={async () => {
          setLogoutError(null);
          setLogoutBusy(true);
          try {
            await logout();
            setAccountOpen(false);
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
  ) : null;

  return (
    <div className="workspace-shell gamas-dash-shell" dir="rtl">
      <a className="workspace-skip" href="#workspace-main">
        رفتن به محتوای اصلی
      </a>

      <div className="gamas-dash-frame">
        <header className="gamas-dash-topbar">
          {/* Right side (RTL start): Brand + 4-pill primary dock */}
          <div className="gamas-dash-topbar-start">
            <NavLink to="/app" className="gamas-dash-brand" aria-label="گاماس، داشبورد">
              <span className="gamas-dash-brand-badge">
                <img src={monogramSvg} alt="" width={26} height={26} />
              </span>
              <span className="gamas-dash-brand-name">گاماس</span>
            </NavLink>

            <nav className="gamas-dash-pill-dock" aria-label="ناوبری فضای کار">
              {PRIMARY_NAV.map((item) => {
                const active = isPrimaryActive(pathname, item);
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    className={`gamas-dash-nav-pill${active ? " is-active" : ""}`}
                    aria-current={active ? "page" : undefined}
                  >
                    <Icon name={item.icon} size={15} />
                    <span>{item.label}</span>
                  </NavLink>
                );
              })}
            </nav>
          </div>

          {/* Center: Command search pill + subtle section breadcrumb */}
          <div className="gamas-dash-topbar-center">
            <button
              type="button"
              onClick={openCommandPalette}
              className="gamas-dash-search-pill"
              aria-label="باز کردن فرمان‌ها"
              aria-haspopup="dialog"
              aria-keyshortcuts="Control+K Meta+K"
            >
              <Icon name="search" size={16} />
              <span className="gamas-dash-search-label">جست‌وجوی سریع در گاماس…</span>
              <span className="workspace-command-shortcut">
                <Kbd>{shortcutKey}</Kbd>
                <Kbd>K</Kbd>
              </span>
            </button>

            <span className="workspace-breadcrumb gamas-dash-crumb" aria-label="بخش فعلی">
              <strong>{sectionTitle}</strong>
            </span>
          </div>

          {/* Left side (RTL end): Wallet quick pill + Account menu trigger */}
          <div className="gamas-dash-topbar-end">
            <AnimatedThemeToggler className="h-9 w-9" />
            <NavLink
              to="/app/wallet"
              className={({ isActive }) => `gamas-dash-wallet-pill${isActive ? " is-active" : ""}`}
              aria-label="کیف پول"
              title="کیف پول"
            >
              <Icon name="wallet" size={16} />
              <span className="gamas-dash-wallet-text">کیف پول</span>
            </NavLink>

            <div className="gamas-dash-account-wrap">
              <button
                type="button"
                onClick={() => setAccountOpen((open) => !open)}
                className="gamas-dash-account-pill"
                aria-expanded={accountOpen}
                aria-label="حساب کاربری"
                aria-controls="workspace-account-popover"
              >
                <span className="gamas-dash-avatar" aria-hidden="true">
                  {(user?.display_name || "گ").trim().slice(0, 1)}
                </span>
                <span className="gamas-dash-account-name">
                  {user?.display_name || "حساب کاربری"}
                </span>
                <Icon name="chevron-down" size={14} />
              </button>
              {accountPopover}
            </div>
          </div>
        </header>

        <main id="workspace-main" className="gamas-dash-main">
          <Outlet />
        </main>
      </div>

      {/* Mobile bottom dock */}
      <nav className="workspace-mobile-nav" aria-label="بخش‌های اصلی گاماس">
        <div className="workspace-mobile-pill">
          {MOBILE_NAV.slice(0, 2).map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => `workspace-mobile-tab${isActive ? " is-active" : ""}`}
            >
              <Icon name={item.icon} size={18} />
              <span>{item.label}</span>
            </NavLink>
          ))}
          <NavLink
            to="/app/ai"
            className={({ isActive }) =>
              `workspace-mobile-ai${isActive || STUDIO_PATHS.some((p) => pathname.startsWith(p)) ? " is-active" : ""}`
            }
            aria-label="AI"
          >
            <Icon name="spark" size={20} />
            <span>AI</span>
          </NavLink>
          {MOBILE_NAV.slice(2).map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => `workspace-mobile-tab${isActive ? " is-active" : ""}`}
            >
              <Icon name={item.icon} size={18} />
              <span>{item.label}</span>
            </NavLink>
          ))}
        </div>
      </nav>
    </div>
  );
}
