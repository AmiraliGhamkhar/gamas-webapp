import { useEffect, useState, type CSSProperties } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import monogram from "../assets/brand/monogram.svg";
import { SiteFooter } from "../components/SiteFooter";
import { AnimatedThemeToggler } from "../components/ui/animated-theme-toggler";
import { useRevealObserver } from "../ui/motion/useRevealObserver";
import { useScrollProgress } from "../ui/motion/useScrollProgress";

export function PublicLayout() {
  const { pathname } = useLocation();
  const english = pathname === "/en" || pathname.startsWith("/en/");
  const isHome = pathname === "/" || pathname === "/en";
  const isAuthRoute =
    pathname === "/login" || pathname === "/register" || pathname === "/recovery";
  const [scrolled, setScrolled] = useState(false);
  const [pastHero, setPastHero] = useState(false);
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
    const update = () => {
      setScrolled(window.scrollY > 8);
      setPastHero(window.scrollY > 560);
    };
    update();
    window.addEventListener("scroll", update, { passive: true });
    return () => window.removeEventListener("scroll", update);
  }, []);

  const showFloatingHeader = !isAuthRoute && (!isHome || pastHero);

  return (
    <div className="site-shell">
      <a className="skip-link" href="#main-content">
        {english ? "Skip to content" : "رفتن به محتوای اصلی"}
      </a>
      {showFloatingHeader && (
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
              <AnimatedThemeToggler className="h-9 w-9" />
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
      )}

      <main id="main-content" className="site-main">
        <Outlet />
      </main>

      {!isAuthRoute && <SiteFooter english={english} />}
    </div>
  );
}
