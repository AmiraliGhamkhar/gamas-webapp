import { useEffect, useState, type CSSProperties } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import monogram from "../assets/brand/monogram.svg";
import { useRevealObserver } from "../ui/motion/useRevealObserver";
import { useScrollProgress } from "../ui/motion/useScrollProgress";

export function PublicLayout() {
  const { pathname } = useLocation();
  const english = pathname === "/en" || pathname.startsWith("/en/");
  const [scrolled, setScrolled] = useState(false);
  useRevealObserver(pathname);
  useScrollProgress(pathname);

  useEffect(() => {
    document.documentElement.lang = english ? "en" : "fa";
    document.documentElement.dir = english ? "ltr" : "rtl";
    window.scrollTo(0, 0);
    return () => {
      document.documentElement.lang = "fa";
      document.documentElement.dir = "rtl";
    };
  }, [pathname, english]);

  useEffect(() => {
    const update = () => setScrolled(window.scrollY > 8);
    update();
    window.addEventListener("scroll", update, { passive: true });
    return () => window.removeEventListener("scroll", update);
  }, []);

  return (
    <div className="site-shell">
      <a className="skip-link" href="#main-content">
        {english ? "Skip to content" : "رفتن به محتوای اصلی"}
      </a>
      <header className={`site-header ${scrolled ? "is-scrolled glass" : ""}`}>
        <div className="site-container header-inner">
          <Link
            className="site-brand"
            to={english ? "/en" : "/"}
            aria-label={english ? "Gamas home" : "خانه گاماس"}
          >
            <img src={monogram} alt="" width={38} height={38} />
            <span className="brand-word">{english ? "Gamas" : "گاماس"}</span>
            <span className="brand-latin" dir="ltr">GAMAS</span>
          </Link>

          <nav className="site-nav" data-nav-stagger aria-label={english ? "Main navigation" : "ناوبری اصلی"}>
            <NavLink to="/features" style={{ "--nav-i": 0 } as CSSProperties}>{english ? "Features" : "امکانات"}</NavLink>
            <NavLink to="/app/explore" style={{ "--nav-i": 1 } as CSSProperties}>{english ? "Explore" : "کاوش"}</NavLink>
            <NavLink to="/pricing" style={{ "--nav-i": 2 } as CSSProperties}>{english ? "Pricing" : "قیمت‌ها"}</NavLink>
            <NavLink to="/blog" style={{ "--nav-i": 3 } as CSSProperties}>{english ? "Journal" : "مجله"}</NavLink>
          </nav>

          <div className="header-actions">
            <Link
              className="language-link"
              to={english ? "/" : "/en"}
              aria-label={english ? "فا، نسخهٔ فارسی" : "EN, English version"}
            >
              {english ? "فا" : "EN"}
            </Link>
            <Link className="header-login" to="/login">
              {english ? "Sign in" : "ورود"}
            </Link>
            <Link className="site-button compact" to="/register">
              {english ? "Start free" : "شروع رایگان"}
            </Link>
          </div>
        </div>
        <span className="header-scroll-progress" aria-hidden="true" />
      </header>

      <main id="main-content" className="site-main">
        <Outlet />
      </main>

      <footer className="site-footer">
        <div className="site-container footer-inner">
          <div className="footer-brand">
            <strong>{english ? "Gamas" : "گاماس"}</strong>
            <p>
              {english
                ? "A study workspace for turning course material into references you can review."
                : "فضای کار مطالعه برای تبدیل محتوای درس به جزوه و پرسش‌های منبع‌دار."}
            </p>
          </div>
          <nav aria-label={english ? "Footer navigation" : "ناوبری پایین صفحه"}>
            <Link to="/features">{english ? "Features" : "امکانات"}</Link>
            <Link to="/pricing">{english ? "Pricing" : "قیمت‌ها"}</Link>
            <Link to="/blog">{english ? "Journal" : "مجله"}</Link>
            <Link to="/faq">{english ? "Questions" : "پرسش‌ها"}</Link>
          </nav>
          <span className="footer-caption" dir={english ? "ltr" : "rtl"}>
            {english ? "GAMAS · STUDY WORKSPACE" : "گاماس · فضای کار مطالعه"}
          </span>
        </div>
      </footer>
    </div>
  );
}
