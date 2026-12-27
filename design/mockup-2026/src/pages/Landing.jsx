import { Link } from "react-router-dom";
import TopNav from "../components/TopNav.jsx";
import { BrandMark, CutButton, Ecg, Icon, Sheet } from "../components/paper.jsx";
import BookletCanvas from "../scene/BookletCanvas.jsx";

function Hero() {
  return (
    <section className="hero">
      <div className="site-container hero-grid">
        <div className="hero-copy">
          <span className="sticker hot">
            <Icon name="spark" size={14} />
            بدون نصب — همه‌چیز در مرورگر
          </span>
          <h1 className="display display-1">
            میانبر تو به هر <span className="marker-underline">جزوه‌ای</span>.
          </h1>
          <p className="lede">
            فایل PDF، اسلاید، متن یا صدای درس را وارد کن؛ جزوهٔ منبع‌دار و پرسش‌های مرور را در یک
            فضای کار بساز.
          </p>
          <div className="hero-actions">
            <Link to="/app">
              <CutButton hot>
                شروع رایگان
                <span className="arrow" aria-hidden="true">
                  ←
                </span>
              </CutButton>
            </Link>
            <a href="#how">
              <CutButton>دیدن امکانات</CutButton>
            </a>
          </div>
          <div className="hero-note">
            <span className="chip">
              <Icon name="pen" size={13} />
              بدون نیاز به کارت بانکی
            </span>
            <span className="chip cool">
              <Icon name="mic" size={13} />
              گفتار محلی روی همین دستگاه
            </span>
          </div>
        </div>
        <div className="hero-stage">
          <div className="stage-frame" aria-hidden="true" />
          <BookletCanvas />
          <div className="stage-hint">
            <span className="dot" aria-hidden="true" />
            صحنه را بکش تا بچرخد · روی جزوه بایست تا ورق بخورد
          </div>
        </div>
      </div>
    </section>
  );
}

function Steps() {
  const steps = [
    {
      t: "وارد کن",
      p: "PDF، اسلاید، متن یا صدای درس را رها کن؛ از آپلود تا پیست — هر ورودی مسیرش یکی است.",
      icon: "send",
    },
    {
      t: "جزوه بساز",
      p: "پیش‌نویس، ویرایش و منبع‌ها را همان‌جا ببین؛ هر جمله به صفحهٔ خودش برمی‌گردد.",
      icon: "doc",
    },
    {
      t: "مرور کن",
      p: "پرسش‌های مرور، دورهای تکرار فاصله‌دار و نمرهٔ پیشرفت — بدون برگهٔ اضافه.",
      icon: "review",
    },
  ];
  return (
    <section className="section site-container" id="how">
      <div className="section-head">
        <h2 className="display display-2">مطالعه، با جزئیات روشن‌تر.</h2>
        <p className="muted">
          سه قدم کوتاه از «فایل خام» تا «جزوهٔ قابل مرور»؛ همهٔ میان‌برها روی میز کارت چیده می‌شوند.
        </p>
      </div>
      <div className="steps">
        {steps.map((s, i) => (
          <Sheet key={s.t} className="step" hoverable fold tape={i === 0 ? "tl" : i === 1 ? "mid" : "tr"}>
            <span className="step-num num">{["۱", "۲", "۳"][i]}</span>
            <h3>{s.t}</h3>
            <p>{s.p}</p>
          </Sheet>
        ))}
      </div>
    </section>
  );
}

