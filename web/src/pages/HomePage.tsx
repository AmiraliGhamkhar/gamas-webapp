import { Link, useLocation } from "react-router-dom";
import type { ReactNode } from "react";
import bookletWebp from "../assets/marketing/booklet-photo.webp";
import micWebp from "../assets/marketing/mic-3d.webp";
import gamasIconCutoutWebp from "../assets/brand/gamas-icon-cutout.webp";
import { BentoCard, BentoGrid } from "../ui/BentoGrid";
import { Icon } from "../ui/Icon";
import { HeroField } from "../ui/HeroField";
import { Kbd } from "../ui/Kbd";
import { KeyTile } from "../ui/KeyTile";
import FadeContent from "../ui/reactbits/FadeContent";
import { toFa } from "../lib/format";

const STEPS = [
  {
    fa: "ورود منبع",
    en: "Bring the source",
    faBody: "PDF، اسلاید، متن یا صدای درس را بفرست. صدا در همین مرورگر به متن تبدیل می‌شود.",
    enBody: "Send a PDF, slides, text or a lecture recording. Audio turns into text in this browser.",
  },
  {
    fa: "ساخت جزوه",
    en: "Build the booklet",
    faBody: "جزوه‌ای مرتب با ساختار روشن می‌گیری که هر بخش به صفحهٔ منبعش ارجاع دارد.",
    enBody: "You get a structured booklet where every section points back to its source page.",
  },
  {
    fa: "مرور",
    en: "Review",
    faBody: "پرسش‌های مرور را حل کن و برای هر پاسخ، همان جملهٔ منبع را دوباره ببین.",
    enBody: "Answer the review questions, then open the exact source line behind each answer.",
  },
];

const waveHeights = [22, 34, 48, 32, 68, 44, 84, 52, 31, 62, 40, 73, 51, 27, 55, 36, 44, 23];

function MarkedWord({ children }: { children: ReactNode }) {
  return <span className="marker-underline">{children}</span>;
}

