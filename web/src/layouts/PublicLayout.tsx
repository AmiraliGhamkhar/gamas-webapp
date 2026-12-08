import { useEffect } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";

export function PublicLayout() {
  const { pathname } = useLocation();
  const english = pathname === "/en";
  useEffect(() => {
    document.documentElement.lang = english ? "en" : "fa";
    document.documentElement.dir = english ? "ltr" : "rtl";
    window.scrollTo(0, 0);
  }, [pathname, english]);

  return (
    <div className="site-shell">
      <a className="skip-link" href="#main-content">{english ? "Skip to content" : "رفتن به محتوای اصلی"}</a>
      <header className="site-header">
        <div className="site-container header-inner">
          <Link className="site-brand" to={english ? "/en" : "/"} aria-label={english ? "Gamas home" : "خانه گاماس"}>
            <span className="brand-mark" aria-hidden="true"><i /><i /><i /><b>≡</b></span>
            <span className="brand-word">{english ? "Gamas" : "گاماس"}</span><span className="brand-latin" dir="ltr">GAMAS</span>
          </Link>
          <nav className="site-nav" aria-label={english ? "Main navigation" : "ناوبری اصلی"}>
            <NavLink to="/features">{english ? "Features" : "امکانات"}</NavLink><NavLink to="/pricing">{english ? "Pricing" : "تعرفه‌ها"}</NavLink>
            <NavLink to="/blog">{english ? "Journal" : "مجله آموزشی"}</NavLink><NavLink to="/faq">{english ? "FAQ" : "پرسش‌های متداول"}</NavLink>
            <NavLink to="/transcribe">{english ? "Local transcription" : "رونوشت آفلاین"}</NavLink>
          </nav>
          <div className="header-actions">
            <Link className="language-link" to={english ? "/" : "/en"} aria-label={english ? "Switch to Persian" : "English"}>{english ? "فا" : "EN"}</Link>
            <Link className="header-login" to="/login">{english ? "Sign in" : "ورود"}</Link>
            <Link className="site-button compact" to="/register">{english ? "Get started" : "ایجاد حساب"}</Link>
          </div>
        </div>
      </header>
      <main id="main-content" className="site-main"><Outlet /></main>
      <footer className="site-footer"><div className="site-container footer-inner">
        <div><strong>{english ? "Gamas" : "گاماس"}</strong><p>{english ? "A thoughtful workspace for learning." : "فضایی برای یادگیری عمیق‌تر و مطالعه آگاهانه."}</p></div>
        <nav aria-label={english ? "Footer navigation" : "ناوبری پایین صفحه"}><Link to="/features">{english ? "Features" : "امکانات"}</Link><Link to="/blog">{english ? "Journal" : "مجله"}</Link><Link to="/faq">{english ? "FAQ" : "پرسش‌ها"}</Link></nav>
        <span className="footer-caption" dir="ltr">GAMAS · LEARNING, WITH INTENTION</span>
      </div></footer>
    </div>
  );
}