function Features() {
  return (
    <section className="section site-container" id="features" style={{ paddingTop: 0 }}>
      <div className="section-head">
        <h2 className="display display-2">میز کارت، مثل میز یک مشاور.</h2>
        <p className="muted">جزوه‌ها، پرسش‌ها و منبع‌ها ورق‌خورده کنار هم می‌نشینند.</p>
      </div>
      <div className="bento">
        <Sheet className="cell w4" hoverable tape="tl" style={{ transform: "rotate(-0.35deg)" }}>
          <span className="cell-icon">
            <Icon name="doc" size={20} />
          </span>
          <h3>جزوهٔ منبع‌دار</h3>
          <p>
            هر بخش با نشانگر منبع می‌آید؛ جملهٔ هایلایت‌شده همان جایی از متن اصلی است که ادعا از آن
            آمده.
          </p>
          <div className="sheet d2" style={{ padding: "14px 18px", marginTop: 8, borderRadius: 14 }}>
            <span className="chip hot">منبع: ص ۱۲</span>
            <span style={{ marginInlineStart: 10, fontSize: 13.5, color: "var(--ink-2)" }}>
              «در مدار سری، جریان در همهٔ مقاومت‌ها برابر است.»
            </span>
          </div>
        </Sheet>
        <Sheet className="cell w2" hoverable fold tape="tr" style={{ transform: "rotate(0.4deg)" }}>
          <span className="cell-icon">
            <Icon name="review" size={20} />
          </span>
          <h3>پرسش‌های مرور</h3>
          <p>از خود جزوه تولید می‌شوند؛ دورهای تکرار فاصله‌دار سرِ وقت یادآوری می‌کنند.</p>
        </Sheet>
        <Sheet className="cell w2" hoverable>
          <span className="cell-icon">
            <Icon name="compass" size={20} />
          </span>
          <h3>اکسپلور</h3>
          <p>از قله‌ها تا مرور دیگران؛ مطالعهٔ جمعی، بی‌سروصدا.</p>
        </Sheet>
        <Sheet className="cell w2 cool" hoverable fold>
          <span className="cell-icon">
            <Icon name="mic" size={20} />
          </span>
          <h3>TinyASR گفتار محلی</h3>
          <p>رونویسی صدای درس روی همین دستگاه می‌ماند؛ صدا جایی آپلود نمی‌شود.</p>
          <div className="mt-auto" style={{ display: "flex", gap: 8 }}>
            <span className="chip cool">بدون آپلود</span>
            <span className="chip">روی دستگاه</span>
          </div>
        </Sheet>
        <Sheet className="cell w2" hoverable>
          <span className="cell-icon">
            <Icon name="wallet" size={20} />
          </span>
          <h3>کیف پول و اعتبار</h3>
          <p>اعتبار ثانیه‌ای، شفاف مثل قبض؛ مصرف هر جزوه دقیق گزارش می‌شود.</p>
        </Sheet>
      </div>
    </section>
  );
}

function Cta() {
  return (
    <section className="section site-container" id="mag" style={{ paddingTop: 0 }}>
      <Sheet className="cta-banner" stack tape="mid">
        <BrandMark size={44} />
        <h2 className="display display-2">امروز اولین جزوه‌ات را ورق بزن.</h2>
        <p className="muted">اولین جزوهٔ منبع‌دار، با پرسش‌های مرورش، چند دقیقه‌ای آماده است.</p>
        <Link to="/app">
          <CutButton hot>
            رفتن به صفحهٔ ورود
            <span className="arrow" aria-hidden="true">←</span>
          </CutButton>
        </Link>
        <div style={{ width: "min(420px, 80%)" }}>
          <Ecg height={30} />
        </div>
      </Sheet>
    </section>
  );
}

export default function Landing() {
  return (
    <>
      <TopNav />
      <Hero />
      <div className="tear" aria-hidden="true" />
      <Steps />
      <Features />
      <Cta />
      <footer className="site-footer">
        <div className="site-container foot-grid">
          <div>
            <div className="brand" style={{ marginBottom: 10 }}>
              <BrandMark size={34} />
              <span className="brand-name" style={{ fontSize: 19 }}>
                گاماس
              </span>
            </div>
            <p className="small muted" style={{ maxWidth: "30ch" }}>
              فضای کاری برای تبدیل منابع درسی به جزوه و پرسش‌های مرور.
            </p>
          </div>
          <div>
            <h4>محصول</h4>
            <ul>
              <li>
                <a href="#features">امکانات</a>
              </li>
              <li>
                <a href="#how">چطور کار می‌کند</a>
              </li>
              <li>
                <a href="#mag">مجله</a>
              </li>
            </ul>
          </div>
          <div>
            <h4>پشتیبانی</h4>
            <ul>
              <li>
                <a href="#faq">پرسش‌های متداول</a>
              </li>
              <li>
                <a href="#contact">تماس با ما</a>
              </li>
            </ul>
          </div>
          <div>
            <h4>سند</h4>
            <ul>
              <li>
                <a href="#privacy">حریم خصوصی</a>
              </li>
              <li>
                <a href="#terms">شرایط استفاده</a>
              </li>
            </ul>
          </div>
        </div>
        <div className="site-container foot-base">
          <span>© ۱۴۰۵ گاماس</span>
          <span>ساخته‌شده با کاغذ، جوهر و یک خط نارنجی.</span>
        </div>
      </footer>
    </>
  );
}
