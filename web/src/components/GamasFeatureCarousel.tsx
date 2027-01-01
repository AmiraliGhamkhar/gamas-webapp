"use client";

import { useState } from "react";
import { Link } from "react-router-dom";
import carouselAskWebp from "../assets/marketing/carousel-ask.webp";
import carouselBookletWebp from "../assets/marketing/carousel-booklet.webp";
import carouselExportWebp from "../assets/marketing/carousel-export.webp";
import carouselReviewWebp from "../assets/marketing/carousel-review.webp";
import carouselTinyAsrWebp from "../assets/marketing/carousel-tinyasr.webp";
import liquidAskWebp from "../assets/marketing/liquid-ask.webp";
import liquidBookletWebp from "../assets/marketing/liquid-booklet.webp";
import liquidExportWebp from "../assets/marketing/liquid-export.webp";
import liquidReviewWebp from "../assets/marketing/liquid-review.webp";
import liquidTinyAsrWebp from "../assets/marketing/liquid-tinyasr.webp";
import { Card, Carousel, type CardData } from "./ui/apple-cards-carousel";
import { LiquidDrag, type LiquidDragItem } from "./ui/LiquidDrag";

function FeatureModalBody({
  summary,
  points,
  ctaLabel,
  ctaTo,
  image,
  imageAlt,
}: {
  summary: string;
  points: string[];
  ctaLabel: string;
  ctaTo: string;
  image: string;
  imageAlt: string;
}) {
  return (
    <div className="space-y-6">
      <div className="rounded-3xl border border-line2 bg-surface2 p-6 md:p-10">
        <p className="mx-auto max-w-3xl font-sans text-base leading-8 text-muted md:text-xl">
          <span className="font-bold text-text">{summary}</span>
        </p>
        <ul className="mx-auto mt-6 grid max-w-3xl gap-3 md:grid-cols-3">
          {points.map((point) => (
            <li
              key={point}
              className="rounded-2xl border border-line2 bg-surface p-4 text-sm leading-7 text-text"
            >
              {point}
            </li>
          ))}
        </ul>
        <div className="mt-8 flex flex-col items-center gap-6 md:flex-row md:justify-between">
          <img
            src={image}
            alt={imageAlt}
            width={384}
            height={512}
            className="h-56 w-44 rounded-2xl border border-line2 object-cover"
          />
          <Link
            to={ctaTo}
            className="inline-flex h-12 items-center justify-center rounded-full bg-primary px-7 text-sm font-bold text-onPrimary transition hover:bg-primaryHover"
          >
            {ctaLabel}
          </Link>
        </div>
      </div>
    </div>
  );
}

interface MobileSlideMeta {
  subtitle: string;
  ctaLabel: string;
  ctaTo: string;
}

const PERSIAN_DIGITS = ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"];
const toPersianNumber = (n: number) =>
  String(n).replace(/\d/g, (d) => PERSIAN_DIGITS[Number(d)] ?? d);

