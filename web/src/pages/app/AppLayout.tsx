import { useEffect, useState, type CSSProperties } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import monogram from "../../assets/brand/monogram.png";
import { useAuth } from "../../auth/AuthContext";
import { toFa } from "../../lib/format";
import { describeError } from "../../lib/useAsync";
import { useCommandPalette } from "../../ui/CommandPaletteProvider";
import { Icon, type IconName } from "../../ui/Icon";
import { Kbd } from "../../ui/Kbd";
import { Button } from "../../ui/primitives";

const NAV: { to: string; label: string; icon: IconName; end?: boolean }[] = [
  { to: "/app", label: "داشبورد", icon: "home", end: true },
  { to: "/app/library", label: "کتابخانه", icon: "library" },
  { to: "/app/review", label: "مرور", icon: "review" },
  { to: "/app/explore", label: "اکسپلور", icon: "explore" },
  { to: "/app/media", label: "صوت به جزوه", icon: "audio" },
  { to: "/app/tinyasr", label: "گفتار محلی", icon: "audio" },
  { to: "/app/wallet", label: "کیف پول", icon: "wallet" },
  { to: "/app/rewards", label: "جوایز", icon: "gift" },
  { to: "/app/referrals", label: "دعوت دوستان", icon: "send" },
  { to: "/app/profile", label: "پروفایل", icon: "account" },
];

/** Booklet creation workspace; the mobile round button and desktop study rail both point here. */
const AI_ITEM: { to: string; label: string; icon: IconName; end?: boolean } = {
  to: "/app/ai",
  label: "AI",
  icon: "spark",
};

const STUDY_NAV = [...NAV.slice(0, 6), AI_ITEM];
const ACCOUNT_NAV = NAV.slice(6);
const ALL_ITEMS = [...NAV, AI_ITEM];

/** Mobile pill, left to right: account, home, wallet, free-credit referrals. */
const MOBILE_LABELS: Record<string, string> = {
  "/app/profile": "پروفایل",
  "/app": "خانه",
  "/app/wallet": "کیف پول",
  "/app/referrals": "دعوت دوستان",
};
const MOBILE_NAV = (Object.keys(MOBILE_LABELS) as string[]).map((to) => {
  const item = NAV.find((entry) => entry.to === to);
  if (!item) throw new Error(`missing mobile nav item ${to}`);
  return { ...item, label: MOBILE_LABELS[to] };
});

const SIDEBAR_KEY = "gamas:sidebar-collapsed";
const SIDEBAR_EXPANDED_PX = 268;
const SIDEBAR_COLLAPSED_PX = 76;

/** Saved choice wins; otherwise narrow desktops start collapsed. */
function readSidebarCollapsed(): boolean {
  try {
    const stored = window.localStorage.getItem(SIDEBAR_KEY);
    if (stored === "1" || stored === "0") return stored === "1";
  } catch {
    /* storage unavailable: fall back to the width default */
  }
  return window.innerWidth < 1280;
}

function persistSidebarCollapsed(collapsed: boolean) {
  try {
    window.localStorage.setItem(SIDEBAR_KEY, collapsed ? "1" : "0");
  } catch {
    /* storage unavailable: the choice lasts for this page only */
  }
}

function currentSection(pathname: string) {
  if (pathname === "/app/tinyasr-models") return "مدل‌های محلی";

  const match = ALL_ITEMS.find((item) =>
    item.end
      ? pathname === item.to
      : pathname === item.to || pathname.startsWith(`${item.to}/`),
  );
  return match?.label ?? "فضای کار";
}

function navLinkClass(active: boolean) {
  return `workspace-nav-link${active ? " is-active" : ""}`;
}

