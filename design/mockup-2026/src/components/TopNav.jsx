import { Link } from "react-router-dom";
import { BrandMark, CutButton } from "./paper.jsx";

export default function TopNav() {
  return (
    <header className="topnav site-container">
      <div className="nav-bar">
        <Link to="/" className="brand" aria-label="گاماس">
          <BrandMark />
          <span>
            <span className="brand-name">گاماس</span>
            <span className="brand-sub">فضای کار مطالعه</span>
          </span>
        </Link>
        <nav className="nav-links" aria-label="اصلی">
          <a href="#features">امکانات</a>
          <a href="#how">چطور کار می‌کند</a>
          <a href="#mag">مجله</a>
        </nav>
        <div className="nav-cta">
          <span className="chip tiny">EN</span>
          <Link to="/app" className="chip tiny" style={{ color: "var(--ink)" }}>
            ورود
          </Link>
          <Link to="/app">
            <CutButton hot small>
              شروع رایگان
              <span className="arrow" aria-hidden="true">
                ←
              </span>
            </CutButton>
          </Link>
        </div>
      </div>
    </header>
  );
}
