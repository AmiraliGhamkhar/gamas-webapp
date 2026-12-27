import { Link, NavLink, useLocation } from "react-router-dom";
import { BrandMark, Icon } from "./paper.jsx";

const sideMain = [
  { to: "/app", label: "داشبورد", icon: "home" },
  { to: "/app/library", label: "کتابخانه", icon: "book" },
  { to: "/app/review", label: "مرور", icon: "review" },
  { label: "اکسپلور", icon: "compass" },
  { label: "گفتار محلی", icon: "mic" },
];
const sideAccount = [
  { label: "کیف پول", icon: "wallet" },
  { label: "جوایز", icon: "gift" },
  { label: "دعوت دوستان", icon: "invite" },
  { label: "پروفایل", icon: "user" },
];

function SideItems({ items }) {
  return items.map((it) =>
    it.to ? (
      <NavLink key={it.label} to={it.to} end className={({ isActive }) => `side-item${isActive ? " active" : ""}`}>
        <span className="si-icon">
          <Icon name={it.icon} size={16} />
        </span>
        {it.label}
      </NavLink>
    ) : (
      <a key={it.label} href="#" onClick={(e) => e.preventDefault()} className="side-item">
        <span className="si-icon">
          <Icon name={it.icon} size={16} />
        </span>
        {it.label}
      </a>
    ),
  );
}

export default function AppShell({ children }) {
  const path = useLocation().pathname;
  const crumb = path.includes("library") ? "کتابخانه" : path.includes("review") ? "مرور" : "داشبورد";
  return (
    <div className="app-shell">
      <aside className="app-side" aria-label="ناوبری کار">
        <div className="folder">
          <div className="folder-body">
            <Link to="/" className="brand" style={{ marginBottom: 16 }} aria-label="گاماس">
              <BrandMark size={34} />
              <span>
                <span className="brand-name" style={{ fontSize: 19 }}>
                  گاماس
                </span>
                <span className="brand-sub">فضای کار مطالعه</span>
              </span>
            </Link>
            <nav>
              <SideItems items={sideMain} />
              <div className="side-label">حساب و اعتبار</div>
              <SideItems items={sideAccount} />
            </nav>
          </div>
        </div>
      </aside>
      <main>
        <div className="app-topbar">
          <div className="crumbs">
            <span>گاماس</span>
            <span aria-hidden="true">/</span>
            <span style={{ color: "var(--ink)", fontWeight: 700 }}>{crumb}</span>
          </div>
          <button className="searchbar" aria-label="جست‌وجو">
            <Icon name="search" size={15} />
            <span>جست‌وجو یا پرسش…</span>
            <span style={{ marginInlineStart: "auto", display: "flex", gap: 5 }}>
              <kbd>Ctrl</kbd>
              <kbd>K</kbd>
            </span>
          </button>
          <span className="avatar" aria-label="سارا رضایی">
            س
          </span>
        </div>
        {children}
      </main>
    </div>
  );
}
