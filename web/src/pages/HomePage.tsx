import { Link, useLocation } from "react-router-dom";
import { lazy, Suspense, useState, type CSSProperties, type PointerEvent, type ReactNode } from "react";

const Hero3DCanvas = lazy(() => import("../ui/hero3d/Hero3DCanvas"));
import bookletWebp from "../assets/marketing/booklet-photo.webp";
import heroEditorialBgWebp from "../assets/marketing/hero-editorial-bg.webp";
import micWebp from "../assets/marketing/mic-3d.webp";
import gamasIconCutoutWebp from "../assets/brand/gamas-icon-cutout.webp";
import { BentoCard, BentoGrid } from "../ui/BentoGrid";
import { Icon } from "../ui/Icon";
import { InteractiveStudyCanvas } from "../ui/InteractiveStudyCanvas";
import { Kbd } from "../ui/Kbd";
import { KeyTile } from "../ui/KeyTile";
import { RevealWords } from "../ui/motion/RevealText";

const waveHeights = [22, 34, 48, 32, 68, 44, 84, 52, 31, 62, 40, 73, 51, 27, 55, 36, 44, 23];

type PreviewTab = "booklet" | "review" | "summary";

function MarkedWord({ children }: { children: ReactNode }) {
  return <span className="marker-underline">{children}</span>;
}