export function GamasFeatureCarousel({ english = false }: { english?: boolean }) {
  const [mobileIndex, setMobileIndex] = useState(0);

  const data: CardData[] = english
    ? [
        {
          category: "Booklet Studio",
          title: "Full study booklets without dropping details.",
          src: carouselBookletWebp,
          content: (
            <FeatureModalBody
              summary="Feed in PDFs, slides, notes, or recordings. Formulas, tables, and the points your professor actually emphasized stay in."
              points={[
                "Flip between the full booklet and a tight exam summary.",
                "Edit sections, tables, and headings directly in the studio.",
                "Every paragraph stays anchored to its original page.",
              ]}
              ctaLabel="Start building free"
              ctaTo="/register"
              image={carouselBookletWebp}
              imageAlt="Gamas study booklet"
            />
          ),
        },
        {
          category: "Local Privacy",
          title: "On-device audio transcription with 0 bytes uploaded.",
          src: carouselTinyAsrWebp,
          content: (
            <FeatureModalBody
              summary="TinyASR runs locally inside your browser so lecture recordings never leave your device."
              points={[
                "Works offline once the local speech model is cached.",
                "Timestamped segments ready for quick cleanup and editing.",
                "Send finished transcripts straight into Booklet Studio.",
              ]}
              ctaLabel="Try local transcription"
              ctaTo="/transcribe"
              image={carouselTinyAsrWebp}
              imageAlt="Local audio transcription"
            />
          ),
        },
        {
          category: "Active Recall",
          title: "Practice questions tied straight to the source page.",
          src: carouselReviewWebp,
          content: (
            <FeatureModalBody
              summary="Drill yourself with multiple-choice questions pulled from your own lectures, not generic test banks."
              points={[
                "See clear explanations alongside the exact source slide.",
                "Regenerate, reorder, or write custom exam questions.",
                "Track mastery across packs in one review hub.",
              ]}
              ctaLabel="Explore features"
              ctaTo="/features"
              image={carouselReviewWebp}
              imageAlt="Source-cited review cards"
            />
          ),
        },
        {
          category: "Grounded Ask AI",
          title: "Ask your lecture anything and jump to the exact moment.",
          src: carouselAskWebp,
          content: (
            <FeatureModalBody
              summary="Ask a question and get an answer pulled only from your class files, with timestamps that jump right to that moment."
              points={[
                "No hallucinated textbook filler outside your syllabus.",
                "One-click jump from any answer to the matching transcript line.",
                "Quick prompts tailored to each study pack.",
              ]}
              ctaLabel="Launch workspace"
              ctaTo="/register"
              image={carouselAskWebp}
              imageAlt="Grounded AI prism"
            />
          ),
        },
        {
          category: "Clean Exports",
          title: "Print-ready PDF, Word, and plain text in one click.",
          src: carouselExportWebp,
          content: (
            <FeatureModalBody
              summary="Download Persian RTL or English booklets ready to print, share, or study from the night before an exam."
              points={[
                "Typst-rendered PDFs with clean Persian typography.",
                "Editable DOCX files for personal annotations.",
                "Durable export archive kept inside each pack.",
              ]}
              ctaLabel="See pricing & credits"
              ctaTo="/pricing"
              image={carouselExportWebp}
              imageAlt="Print-ready exports"
            />
          ),
        },
      ]
    : [
        {
          category: "استودیوی جزوه",
          title: "جزوهٔ کامل و خلاصهٔ شب امتحان، بدون جا انداختن نکته‌ها.",
          src: carouselBookletWebp,
          content: (
            <FeatureModalBody
              summary="PDF، پاورپوینت، یادداشت یا صدای کلاس را بده و جزوه‌ای تحویل بگیر که فرمول‌ها، جدول‌ها و تأکیدهای استاد را کامل نگه می‌دارد."
              points={[
                "با یک کلیک بین جزوهٔ کامل و خلاصهٔ شب امتحان جابه‌جا شو.",
                "ویرایش مستقیم بخش‌ها، تیترها و جداول در استودیوی یک‌صفحه‌ای.",
                "حفظ ارجاع دقیق هر بخش به صفحه یا اسلاید منبع اصلی.",
              ]}
              ctaLabel="ساخت اولین جزوه"
              ctaTo="/register"
              image={carouselBookletWebp}
              imageAlt="جزوه علمی گاماس"
            />
          ),
        },
        {
          category: "حریم خصوصی",
          title: "رونویسی محلی صدا روی دستگاه؛ صفر بایت ارسال به سرور.",
          src: carouselTinyAsrWebp,
          content: (
            <FeatureModalBody
              summary="TinyASR همین داخل مرورگر اجرا می‌شود؛ صدای کلاس اصلاً از دستگاهت بیرون نمی‌رود."
              points={[
                "اجرای آفلاین پس از کش شدن مدل گفتار در مرورگر.",
                "متن زمان‌بندی‌شده و قابل ویرایش برای اصلاح سریع اصطلاحات.",
                "تبدیل مستقیم متن رونویسی‌شده به جزوهٔ کامل با یک کلیک.",
              ]}
              ctaLabel="آزمایش رونویسی محلی"
              ctaTo="/transcribe"
              image={carouselTinyAsrWebp}
              imageAlt="رونویسی محلی صوت"
            />
          ),
        },
        {
          category: "مرور هوشمند",
          title: "پرسش‌های مرور و تمرین، متصل به صفحهٔ منبع.",
          src: carouselReviewWebp,
          content: (
            <FeatureModalBody
              summary="به‌جای روخوانی خشک، با سؤال‌هایی تمرین کن که از همان جزوه درآمده‌اند. هر جا غلط زدی، مستقیم برمی‌گردی سر همان صفحه."
              points={[
                "پاسخنامهٔ تشریحی همراه با شماره صفحه و ارجاع منبع.",
                "امکان تولید مجدد، مرتب‌سازی یا افزودن سؤال‌های دلخواه.",
                "دسترسی متمرکز به مرور همهٔ بسته‌های مطالعاتی در یک صفحه.",
              ]}
              ctaLabel="دیدن جزئیات امکانات"
              ctaTo="/features"
              image={carouselReviewWebp}
              imageAlt="کارت‌های مرور هوشمند"
            />
          ),
        },
        {
          category: "دستیار بپرس",
          title: "از درس خودت بپرس و دقیقاً به همان لحظهٔ کلاس برو.",
          src: carouselAskWebp,
          content: (
            <FeatureModalBody
              summary="«بپرس» فقط از روی محتوای همین جلسه جواب می‌دهد. روی ارجاع کلیک کنی، مستقیم می‌روی سر همان دقیقه از کلاس."
              points={[
                "پاسخ‌های مستند بدون اضافه‌گویی خارج از سرفصل استاد.",
                "پرش سریع از پاسخ به سگمنت دقیق رونویسی کلاس.",
                "پیشنهاد پرسش‌های آماده متناسب با ساختار هر جزوه.",
              ]}
              ctaLabel="شروع رایگان در گاماس"
              ctaTo="/register"
              image={carouselAskWebp}
              imageAlt="دستیار هوشمند بپرس"
            />
          ),
        },
        {
          category: "خروجی حرفه‌ای",
          title: "خروجی PDF و Word آمادهٔ چاپ با تایپوگرافی فارسی.",
          src: carouselExportWebp,
          content: (
            <FeatureModalBody
              summary="جزوهٔ کامل یا خلاصه را با یک کلیک به شکل PDF آمادهٔ چاپ، Word قابل ویرایش یا متن ساده دانلود کن."
              points={[
                "صفحه‌آرایی تمیز راست‌به‌چپ با اعداد فارسی و جدول‌های خوانا.",
                "خروجی DOCX قابل ویرایش برای افزودن حاشیه‌نویسی شخصی.",
                "بایگانی دائمی خروجی‌ها در تاریخچهٔ هر بستهٔ مطالعاتی.",
              ]}
              ctaLabel="مشاهدهٔ تعرفه‌ها و اعتبار"
              ctaTo="/pricing"
              image={carouselExportWebp}
              imageAlt="خروجی PDF و Word"
            />
          ),
        },
      ];

  const liquidItems: LiquidDragItem[] = english
    ? [
        {
          title: "Booklet Studio",
          image: liquidBookletWebp,
          background: "rgb(32 32 32)",
          color: "rgb(247 245 242)",
          imageScale: 1.15,
          alt: "3D obsidian study notebook with tangerine bookmark",
        },
        {
          title: "Local Privacy",
          image: liquidTinyAsrWebp,
          background: "rgb(21 21 21)",
          color: "rgb(255 179 138)",
          imageScale: 1.14,
          alt: "3D condenser microphone with glowing tangerine acoustic ring",
        },
        {
          title: "Active Recall",
          image: liquidReviewWebp,
          background: "rgb(41 41 41)",
          color: "rgb(247 245 242)",
          imageScale: 1.14,
          alt: "3D fanned obsidian and smoked glass review cards",
        },
        {
          title: "Grounded AI",
          image: liquidAskWebp,
          background: "rgb(255 107 53)",
          color: "rgb(21 21 21)",
          imageScale: 1.16,
          alt: "3D obsidian and frosted glass optical prism",
        },
        {
          title: "Clean Exports",
          image: liquidExportWebp,
          background: "rgb(32 32 32)",
          color: "rgb(255 107 53)",
          imageScale: 1.15,
          alt: "3D layered document sheets with tangerine seal",
        },
      ]
    : [
        {
          title: "استودیوی جزوه",
          image: liquidBookletWebp,
          background: "rgb(32 32 32)",
          color: "rgb(247 245 242)",
          imageScale: 1.15,
          alt: "جزوه سه‌بعدی با بوکمارک نارنجی",
        },
        {
          title: "حریم خصوصی",
          image: liquidTinyAsrWebp,
          background: "rgb(21 21 21)",
          color: "rgb(255 179 138)",
          imageScale: 1.14,
          alt: "میکروفون استودیویی محلی با حلقه نور نارنجی",
        },
        {
          title: "مرور هوشمند",
          image: liquidReviewWebp,
          background: "rgb(41 41 41)",
          color: "rgb(247 245 242)",
          imageScale: 1.14,
          alt: "کارت‌های مرور هوشمند سه‌بعدی",
        },
        {
          title: "دستیار بپرس",
          image: liquidAskWebp,
          background: "rgb(255 107 53)",
          color: "rgb(21 21 21)",
          imageScale: 1.16,
          alt: "منشور نوری سه‌بعدی دستیار هوش مصنوعی",
        },
        {
          title: "خروجی حرفه‌ای",
          image: liquidExportWebp,
          background: "rgb(32 32 32)",
          color: "rgb(255 107 53)",
          imageScale: 1.15,
          alt: "صفحات سه‌بعدی خروجی PDF و Word",
        },
      ];

  const mobileMeta: MobileSlideMeta[] = english
    ? [
        {
          subtitle: "Full study booklets without dropping details.",
          ctaLabel: "Start building free",
          ctaTo: "/register",
        },
        {
          subtitle: "On-device audio transcription with 0 bytes uploaded.",
          ctaLabel: "Try local transcription",
          ctaTo: "/transcribe",
        },
        {
          subtitle: "Practice questions tied straight to the source page.",
          ctaLabel: "Explore features",
          ctaTo: "/features",
        },
        {
          subtitle: "Ask your lecture anything and jump to the exact moment.",
          ctaLabel: "Launch workspace",
          ctaTo: "/register",
        },
        {
          subtitle: "Print-ready PDF, Word, and plain text in one click.",
          ctaLabel: "See pricing",
          ctaTo: "/pricing",
        },
      ]
    : [
        {
          subtitle: "جزوهٔ کامل و خلاصهٔ شب امتحان، بدون جا انداختن نکته‌ها.",
          ctaLabel: "ساخت اولین جزوه",
          ctaTo: "/register",
        },
        {
          subtitle: "رونویسی محلی صدا روی دستگاه؛ صفر بایت ارسال به سرور.",
          ctaLabel: "آزمایش رونویسی محلی",
          ctaTo: "/transcribe",
        },
        {
          subtitle: "پرسش‌های مرور و تمرین، متصل به صفحهٔ منبع.",
          ctaLabel: "دیدن جزئیات",
          ctaTo: "/features",
        },
        {
          subtitle: "از درس خودت بپرس و دقیقاً به همان لحظهٔ کلاس برو.",
          ctaLabel: "شروع رایگان",
          ctaTo: "/register",
        },
        {
          subtitle: "خروجی PDF و Word آمادهٔ چاپ با تایپوگرافی فارسی.",
          ctaLabel: "مشاهدهٔ تعرفه‌ها",
          ctaTo: "/pricing",
        },
      ];

  const activeMeta = mobileMeta[mobileIndex] ?? mobileMeta[0];

  const cards = data.map((card, index) => (
    <Card key={card.src} card={card} index={index} />
  ));

  return (
    <section
      className="w-full bg-bg py-16 md:py-24"
      aria-labelledby="gamas-carousel-title"
    >
      <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 md:flex-row md:items-end md:justify-between">
        <div>
          <p className="text-sm font-semibold apple-carousel-category">
            {english ? "Inside Gamas" : "امکانات گاماس"}
          </p>
          <h2
            id="gamas-carousel-title"
            className="mt-2 font-sans text-2xl font-extrabold text-text md:text-5xl"
          >
            {english
              ? "Five tools built for real exam prep."
              : "ابزارهایی که واقعاً سر درس خواندن به کار می‌آیند."}
          </h2>
        </div>
        <Link
          to="/features"
          className="inline-flex items-center gap-2 text-sm font-semibold text-brand transition hover:text-text"
        >
          <span>{english ? "Explore all features" : "مشاهدهٔ همهٔ امکانات"}</span>
          <span aria-hidden="true">{english ? "→" : "←"}</span>
        </Link>
      </div>

      {/* Mobile: LiquidDrag WebGL2 tactile showcase with bespoke 3D transparent cutouts */}
      <div className="mt-8 px-4 md:hidden">
        <div className="h-[430px] w-full overflow-hidden rounded-[28px] border border-line bg-surface">
          <LiquidDrag
            items={liquidItems}
            initialIndex={0}
            duration={0.85}
            dragSensitivity={1.08}
            distortion={1}
            dispersion={1}
            shine={1}
            titleSize={1.12}
            imageSize={1.14}
            rotateImages={false}
            fontFamily={english ? "Vazirmatn, sans-serif" : "Lalezar, Vazirmatn, sans-serif"}
            fontWeight={english ? 700 : 400}
            maxDpr={2}
            draggable
            keyboard
            showArrows
            loop
            onIndexChange={setMobileIndex}
            ariaLabel={english ? "Gamas feature showcase" : "ویترین امکانات گاماس"}
          />
        </div>
        <div className="mt-4 flex flex-col gap-3 rounded-2xl border border-line bg-surface px-4 py-4">
          <div className="flex items-center justify-between gap-3">
            <span className="text-xs font-semibold text-muted">
              {english
                ? `${mobileIndex + 1} / ${liquidItems.length} · Swipe to explore`
                : `${toPersianNumber(mobileIndex + 1)} از ${toPersianNumber(liquidItems.length)} · برای تغییر بکشید`}
            </span>
            <div className="flex items-center gap-1.5" aria-hidden="true">
              {liquidItems.map((slide, idx) => (
                <span
                  key={slide.title}
                  className={
                    idx === mobileIndex
                      ? "h-1.5 w-5 rounded-full bg-primary transition-all duration-300"
                      : "h-1.5 w-1.5 rounded-full bg-line2 transition-all duration-300"
                  }
                />
              ))}
            </div>
          </div>
          <p className="text-sm leading-7 text-text">{activeMeta.subtitle}</p>
          <div>
            <Link
              to={activeMeta.ctaTo}
              className="inline-flex h-10 items-center justify-center rounded-full bg-primary px-5 text-xs font-bold text-onPrimary transition hover:bg-primaryHover"
            >
              {activeMeta.ctaLabel}
            </Link>
          </div>
        </div>
      </div>

      {/* Desktop: Apple Cards Carousel */}
      <div className="hidden md:block">
        <Carousel items={cards} />
      </div>
    </section>
  );
}