export function HomePage() {
  const english = useLocation().pathname === "/en";
  const shortcutKey =
    typeof navigator !== "undefined" && /Mac|iPhone|iPad|iPod/.test(navigator.platform)
      ? "⌘"
      : "Ctrl";
  return (
    <>
      <link rel="preload" as="image" href={gamasIconCutoutWebp} type="image/webp" />
      <section className="site-container hero-grid" aria-labelledby="home-title">
        <HeroField />
        <div className="hero-copy">
          <h1 id="home-title">
            {english ? (
              <>Your shortcut to any <MarkedWord>booklet</MarkedWord></>
            ) : (
              <>میانبر تو به هر <MarkedWord>جزوه‌ای</MarkedWord></>
            )}
          </h1>
          <p>
            {english
              ? "Bring in a PDF, slides, notes or a lecture recording. Get a sourced study booklet and review questions, all in one workspace."
              : "فایل PDF، اسلاید، متن یا صدای درس را وارد کن؛ جزوهٔ منبع‌دار و پرسش‌های مرور را در یک فضای کار بساز."}
          </p>
          <div className="hero-actions">
            <Link className="site-button" to="/register">
              {english ? "Start studying" : "شروع رایگان"}
              <span aria-hidden="true">{english ? "→" : "←"}</span>
            </Link>
            <Link className="site-button secondary" to="/features">
              {english ? "See how it works" : "دیدن امکانات"}
            </Link>
          </div>
          <p className="availability-note">
            {english
              ? "Audio transcription runs in your browser; the recording stays on this device."
              : "رونویسی صوت در مرورگر انجام می‌شود؛ فایل صدا از دستگاه بیرون نمی‌رود."}
          </p>
        </div>

        <div className="hero-visual" role="group" aria-label={english ? "A PDF becoming a study booklet" : "تبدیل PDF به جزوهٔ مطالعاتی"}>
          <picture className="hero-product">
            <img
              className="hero-icon"
              src={gamasIconCutoutWebp}
              alt={english ? "Ink ceramic Gamas ECG icon" : "نشان سرامیکی گاماس با خط نوار قلب"}
              width={1024}
              height={1024}
              loading="eager"
              {...{ fetchpriority: "high" }}
              decoding="async"
            />
          </picture>
          <div className="glass launcher-preview" aria-label={english ? "Product preview" : "پیش‌نمایش فضای کار"}>
            <div className="launcher-top">
              <span className="launcher-title">
                <i className="launcher-led" aria-hidden="true" />
                {english ? "Study workspace" : "فضای کار مطالعه"}
              </span>
              <span dir="ltr"><Kbd>{shortcutKey}</Kbd> <Kbd>K</Kbd></span>
            </div>
            <div className="launcher-body">
              <div className="launcher-file">
                <div className="launcher-file-head">
                  <span className="file-mark"><Icon name="doc" size={15} /></span>
                  <span>
                    <strong dir="ltr">Cardiac-cycle.pdf</strong>
                    <small>{english ? "Lecture slides · 18 pages" : "اسلاید درس · ۱۸ صفحه"}</small>
                  </span>
                </div>
                <div className="launcher-wave" aria-hidden="true">
                  {waveHeights.map((height, index) => <i key={index} style={{ height: `${height}%` }} />)}
                </div>
                <div className="launcher-file-lines" aria-hidden="true">
                  <i /><i /><i /><i />
                </div>
              </div>
              <div className="launcher-output">
                <div className="launcher-output-head">
                  <strong>{english ? "Study output" : "خروجی مطالعه"}</strong>
                  <span>{english ? "Ready" : "آماده"}</span>
                </div>
                <div className="launcher-output-row">
                  <Icon name="library" size={14} />
                  {english ? "Sourced booklet" : "جزوهٔ منبع‌دار"}
                </div>
                <div className="launcher-output-row">
                  <Icon name="review" size={14} />
                  {english ? "Review questions" : "پرسش‌های مرور"}
                </div>
                <div className="launcher-output-row">
                  <Icon name="text" size={14} />
                  {english ? "One-page summary" : "خلاصهٔ یک‌صفحه‌ای"}
                </div>
              </div>
            </div>
            <div className="launcher-bottom">
              <span>{english ? "Source references kept with each answer" : "ارجاع منبع کنار هر پاسخ می‌ماند"}</span>
              <span><Kbd>↵</Kbd> {english ? "Open" : "باز کردن"}</span>
            </div>
          </div>
        </div>
      </section>

      <section className="site-container home-steps" aria-labelledby="home-steps-title">
        <div className="home-section-head">
          <h2 id="home-steps-title">{english ? "From file to review, in three steps" : "از فایل تا مرور، در سه قدم"}</h2>
        </div>
        <ol className="steps-list">
          {STEPS.map((step, index) => {
            const number = `0${index + 1}`;
            return (
              <li key={step.en}>
                <FadeContent trigger="scroll" blur duration={0.8} threshold={0.2} delay={index * 0.12}>
                  <span className="step-index nums">{english ? number : toFa(number)}</span>
                  <h3>{english ? step.en : step.fa}</h3>
                  <p>{english ? step.enBody : step.faBody}</p>
                </FadeContent>
              </li>
            );
          })}
        </ol>
      </section>

      <section className="site-container home-key-row" aria-label={english ? "Workspace qualities" : "ویژگی‌های فضای کار"}>
        <KeyTile
          title={english ? "Page-cited" : "با ارجاع صفحه"}
          description={english ? "Every answer links to its source page." : "هر پاسخ به صفحهٔ منبعش وصل است."}
          glyph={<span className="key-icon"><Icon name="doc" size={18} /></span>}
          to="/features"
          className="home-key"
        />
        <KeyTile
          title={english ? "File to review" : "از فایل تا مرور"}
          description={english ? "PDF, slides or audio in one workspace." : "PDF، اسلاید یا صدا در یک فضای کار."}
          glyph={<span className="key-icon"><Icon name="clock" size={18} /></span>}
          hot
          to="/features"
          className="home-key"
        />
        <KeyTile
          title={english ? "Audio stays local" : "صدا روی دستگاه"}
          description={english ? "Transcription runs in your browser." : "رونویسی در خود مرورگر انجام می‌شود."}
          glyph={<span className="key-icon"><Icon name="lock" size={18} /></span>}
          to="/transcribe"
          className="home-key"
        />
        <KeyTile
          title={english ? "Built for Persian" : "فارسیِ کامل"}
          description={english ? "Persian digits, Jalali dates, RTL text." : "اعداد فارسی، تاریخ شمسی، متن راست‌به‌چپ."}
          glyph={<span className="key-icon"><Icon name="text" size={18} /></span>}
          to="/features"
          className="home-key"
        />
      </section>

      <section className="site-container" aria-labelledby="home-bento-title">
        <div className="home-section-head">
          <h2 id="home-bento-title">{english ? "A closer look at the work" : "مطالعه، با جزئیات روشن‌تر"}</h2>
          <p>
            {english
              ? "Keep the original material, the generated booklet and each source reference close together."
              : "محتوای اصلی، جزوهٔ ساخته‌شده و ارجاع هر پرسش را کنار هم نگه دار."}
          </p>
        </div>
        <BentoGrid className="home-bento-grid">
          <BentoCard className="bento-card bento-review">
            <div>
              <h3>{english ? "Review with context" : "مرور با ارجاع"}</h3>
              <p>{english ? "Each question stays connected to its source page." : "هر پرسش به صفحه‌ای که از آن آمده وصل می‌ماند."}</p>
            </div>
            <div className="paper-question">
              <p>{english ? "Where is the mitral valve located?" : "دریچهٔ میترال بین کدام حفره‌ها قرار دارد؟"}</p>
              <div className="paper-choice-list" aria-label={english ? "Example answers" : "گزینه‌های نمونه"}>
                <span className="paper-choice">{english ? "Right atrium and ventricle" : "دهلیز راست و بطن راست"}</span>
                <span className="paper-choice is-correct">{english ? "Left atrium and ventricle" : "دهلیز چپ و بطن چپ"}</span>
                <span className="paper-choice">{english ? "Left and right ventricles" : "بطن چپ و راست"}</span>
                <span className="paper-choice">{english ? "Aorta and left ventricle" : "آئورت و بطن چپ"}</span>
              </div>
              <small>{english ? "Sample lecture PDF · page 12" : "نمونهٔ آموزشی · صفحهٔ ۱۲"}</small>
            </div>
          </BentoCard>

          <BentoCard className="bento-card bento-booklet">
            <div>
              <h3>{english ? "A booklet you can read" : "جزوه‌ای برای خواندن"}</h3>
              <p>{english ? "Warm paper, clear structure and references that remain visible." : "ساختار روشن و ارجاع‌هایی که در متن دیده می‌شوند."}</p>
            </div>
            <picture>
              <img
                src={bookletWebp}
                alt={english ? "Open printed study booklet on a linen desk" : "جزوهٔ چاپی باز روی میز کتانی"}
                width={1376}
                height={768}
                loading="lazy"
                decoding="async"
              />
            </picture>
          </BentoCard>

          <BentoCard className="bento-card bento-transcribe">
            <div>
              <h3>{english ? "Transcribe on-device" : "رونویسی، روی دستگاه"}</h3>
              <p>{english ? "TinyASR turns a lecture recording into editable text in your browser." : "TinyASR صدای درس را در مرورگر به متن قابل ویرایش تبدیل می‌کند."}</p>
            </div>
            <picture className="bento-mic">
              <img
                src={micWebp}
                alt={english ? "Cream ceramic desk microphone" : "میکروفون سرامیکی رومیزی"}
                width={1024}
                height={1024}
                loading="lazy"
                decoding="async"
              />
            </picture>
          </BentoCard>

          <BentoCard className="bento-card bento-privacy">
            <div>
              <h3>{english ? "Audio stays here" : "صدا از مرورگر بیرون نمی‌رود"}</h3>
              <p>{english ? "The recording is processed locally; only the text you choose to save remains in the workspace." : "فایل صدا محلی پردازش می‌شود؛ فقط متنی که ذخیره می‌کنی در فضای کار می‌ماند."}</p>
              <Link className="text-link" to="/transcribe">{english ? "Explore transcription" : "آشنایی با رونویسی"} <span aria-hidden="true">←</span></Link>
            </div>
            <div className="bento-privacy-readout" role="img" aria-label={english ? "Network upload: 0 bytes" : "ارسال شبکه: ۰ بایت"}>
              <Icon name="lock" size={20} />
              <span>{english ? "Network upload" : "ارسال شبکه"}</span>
              <strong className="nums">{english ? "0 bytes" : "۰ بایت"}</strong>
            </div>
          </BentoCard>
        </BentoGrid>
      </section>

      <section className="home-journal">
        <div className="site-container journal-inner">
          <div>
            <h2>{english ? "Notes for the next study session" : "یادداشت‌هایی برای جلسهٔ بعدی مطالعه"}</h2>
            <p>{english ? "Read the Gamas journal on learning, research and study practice." : "یادداشت‌های مجلهٔ گاماس دربارهٔ یادگیری، پژوهش و شیوهٔ مطالعه."}</p>
          </div>
          <div className="journal-actions">
            <Link className="site-button" to="/register">
              {english ? "Start studying" : "شروع رایگان"}
              <span aria-hidden="true">{english ? "→" : "←"}</span>
            </Link>
            <Link className="site-button secondary" to="/blog">
              {english ? "Open the journal" : "رفتن به مجله"}
            </Link>
          </div>
        </div>
      </section>
    </>
  );
}