/** The authenticated Canvas shell, with a desktop rail and mobile study tabs. */
export function AppLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const shortcutKey =
    typeof navigator !== "undefined" && /Mac|iPhone|iPad|iPod/.test(navigator.platform)
      ? "⌘"
      : "Ctrl";
  const { pathname } = useLocation();
  const { openCommandPalette } = useCommandPalette();
  const [accountOpen, setAccountOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(readSidebarCollapsed);
  const shellStyle = {
    "--sidebar-w": `${sidebarCollapsed ? SIDEBAR_COLLAPSED_PX : SIDEBAR_EXPANDED_PX}px`,
  } as CSSProperties;

  function toggleSidebar() {
    setSidebarCollapsed((collapsed) => {
      const next = !collapsed;
      persistSidebarCollapsed(next);
      return next;
    });
  }
  const [logoutBusy, setLogoutBusy] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);

  useEffect(() => {
    setAccountOpen(false);
  }, [pathname]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setAccountOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const accountButton = (
    <button
      type="button"
      onClick={() => setAccountOpen((open) => !open)}
      className="workspace-account-trigger"
      aria-expanded={accountOpen}
      aria-label="حساب کاربری"
      aria-controls="workspace-account-popover"
    >
      <span className="workspace-avatar" aria-hidden="true">
        {(user?.display_name || "گ").trim().slice(0, 1)}
      </span>
      <span className="workspace-account-copy">
        <strong>{user?.display_name || "حساب کاربری"}</strong>
        <small dir="ltr">{user?.email}</small>
      </span>
      <Icon name="chevron-down" size={15} />
    </button>
  );

  const accountMenu = accountOpen ? (
    <div
      id="workspace-account-popover"
      className="workspace-account-popover glass"
      role="region"
      aria-label="حساب کاربری"
    >
      <div className="workspace-account-details">
        <strong>{user?.display_name || "کاربر گاماس"}</strong>
        <span dir="ltr">{user?.email}</span>
        <span>
          شناسه: <bdi className="nums" dir="ltr">{toFa(user?.user_id ?? 0)}</bdi>
        </span>
      </div>
      <NavLink
        to="/app/profile"
        className="workspace-popover-link"
        onClick={() => setAccountOpen(false)}
      >
        <Icon name="account" size={16} />
        پروفایل و امنیت
      </NavLink>
      {logoutError && <p className="workspace-logout-error" role="alert">{logoutError}</p>}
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

  const commandButton = (
    <button
      type="button"
      onClick={openCommandPalette}
      className="workspace-command-button"
      aria-label="باز کردن فرمان‌ها"
      aria-haspopup="dialog"
      aria-keyshortcuts="Control+K Meta+K"
    >
      <Icon name="search" size={17} />
      <span className="workspace-command-label">جست‌وجو یا رفتن به…</span>
      <span className="workspace-command-shortcut"><Kbd>{shortcutKey}</Kbd><Kbd>K</Kbd></span>
    </button>
  );

  return (
    <div className="workspace-shell" dir="rtl" style={shellStyle}>
      <a className="workspace-skip" href="#workspace-main">رفتن به محتوای اصلی</a>

      <aside
        className={`workspace-sidebar${sidebarCollapsed ? " is-collapsed" : ""}`}
        aria-label="ناوبری فضای کار"
      >
        <div className="workspace-sidebar-head">
          <NavLink to="/app" className="workspace-brand" aria-label="گاماس، داشبورد">
            <img src={monogram} alt="" width={38} height={38} />
            <span className="workspace-brand-copy">
              <strong>گاماس</strong>
              <small>فضای کار مطالعه</small>
            </span>
            <span className="workspace-brand-latin" dir="ltr">GAMAS</span>
          </NavLink>
          <button
            type="button"
            className="workspace-sidebar-toggle"
            onClick={toggleSidebar}
            aria-expanded={!sidebarCollapsed}
            aria-label={sidebarCollapsed ? "باز کردن منو" : "جمع کردن منو"}
            title={sidebarCollapsed ? "باز کردن منو" : "جمع کردن منو"}
          >
            <Icon name={sidebarCollapsed ? "back" : "forward"} size={16} />
          </button>
        </div>

        {commandButton}

        <nav className="workspace-sidebar-nav" aria-label="بخش‌های فضای کار">
          <div className="workspace-nav-group">
            <p className="workspace-nav-label">بخش‌های اصلی</p>
            {STUDY_NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                aria-label={item.label}
                title={item.label}
                className={({ isActive }) => navLinkClass(isActive)}
              >
                <Icon name={item.icon} size={18} />
                <span className="workspace-nav-text">{item.label}</span>
              </NavLink>
            ))}
          </div>
          <div className="workspace-nav-group">
            <p className="workspace-nav-label">حساب و اعتبار</p>
            {ACCOUNT_NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                aria-label={item.label}
                title={item.label}
                className={({ isActive }) => navLinkClass(isActive)}
              >
                <Icon name={item.icon} size={18} />
                <span className="workspace-nav-text">{item.label}</span>
              </NavLink>
            ))}
          </div>
          {user?.admin && (
            <NavLink to="/admin" className="workspace-admin-link" aria-label="مدیریت" title="مدیریت">
              <Icon name="lock" size={17} />
              <span className="workspace-nav-text">مدیریت</span>
            </NavLink>
          )}
        </nav>

        <div className="workspace-sidebar-footer">{accountButton}</div>
      </aside>

      <div className="workspace-main">
        <header className="workspace-desktop-toolbar">
          <p className="workspace-breadcrumb">
            <span>گاماس</span>
            <span aria-hidden="true">/</span>
            <strong>{currentSection(pathname)}</strong>
          </p>
          {commandButton}
        </header>

        <header className="workspace-mobile-header">
          <NavLink to="/app" className="workspace-mobile-brand" aria-label="گاماس، داشبورد">
            <img src={monogram} alt="" width={34} height={34} />
            <span>گاماس</span>
          </NavLink>
          <div className="workspace-mobile-actions">
            <button
              type="button"
              onClick={openCommandPalette}
              className="workspace-icon-button"
              aria-label="باز کردن فرمان‌ها"
              aria-haspopup="dialog"
              aria-keyshortcuts="Control+K Meta+K"
            >
              <Icon name="search" size={19} />
            </button>
            {accountButton}
          </div>
        </header>

        <main id="workspace-main" className="workspace-content">
          <Outlet />
        </main>
      </div>

      {accountMenu}

      {/* LTR inside the RTL shell so the pill sits left and the AI button right, as in the reference. */}
      <nav dir="ltr" className="workspace-bottom-nav" aria-label="بخش‌های اصلی گاماس">
        <div className="workspace-bottom-pill">
          {MOBILE_NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              aria-label={item.label}
              title={item.label}
              className={({ isActive }) => `workspace-bottom-link${isActive ? " is-active" : ""}`}
            >
              <Icon name={item.icon} size={22} />
            </NavLink>
          ))}
        </div>
        <NavLink
          to={AI_ITEM.to}
          aria-label="AI"
          title="AI"
          className={({ isActive }) => `workspace-bottom-ai${isActive ? " is-active" : ""}`}
        >
          <span aria-hidden="true">AI</span>
        </NavLink>
      </nav>
    </div>
  );
}
