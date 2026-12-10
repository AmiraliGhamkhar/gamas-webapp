import { useEffect, useState } from "react";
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
  { to: "/app/tinyasr", label: "گفتار محلی", icon: "audio" },
  { to: "/app/wallet", label: "کیف پول", icon: "wallet" },
  { to: "/app/rewards", label: "جوایز", icon: "gift" },
  { to: "/app/referrals", label: "دعوت دوستان", icon: "send" },
  { to: "/app/profile", label: "پروفایل", icon: "account" },
];

const STUDY_NAV = NAV.slice(0, 5);
const ACCOUNT_NAV = NAV.slice(5);
const MOBILE_NAV = NAV.slice(0, 4);
const MORE_NAV = NAV.slice(4);

function currentSection(pathname: string) {
  if (pathname === "/app/tinyasr-models") return "مدل‌های محلی";

  const match = NAV.find((item) =>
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
  const [moreOpen, setMoreOpen] = useState(false);
  const [logoutBusy, setLogoutBusy] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);

  useEffect(() => {
    setAccountOpen(false);
    setMoreOpen(false);
  }, [pathname]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setAccountOpen(false);
        setMoreOpen(false);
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
      <span>جست‌وجو یا رفتن به…</span>
      <span className="workspace-command-shortcut"><Kbd>{shortcutKey}</Kbd><Kbd>K</Kbd></span>
    </button>
  );

  return (
    <div className="workspace-shell" dir="rtl">
      <a className="workspace-skip" href="#workspace-main">رفتن به محتوای اصلی</a>

      <aside className="workspace-sidebar" aria-label="ناوبری فضای کار">
        <NavLink to="/app" className="workspace-brand" aria-label="گاماس، داشبورد">
          <img src={monogram} alt="" width={38} height={38} />
          <span className="workspace-brand-copy">
            <strong>گاماس</strong>
            <small>فضای کار مطالعه</small>
          </span>
          <span className="workspace-brand-latin" dir="ltr">GAMAS</span>
        </NavLink>

        {commandButton}

        <nav className="workspace-sidebar-nav" aria-label="بخش‌های فضای کار">
          <div className="workspace-nav-group">
            <p className="workspace-nav-label">مطالعه</p>
            {STUDY_NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) => navLinkClass(isActive)}
              >
                <Icon name={item.icon} size={18} />
                <span>{item.label}</span>
              </NavLink>
            ))}
          </div>
          <div className="workspace-nav-group">
            <p className="workspace-nav-label">حساب و اعتبار</p>
            {ACCOUNT_NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) => navLinkClass(isActive)}
              >
                <Icon name={item.icon} size={18} />
                <span>{item.label}</span>
              </NavLink>
            ))}
          </div>
          {user?.admin && (
            <NavLink to="/admin" className="workspace-admin-link">
              <Icon name="lock" size={17} />
              مدیریت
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

      <nav className="workspace-bottom-nav" aria-label="بخش‌های اصلی گاماس">
        {MOBILE_NAV.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            className={({ isActive }) => `workspace-bottom-link${isActive ? " is-active" : ""}`}
          >
            <Icon name={item.icon} size={19} />
            <span>{item.label}</span>
          </NavLink>
        ))}
        <button
          type="button"
          className={`workspace-bottom-link${moreOpen || MORE_NAV.some((item) => pathname === item.to || pathname.startsWith(`${item.to}/`)) ? " is-active" : ""}`}
          onClick={() => setMoreOpen((open) => !open)}
          aria-expanded={moreOpen}
          aria-controls="workspace-more-panel"
        >
          <Icon name={moreOpen ? "chevron-down" : "chevron-up"} size={19} />
          <span>بیشتر</span>
        </button>
      </nav>

      {moreOpen && (
        <div id="workspace-more-panel" className="workspace-more-panel glass">
          <p className="workspace-nav-label">بخش‌های دیگر</p>
          <nav aria-label="ابزارها و حساب">
            {MORE_NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) => `workspace-more-link${isActive ? " is-active" : ""}`}
                onClick={() => setMoreOpen(false)}
              >
                <Icon name={item.icon} size={17} />
                <span>{item.label}</span>
              </NavLink>
            ))}
            {user?.admin && (
              <NavLink to="/admin" className="workspace-more-link" onClick={() => setMoreOpen(false)}>
                <Icon name="lock" size={17} />
                <span>مدیریت</span>
              </NavLink>
            )}
          </nav>
        </div>
      )}
    </div>
  );
}
