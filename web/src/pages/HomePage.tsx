import { Link, NavLink, useLocation } from "react-router-dom";
import { useState, type CSSProperties, type PointerEvent } from "react";
import monogram from "../assets/brand/monogram.svg";
import heroCubeCutoutWebp from "../assets/marketing/hero-cube-cutout.webp";
import { GamasFeatureCarousel } from "../components/GamasFeatureCarousel";
import FeaturesSectionDemo from "../components/features-section-demo-3";
import { AsciiArtBlocksDemo } from "../components/ascii-art-demo-blocks";
import { MaskedReveal } from "../components/ui/masked-reveal";
import { AnimatedThemeToggler } from "../components/ui/animated-theme-toggler";
import { Magnetic } from "../components/ui/magnetic-button";
import FadeContent from "../components/ui/FadeContent";
import { useCommandPalette } from "../ui/CommandPaletteProvider";
import { Icon } from "../ui/Icon";

export function HomePage() {
  const english = useLocation().pathname === "/en";
  const { openCommandPalette } = useCommandPalette();
  const [parallax, setParallax] = useState({ x: 0, y: 0 });

  const handleVisualMove = (e: PointerEvent<HTMLDivElement>) => {
    if (
      typeof window === "undefined" ||
      typeof window.matchMedia !== "function" ||
      !window.matchMedia("(hover: hover) and (pointer: fine)").matches ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    ) {
      return;
    }
    const rect = e.currentTarget.getBoundingClientRect();
    const nx = (e.clientX - rect.left) / rect.width - 0.5;
    const ny = (e.clientY - rect.top) / rect.height - 0.5;
    setParallax({ x: Number(nx.toFixed(3)), y: Number(ny.toFixed(3)) });
  };

  const handleVisualLeave = () => {
    setParallax({ x: 0, y: 0 });
  };

  const stats = english
    ? [
        { value: "0 Bytes", label: "Audio uploaded" },
        { value: "5 Tools", label: "Booklet, Quiz & Ask" },
        { value: "100%", label: "Page-cited notes" },
      ]
    : [
        { value: "۰ بایت", label: "ارسال صوت به سرور" },
        { value: "۵ ابزار", label: "جزوه، مرور و بپرس" },
        { value: "۱۰۰٪", label: "ارجاع به صفحهٔ منبع" },
      ];

  const heroTitleLines = english
    ? [
        <>
          Turn any <span className="gamas-hero-peach">lecture</span>
        </>,
        "into a cited",
        "study booklet.",
      ]
    : [
        <>
          هر فایلِ <span className="gamas-hero-peach">درسی</span> را
        </>,
        "یک‌راست تبدیل کن",
        "به جزوه‌ای دقیق.",
      ];

  const heroTitleSrText = english
    ? "Turn any lecture into a cited study booklet."
    : "هر فایل درسی را یک‌راست تبدیل کن به جزوه‌ای دقیق.";

  const heroLeadLines = english
    ? [
        "Drop in a PDF, slide deck, or class recording. Get a clean booklet with page citations and practice questions built from your own material.",
      ]
    : [
        <>
          فایل <bdi dir="ltr">PDF</bdi>، اسلاید، یادداشت یا صدای کلاس را اینجا بگذار. گاماس از روی همان فایل‌ها جزوهٔ مرتب با شماره صفحه و سؤال تمرینی می‌سازد.
        </>,
      ];

  const heroLeadSrText = english
    ? "Drop in a PDF, slide deck, or class recording. Get a clean booklet with page citations and practice questions built from your own material."
    : "فایل PDF، اسلاید، یادداشت یا صدای کلاس را اینجا بگذار. گاماس از روی همان فایل‌ها جزوهٔ مرتب با شماره صفحه و سؤال تمرینی می‌سازد.";

  return (
    <>
      <link rel="preload" as="image" href={heroCubeCutoutWebp} type="image/webp" />

      <section
        className="gamas-hero-shell"
        data-scroll-section="hero"
        aria-labelledby="home-title"
        onPointerMove={handleVisualMove}
        onPointerLeave={handleVisualLeave}
      >
        <div className="gamas-hero-bezel">
          {/* Sculpted Top-End Notch Dock (3 utility circles + launch pill) */}
          <div className="gamas-hero-top-notch" role="group" aria-label={english ? "Quick actions" : "ابزارهای سریع"}>
            <button
              type="button"
              className="gamas-notch-circle"
              onClick={openCommandPalette}
              aria-label={english ? "Open command search" : "جست‌وجوی سریع"}
              title={english ? "Search (Ctrl+K)" : "جست‌وجو"}
            >
              <Icon name="search" size={16} />
            </button>
            <Link
              className="gamas-notch-circle"
              to={english ? "/" : "/en"}
              aria-label={english ? "Switch to Persian" : "نسخه انگلیسی"}
              title={english ? "فارسی" : "English"}
            >
              <span className="gamas-notch-lang">{english ? "فا" : "EN"}</span>
            </Link>
            <AnimatedThemeToggler className="gamas-notch-circle h-auto w-auto border-0 bg-transparent" />
            <Link
              className="gamas-notch-circle"
              to="/login"
              aria-label={english ? "Sign in" : "ورود به حساب"}
              title={english ? "Sign in" : "ورود"}
            >
              <Icon name="account" size={16} />
            </Link>
            <Magnetic strength={0.3}>
              <Link className="gamas-notch-launch" to="/register">
                <span className="gamas-notch-dot" aria-hidden="true" />
                <span>{english ? "Launch App" : "ورود به گاماس"}</span>
              </Link>
            </Magnetic>
          </div>

          <div className="gamas-hero-stage">
            {/* Integrated Top Bar (Brand + 4 Navigation Links) */}
            <header className="gamas-hero-header">
              <Link
                className="gamas-hero-brand"
                to={english ? "/en" : "/"}
                aria-label={english ? "Gamas home" : "خانه گاماس"}
              >
                <span className="gamas-hero-mark" aria-hidden="true">
                  <img src={monogram} alt="" width={22} height={22} />
                </span>
                <span className="gamas-hero-brand-name">{english ? "GAMAS" : "گاماس"}</span>
              </Link>

              <nav className="gamas-hero-nav" aria-label={english ? "Main navigation" : "ناوبری اصلی"}>
                <NavLink to="/features">{english ? "Features" : "امکانات"}</NavLink>
                <NavLink to="/app/explore">{english ? "Explore" : "کاوش"}</NavLink>
                <NavLink to="/pricing">{english ? "Pricing" : "قیمت‌ها"}</NavLink>
                <NavLink to="/blog">{english ? "Journal" : "مجله"}</NavLink>
              </nav>
            </header>

            {/* Asymmetric Main Hero Canvas */}
            <div className="gamas-hero-grid">
              <div className="gamas-hero-copy">
                <MaskedReveal
                  id="home-title"
                  as="h1"
                  className="gamas-hero-title"
                  lines={heroTitleLines}
                  srText={heroTitleSrText}
                  delay={0.05}
                  stagger={0.12}
                  duration={0.9}
                  once
                  underline
                  underlineColor="rgb(var(--accent))"
                />

                <MaskedReveal
                  as="p"
                  className="gamas-hero-lead"
                  lines={heroLeadLines}
                  srText={heroLeadSrText}
                  delay={0.42}
                  stagger={0.1}
                  duration={0.75}
                  once
                  underline={false}
                />

                <div className="gamas-hero-cta-row">
                  <Magnetic strength={0.35}>
                    <Link
                      className="gamas-hero-cta-circle"
                      to="/register"
                      aria-hidden="true"
                      tabIndex={-1}
                    >
                      <span>{english ? "→" : "←"}</span>
                    </Link>
                  </Magnetic>
                  <Magnetic strength={0.35}>
                    <Link className="gamas-hero-cta-pill" to="/register">
                      {english ? "Start Studying Free" : "شروع رایگان"}
                    </Link>
                  </Magnetic>
                  <Magnetic strength={0.35}>
                    <Link className="gamas-hero-cta-ghost" to="/features">
                      {english ? "See how it works" : "دیدن امکانات"}
                    </Link>
                  </Magnetic>
                </div>
              </div>

              <div className="gamas-hero-visual">
                <div
                  className="gamas-hero-sculpture-wrap"
                  style={
                    {
                      "--px": `${(parallax.x * 16).toFixed(1)}px`,
                      "--py": `${(parallax.y * 14).toFixed(1)}px`,
                      "--rx": `${(-parallax.y * 6).toFixed(2)}deg`,
                      "--ry": `${(parallax.x * 7).toFixed(2)}deg`,
                    } as CSSProperties
                  }
                >
                  <img
                    className="gamas-hero-sculpture"
                    src={heroCubeCutoutWebp}
                    alt={
                      english
                        ? "Modular 3D geometric knowledge cube cutout"
                        : "مکعب سه‌بعدی ساختاریافتهٔ دانش گاماس"
                    }
                    width={960}
                    height={960}
                    loading="eager"
                    decoding="async"
                  />
                </div>

                {/* Floating Detail Card (Bottom-End) */}
                <aside
                  className="gamas-hero-float-card"
                  aria-label={english ? "Workspace highlights" : "امکانات فضای کار"}
                >
                  <h2 className="gamas-float-title">
                    {english ? "Gamas study desk" : "میز کار مطالعهٔ گاماس"}
                  </h2>
                  <ul className="gamas-float-list">
                    <li>
                      {english
                        ? "Booklets from PDFs, slides, and class audio"
                        : "ساخت جزوه از PDF، اسلاید و صدای کلاس"}
                    </li>
                    <li>
                      {english
                        ? "Practice questions tied to the exact page"
                        : "سؤال‌های تمرینی با لینک به صفحهٔ منبع"}
                    </li>
                    <li>
                      {english
                        ? "Local TinyASR transcription that stays on your device"
                        : "تبدیل صدا به متن روی دستگاه خودت، بدون آپلود"}
                    </li>
                  </ul>
                  <Magnetic strength={0.28} className="w-full">
                    <Link className="gamas-float-action w-full" to="/transcribe">
                      <span>{english ? "Explore Workspace" : "آزمایش رونویسی محلی"}</span>
                      <span aria-hidden="true">{english ? "→" : "←"}</span>
                    </Link>
                  </Magnetic>
                </aside>
              </div>
            </div>

            {/* Subtle Outer Edge Scroll Rail */}
            <div className="gamas-hero-scroll-rail" aria-hidden="true">
              <span className="gamas-hero-scroll-thumb" />
            </div>
          </div>

          {/* Sculpted Bottom-Start Notch Metrics Dock */}
          <div className="gamas-hero-bottom-notch" aria-label={english ? "Platform highlights" : "شاخص‌های فضای کار"}>
            {stats.map((stat) => (
              <div className="gamas-notch-stat" key={stat.label}>
                <strong className="nums">{stat.value}</strong>
                <span>{stat.label}</span>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Below-Hero Section: Apple Cards Carousel showcasing Gamas features */}
      <FadeContent effect="focus" duration={1.1} ease="power2.out" threshold={0.1}>
        <GamasFeatureCarousel english={english} />
      </FadeContent>

      {/* Below-Carousel Section: Bento Features Showcase with Collages & Three.js 3D Core */}
      <FadeContent effect="fade" blur={8} duration={1.1} ease="power2.out" threshold={0.1}>
        <FeaturesSectionDemo english={english} />
      </FadeContent>

      {/* Above-Footer Section: Interactive GradientASCII with Persian Knowledge Quote */}
      <FadeContent effect="mist" duration={1.5} ease="power2.out" threshold={0.1}>
        <AsciiArtBlocksDemo english={english} />
      </FadeContent>
    </>
  );
}