export function HomePage() {
  const english = useLocation().pathname === "/en";
  const [activeTab, setActiveTab] = useState<PreviewTab>("booklet");
  const [selectedChoice, setSelectedChoice] = useState<number>(1);
  const [parallax, setParallax] = useState({ x: 0, y: 0 });

  const shortcutKey =
    typeof navigator !== "undefined" && /Mac|iPhone|iPad|iPod/.test(navigator.platform)
      ? "⌘"
      : "Ctrl";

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

  const previewCopy: Record<
    PreviewTab,
    { fileTitle: string; fileMeta: string; snippet: string; citation: string }
  > = {
    booklet: {
      fileTitle: "Cardiac-cycle.pdf",
      fileMeta: english ? "Lecture slides · 18 pages" : "اسلاید درس · ۱۸ صفحه",
      snippet: english
        ? "Ventricular systole begins as mitral and tricuspid valves close (S1), pushing pressure above aortic resistance."
        : "سیستول بطنی با بسته شدن دریچه‌های میترال و تریکوسپید (صدای اول قلب) آغاز می‌شود و فشار بطن از آئورت عبور می‌کند.",
      citation: english ? "Cited · slide 12" : "ارجاع · اسلاید ۱۲",
    },
    review: {
      fileTitle: "Cardiac-cycle.pdf",
      fileMeta: english ? "4 targeted recall questions" : "۴ پرسش مرور منبع‌دار",
      snippet: english
        ? "Q2: Which phase immediately follows isovolumetric contraction when aortic pressure is exceeded?"
        : "سؤال ۲: بلافاصله پس از انقباض هم‌حجمی و عبور فشار بطن چپ از آئورت، کدام فاز آغاز می‌شود؟",
      citation: english ? "Answer linked · slide 14" : "پاسخ متصل به اسلاید ۱۴",
    },
    summary: {
      fileTitle: "Cardiac-cycle.pdf",
      fileMeta: english ? "One-page exam sheet" : "چکیدهٔ یک‌صفحه‌ای شب امتحان",
      snippet: english
        ? "4 phases · 2 heart sounds (S1/S2) · 3 pressure crossovers condensed into one scannable sheet."
        : "۴ فاز چرخه · ۲ صدای اصلی (S1/S2) · ۳ نقطهٔ تقاطع فشار در یک برگ مرور سریع.",
      citation: english ? "Export ready · PDF" : "آمادهٔ چاپ و خروجی",
    },
  };

  const activePreview = previewCopy[activeTab];

  const quizChoices = english
    ? [
        "Right atrium and ventricle",
        "Left atrium and ventricle",
        "Left and right ventricles",
        "Aorta and left ventricle",
      ]
    : [
        "دهلیز راست و بطن راست",
        "دهلیز چپ و بطن چپ",
        "بطن چپ و راست",
        "آئورت و بطن چپ",
      ];

  return (
    <>
      <link rel="preload" as="image" href={heroEditorialBgWebp} type="image/webp" />
      <link rel="preload" as="image" href={gamasIconCutoutWebp} type="image/webp" />
      <div className="hero-stage" data-scroll-section="hero">
        <img
          className="hero-backdrop-img"
          src={heroEditorialBgWebp}
          alt=""
          aria-hidden="true"
          width={1344}
          height={756}
          loading="eager"
          decoding="async"
        />
        <InteractiveStudyCanvas />
        <section className="site-container hero-grid" aria-labelledby="home-title">
          <div className="hero-copy" data-lang={english ? "en" : "fa"}>
            <h1 id="home-title">
              {english ? (
                <RevealWords
                  text="Your shortcut to any"
                  accentWord="booklet"
                  renderAccent={(w) => <MarkedWord>{w}</MarkedWord>}
                />
              ) : (
                <RevealWords
                  text="میانبر تو به هر"
                  accentWord="جزوه‌ای"
                  renderAccent={(w) => <MarkedWord>{w}</MarkedWord>}
                />
              )}
            </h1>
            <p data-hero-seq="copy" style={{ "--seq-i": 1 } as CSSProperties}>
              {english
                ? "Bring in a PDF, slides, notes or a lecture recording. Get a sourced study booklet and review questions, all in one workspace."
                : <>فایل <bdi dir="ltr">PDF</bdi>، اسلاید، متن یا صدای درس را وارد کن؛ جزوهٔ منبع‌دار و پرسش‌های مرور را در یک فضای کار بساز</>}
            </p>
            <div className="hero-actions" data-hero-seq="cta" style={{ "--seq-i": 2 } as CSSProperties}>
              <Link className="site-button" to="/register">
                {english ? "Start studying" : "شروع رایگان"}
                <span aria-hidden="true">{english ? "→" : "←"}</span>
              </Link>
              <Link className="hero-secondary-link" to="/features">
                {english ? "See how it works" : "دیدن امکانات"}
                <span aria-hidden="true">{english ? "→" : "←"}</span>
              </Link>
            </div>
            <p className="availability-note" data-hero-seq="note" style={{ "--seq-i": 3 } as CSSProperties}>
              {english
                ? "Audio transcription runs in your browser; the recording stays on this device."
                : "رونویسی صوت در مرورگر انجام می‌شود؛ فایل صدا از دستگاه بیرون نمی‌رود"}
            </p>
          </div>

          <div
            data-hero-seq="visual"
            className="hero-visual"
            role="group"
            aria-label={english ? "A PDF becoming a study booklet" : "تبدیل PDF به جزوهٔ مطالعاتی"}
            onPointerMove={handleVisualMove}
            onPointerLeave={handleVisualLeave}
          >
            <div className="hero-3d-frame">
              <Suspense
                fallback={
                  <div className="hero-3d-fallback">
                    <img
                      className="hero-icon"
                      src={gamasIconCutoutWebp}
                      alt={english ? "Ink ceramic Gamas ECG icon" : "نشان سرامیکی گاماس با خط نوار قلب"}
                      width={1024}
                      height={1024}
                      loading="eager"
                      decoding="async"
                    />
                  </div>
                }
              >
                <Hero3DCanvas
                  mode={activeTab}
                  pointer={parallax}
                  fallbackImage={gamasIconCutoutWebp}
                  fallbackAlt={english ? "Ink ceramic Gamas ECG icon" : "نشان سرامیکی گاماس با خط نوار قلب"}
                />
              </Suspense>
            </div>
            <div
              className="glass-3d launcher-preview"
              aria-label={english ? "Product preview" : "پیش‌نمایش فضای کار"}
              style={
                {
                  "--tilt-x": `${(-parallax.y * 4.5).toFixed(2)}deg`,
                  "--tilt-y": `${(parallax.x * 5.5).toFixed(2)}deg`,
                  "--shift-x": `${(parallax.x * 4).toFixed(2)}px`,
                  "--shift-y": `${(parallax.y * 3).toFixed(2)}px`,
                  "--glare-x": `${((parallax.x + 0.5) * 100).toFixed(1)}%`,
                  "--glare-y": `${((parallax.y + 0.5) * 100).toFixed(1)}%`,
                  "--glare-opacity": parallax.x !== 0 || parallax.y !== 0 ? "0.9" : "0.28",
                } as CSSProperties
              }
            >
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
                      <strong dir="ltr">{activePreview.fileTitle}</strong>
                      <small>{activePreview.fileMeta}</small>
                    </span>
                  </div>
                  <div className="launcher-wave" aria-hidden="true">
                    {waveHeights.map((height, index) => <i key={index} style={{ height: `${height}%` }} />)}
                  </div>
                  <p className="launcher-snippet">{activePreview.snippet}</p>
                  <div className="launcher-citation-tag">
                    <span>{activePreview.citation}</span>
                  </div>
                </div>
                <div className="launcher-output" role="tablist" aria-label={english ? "Output views" : "نماهای خروجی"}>
                  <div className="launcher-output-head">
                    <strong>{english ? "Study output" : "خروجی مطالعه"}</strong>
                    <span>{english ? "Ready" : "آماده"}</span>
                  </div>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "booklet"}
                    className={`launcher-output-row ${activeTab === "booklet" ? "is-active" : ""}`}
                    onClick={() => setActiveTab("booklet")}
                  >
                    <Icon name="library" size={14} />
                    {english ? "Sourced booklet" : "جزوهٔ منبع‌دار"}
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "review"}
                    className={`launcher-output-row ${activeTab === "review" ? "is-active" : ""}`}
                    onClick={() => setActiveTab("review")}
                  >
                    <Icon name="review" size={14} />
                    {english ? "Review questions" : "پرسش‌های مرور"}
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "summary"}
                    className={`launcher-output-row ${activeTab === "summary" ? "is-active" : ""}`}
                    onClick={() => setActiveTab("summary")}
                  >
                    <Icon name="text" size={14} />
                    {english ? "One-page summary" : "خلاصهٔ یک‌صفحه‌ای"}
                  </button>
                </div>
              </div>
              <div className="launcher-bottom">
                <span>{english ? "Source references kept with each answer" : "ارجاع منبع کنار هر پاسخ می‌ماند"}</span>
                <span><Kbd>↵</Kbd> {english ? "Open" : "باز کردن"}</span>
              </div>
            </div>
          </div>
        </section>
      </div>

      <section className="site-container home-key-row" data-reveal-group aria-label={english ? "Workspace qualities" : "ویژگی‌های فضای کار"}>
        <KeyTile
          title={english ? "Page-cited" : "با ارجاع صفحه"}
          description={english ? "Every answer links to its source page." : "هر پاسخ به صفحهٔ منبعش وصل است"}
          glyph={<span className="key-icon"><Icon name="doc" size={18} /></span>}
          to="/features"
          className="home-key"
        />
        <KeyTile
          title={english ? "File to review" : "از فایل تا مرور"}
          description={english ? "PDF, slides or audio in one workspace." : "اسلاید، متن یا صدا در یک فضای کار"}
          glyph={<span className="key-icon"><Icon name="clock" size={18} /></span>}
          hot
          to="/features"
          className="home-key"
        />
        <KeyTile
          title={english ? "Audio stays local" : "صدا روی دستگاه"}
          description={english ? "Transcription runs in your browser." : "رونویسی در خود مرورگر انجام می‌شود"}
          glyph={<span className="key-icon"><Icon name="lock" size={18} /></span>}
          to="/transcribe"
          className="home-key"
        />
        <KeyTile
          title={english ? "Built for Persian" : "فارسیِ کامل"}
          description={english ? "Persian digits, Jalali dates, RTL text." : "اعداد فارسی، تاریخ شمسی، متن راست‌به‌چپ"}
          glyph={<span className="key-icon"><Icon name="text" size={18} /></span>}
          to="/features"
          className="home-key"
        />
      </section>

      <section className="site-container home-workflow-section py-12" data-scroll-section="workflow" aria-labelledby="home-workflow-title">
        <div className="mb-6 flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h2 id="home-workflow-title" className="type-subheading text-text" data-reveal="heading">
              {english ? "From raw lecture to recall in three steps" : "از فایل خام تا مرور واقعی در سه گام"}
            </h2>
            <p className="type-lead mt-1">
              {english
                ? "One focused loop built around your original material."
                : "مسیر کوتاه و روشنی که منبع اصلی را کنار پاسخ‌ها نگه می‌دارد"}
            </p>
          </div>
          <Link className="text-link shrink-0" to="/features">
            {english ? "See every step" : "جزئیات کامل"} <span aria-hidden="true">{english ? "→" : "←"}</span>
          </Link>
        </div>
        <ol className="layout-grid home-workflow-grid" data-reveal-group>
          {[
            {
              step: english ? "1" : "۱",
              title: english ? "Drop PDF, slides, or audio" : "فایل، اسلاید یا صدا را وارد کن",
              body: english
                ? "Bring a lecture deck, textbook chapter, or local audio recording without leaving the browser."
                : "PDF، پاورپوینت، متن یا صدای کلاس را مستقیم اضافه کن؛ صدا روی دستگاه تو رونویسی می‌شود.",
            },
            {
              step: english ? "2" : "۲",
              title: english ? "Build a cited booklet" : "جزوهٔ ساختاریافته و منبع‌دار بگیر",
              body: english
                ? "Sections, summaries, and tables stay anchored to exact source pages so you can verify anything."
                : "تیترها، جدول‌ها و نکته‌های کلیدی همراه با ارجاع دقیق به صفحهٔ منبع ساخته می‌شوند.",
            },
            {
              step: english ? "3" : "۳",
              title: english ? "Review with targeted questions" : "با پرسش‌های مرور تثبیت کن",
              body: english
                ? "Test what stuck, jump back to the exact slide behind any miss, and save clean exports."
                : "با سؤال‌های دقیق مرور کن، روی هر خطا به منبع اصلی برگرد و خروجی منظم بگیر.",
            },
          ].map((item, idx) => (
            <li
              key={item.step}
              data-reveal-item
              style={{ "--stagger-i": idx } as CSSProperties}
              className="home-workflow-step flex flex-col gap-3 rounded-card border border-line2 bg-surface p-5 shadow-sm transition-colors hover:border-brand/40"
            >
              <span className="nums inline-flex h-8 w-8 items-center justify-center rounded-full border border-brand/30 bg-brandSoft text-sm font-bold text-brand">
                {item.step}
              </span>
              <h3 className="type-subheading text-text">{item.title}</h3>
              <p className="type-body text-muted">{item.body}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="site-container home-bento-section" data-scroll-section="bento" aria-labelledby="home-bento-title">
        <div className="home-section-head">
          <h2 id="home-bento-title" data-reveal="heading">{english ? "A closer look at the work" : "مطالعه، با جزئیات روشن‌تر"}</h2>
          <p>
            {english
              ? "Keep the original material, the generated booklet and each source reference close together."
              : "محتوای اصلی، جزوهٔ ساخته‌شده و ارجاع هر پرسش کنار هم می‌ماند"}
          </p>
        </div>
        <div data-reveal-group><BentoGrid className="home-bento-grid">
          <BentoCard className="bento-card bento-review">
            <div>
              <h3>{english ? "Review with context" : "مرور با ارجاع"}</h3>
              <p>{english ? "Each question stays connected to its source page." : "هر پرسش به صفحه‌ای که از آن آمده وصل می‌ماند"}</p>
            </div>
            <div className="paper-question">
              <p>{english ? "Where is the mitral valve located?" : "دریچهٔ میترال بین کدام حفره‌ها قرار دارد؟"}</p>
              <div className="paper-choice-list" role="radiogroup" aria-label={english ? "Example answers" : "گزینه‌های نمونه"}>
                {quizChoices.map((choice, idx) => {
                  const isCorrect = idx === 1;
                  const isPicked = selectedChoice === idx;
                  const stateClass = isCorrect && isPicked
                    ? "is-correct"
                    : isPicked && !isCorrect
                      ? "is-wrong"
                      : isCorrect && selectedChoice !== 1
                        ? "is-correct"
                        : "";
                  return (
                    <button
                      key={choice}
                      type="button"
                      role="radio"
                      aria-checked={isPicked}
                      className={`paper-choice ${stateClass}`.trim()}
                      onClick={() => setSelectedChoice(idx)}
                    >
                      {choice}
                    </button>
                  );
                })}
              </div>
              <small>
                {selectedChoice === 1
                  ? english
                    ? "Correct · Sample lecture PDF · page 12"
                    : "پاسخ درست · نمونهٔ آموزشی · صفحهٔ ۱۲"
                  : english
                    ? "Mitral valve sits between left atrium and ventricle · page 12"
                    : "دریچهٔ میترال بین دهلیز چپ و بطن چپ قرار دارد · صفحهٔ ۱۲"}
              </small>
            </div>
          </BentoCard>

          <BentoCard className="bento-card bento-booklet">
            <div>
              <h3>{english ? "A booklet you can read" : "جزوه‌ای برای خواندن"}</h3>
              <p>{english ? "Warm paper, clear structure and references that remain visible." : "ساختار روشن و ارجاع‌هایی که در متن دیده می‌شوند"}</p>
            </div>
            <picture data-reveal="media">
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
              <p>{english ? "TinyASR turns a lecture recording into editable text in your browser." : <><bdi dir="ltr">TinyASR</bdi> صدای درس را در مرورگر به متن قابل ویرایش تبدیل می‌کند</>}</p>
            </div>
            <picture className="bento-mic" data-reveal="media">
              <img
                src={micWebp}
                alt={english ? "Cream and terracotta ceramic desk microphone on linen" : "میکروفون سرامیکی رومیزی کرم و آجری روی میز کتانی"}
                width={800}
                height={800}
                loading="lazy"
                decoding="async"
              />
            </picture>
          </BentoCard>

          <BentoCard className="bento-card bento-privacy">
            <div>
              <h3>{english ? "Audio stays here" : "صدا از مرورگر بیرون نمی‌رود"}</h3>
              <p>{english ? "The recording is processed locally; only the text you choose to save remains in the workspace." : "فایل صدا محلی پردازش می‌شود؛ فقط متنی که ذخیره می‌کنی در فضای کار می‌ماند."}</p>
              <Link className="text-link" to="/transcribe">{english ? "Explore transcription" : "آشنایی با رونویسی"} <span aria-hidden="true">{english ? "→" : "←"}</span></Link>
            </div>
            <div className="bento-privacy-readout" role="img" aria-label={english ? "Network upload: 0 bytes" : "ارسال شبکه: ۰ بایت"}>
              <Icon name="lock" size={20} />
              <span>{english ? "Network upload" : "ارسال شبکه"}</span>
              <strong className="nums">{english ? "0 bytes" : "۰ بایت"}</strong>
            </div>
          </BentoCard>
        </BentoGrid></div>
      </section>

      <section className="home-journal" data-scroll-section="journal">
        <div className="site-container">
          <div className="paper journal-inner p-6 sm:p-8" data-reveal="card">
            <div>
              <h2>{english ? "Notes for the next study session" : "یادداشت‌هایی برای جلسهٔ بعدی مطالعه"}</h2>
              <p>{english ? "Read the Gamas journal on learning, research and study practice." : "یادداشت‌های مجلهٔ گاماس دربارهٔ یادگیری، پژوهش و شیوهٔ مطالعه"}</p>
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
        </div>
      </section>
    </>
  );
}
