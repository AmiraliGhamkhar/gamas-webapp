"use client";

import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { formatCredits, formatNumber, formatValidity, toFa } from "../../lib/format";
import type { CreditTariffs, PlanOption } from "../../services/api";
import { Magnetic } from "./magnetic-button";
import { Skeleton } from "./skeleton";
import "./ink-orbit-pricing.css";

export type PricingViewMode = "packs" | "tariffs";

export type InkOrbitCardItem = {
  id: string;
  kicker: string;
  badge?: string;
  badgeTone?: "accent" | "discount" | "neutral";
  metricValue: number | null;
  metricLabel: string;
  metricFormat?: "credits" | "free";
  subtitle: string;
  features: string[];
  ctaLabel: string;
  ctaTo: string;
  featured?: boolean;
};

type InkOrbitPricingProps = {
  plans: PlanOption[];
  tariffs: CreditTariffs | null;
  eyebrow?: string;
};

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/** Smoothly animates Persian credit figures when switching modes or cards. */
function CreditTicker({
  value,
  fallbackText,
}: {
  value: number | null;
  fallbackText: string;
}) {
  const [shown, setShown] = useState<number>(value ?? 0);
  const previousRef = useRef<number>(value ?? 0);

  useEffect(() => {
    if (value === null) return;
    if (prefersReducedMotion()) {
      previousRef.current = value;
      setShown(value);
      return;
    }

    const from = previousRef.current;
    if (from === value) {
      setShown(value);
      return;
    }

    const duration = 340;
    const start = performance.now();
    let frame = 0;

    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      setShown(Math.round(from + (value - from) * eased));
      if (progress < 1) {
        frame = requestAnimationFrame(tick);
      } else {
        previousRef.current = value;
        setShown(value);
      }
    };

    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value]);

  if (value === null) {
    return <span className="ip-metric">{fallbackText}</span>;
  }

  return <span className="ip-metric nums">{`${formatNumber(shown)} اعتبار`}</span>;
}

function CheckMark() {
  return (
    <span className="ip-check" aria-hidden="true">
      <svg
        width="11"
        height="11"
        viewBox="0 0 12 12"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M2.25 6.3 4.8 8.85 9.75 3.4" />
      </svg>
    </span>
  );
}

export function InkOrbitPricingSkeleton() {
  return (
    <section className="ip-section" aria-busy="true">
      <p className="sr-only" role="status">
        در حال دریافت تعرفه‌ها…
      </p>
      <div className="ip-inner">
        <div className="ip-head">
          <Skeleton className="h-7 w-40 rounded-full" />
          <Skeleton className="h-12 w-full max-w-[420px] rounded-full" />
          <Skeleton className="h-9 w-full max-w-[520px] rounded-full" />
        </div>
        <div className="ip-grid">
          {[0, 1, 2].map((index) => (
            <div key={index} className="ip-card">
              <div className="ip-card-top">
                <Skeleton className="h-4 w-24" />
                <Skeleton className="h-6 w-20 rounded-full" />
              </div>
              <div className="ip-metric-wrap">
                <Skeleton className="h-10 w-36 rounded-lg" />
                <Skeleton className="h-4 w-4/5" />
              </div>
              <hr className="ip-divider" />
              <div className="flex flex-col gap-2.5">
                <Skeleton className="h-4 w-5/6" />
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-4 w-4/5" />
              </div>
              <Skeleton className="mt-2 h-11 w-full rounded-full" />
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function buildPackCards(
  plans: PlanOption[],
  tariffs: CreditTariffs | null,
): InkOrbitCardItem[] {
  const featuredCredits =
    plans.length >= 3 ? Math.max(...plans.map((item) => item.credits)) : 0;

  return plans.map((plan) => {
    const isFeatured = featuredCredits > 0 && plan.credits === featuredCredits;
    const hasDiscount =
      plan.original_price != null && plan.original_price > plan.price;
    const discountPct = hasDiscount
      ? Math.round(
          ((plan.original_price! - plan.price) / plan.original_price!) * 100,
        )
      : 0;

    const bookletCount =
      tariffs && tariffs.booklet_credits > 0
        ? Math.floor(plan.credits / tariffs.booklet_credits)
        : 0;
    const questionCount =
      tariffs && tariffs.question_credits > 0
        ? Math.floor(plan.credits / tariffs.question_credits)
        : 0;

    const features: string[] = [];
    if (bookletCount > 0) {
      features.push(`معادل حدود ${toFa(bookletCount)} کتابچهٔ کامل`);
    }
    if (questionCount > 0) {
      features.push(`ظرفیت تولید حدود ${formatNumber(questionCount)} سؤال تمرینی`);
    }
    features.push(formatValidity(plan.validity_days));
    if (tariffs && tariffs.export_credits === 0) {
      features.push("خروجی گرفتن از کتابچه‌ها کاملاً رایگان");
    } else {
      features.push("قابل استفاده در کتابخانه، مرور و کاوش");
    }

    return {
      id: plan.code,
      kicker: isFeatured ? "پیشنهادی برای ترم" : "بستهٔ مطالعاتی",
      badge: isFeatured
        ? "بیشترین صرفه"
        : discountPct > 0
          ? `${toFa(discountPct)}٪ تخفیف`
          : undefined,
      badgeTone: isFeatured ? "accent" : discountPct > 0 ? "discount" : "neutral",
      metricValue: plan.credits,
      metricLabel: formatCredits(plan.credits),
      metricFormat: "credits",
      subtitle: isFeatured
        ? "برای کل ترم، چند درس هم‌زمان و مرورهای پشت‌سرهم."
        : "شارژ فوری در کیف پول و آمادهٔ استفاده برای فایل‌های درسی.",
      features,
      ctaLabel: "انتخاب و خرید",
      // Real checkout is the authenticated wallet; it preselects ?plan=.
      ctaTo: `/app/wallet?plan=${encodeURIComponent(plan.code)}`,
      featured: isFeatured,
    };
  });
}

function buildTariffCards(tariffs: CreditTariffs): InkOrbitCardItem[] {
  return [
    {
      id: "tariff-booklet",
      kicker: "ابزار اصلی",
      badge: "پرکاربردترین",
      badgeTone: "accent",
      metricValue: tariffs.booklet_credits,
      metricLabel: formatCredits(tariffs.booklet_credits),
      metricFormat: "credits",
      subtitle: "ساخت هر جزوهٔ مرتب از روی فایل، اسلاید یا صدای کلاس.",
      features: [
        "خلاصه‌سازی و دسته‌بندی فصل به فصل",
        "حفظ ارجاع دقیق به متن و صفحهٔ منبع",
        "ذخیرهٔ دائمی در کتابخانهٔ فضای کار",
      ],
      ctaLabel: "ورود و ساخت کتابچه",
      ctaTo: "/login",
      featured: true,
    },
    {
      id: "tariff-question",
      kicker: "مرور و تمرین",
      badge: "دقیق و مستند",
      badgeTone: "neutral",
      metricValue: tariffs.question_credits,
      metricLabel: formatCredits(tariffs.question_credits),
      metricFormat: "credits",
      subtitle: "هزینهٔ ساخت هر سؤال تمرینی و آزمونی.",
      features: [
        "پاسخ تشریحی همراه با استناد به منبع",
        "گروه‌بندی خودکار برای مرور هدفمند",
        "قابل ترکیب با امتیاز پاداش در بخش کاوش",
      ],
      ctaLabel: "شروع تمرین",
      ctaTo: "/login",
      featured: false,
    },
    {
      id: "tariff-export",
      kicker: "خروجی فایل",
      badge: tariffs.export_credits > 0 ? "مصرفی" : "رایگان",
      badgeTone: tariffs.export_credits > 0 ? "neutral" : "discount",
      metricValue: tariffs.export_credits > 0 ? tariffs.export_credits : null,
      metricLabel:
        tariffs.export_credits > 0
          ? formatCredits(tariffs.export_credits)
          : "رایگان",
      metricFormat: tariffs.export_credits > 0 ? "credits" : "free",
      subtitle: "دریافت خروجی خوانا از کتابچه‌ها برای مطالعهٔ آفلاین یا چاپ.",
      features: [
        "صفحه‌بندی تمیز و استاندارد فارسی",
        "دانلود مستقیم از فضای کار بدون محدودیت",
        tariffs.export_credits > 0
          ? `کسر ${formatCredits(tariffs.export_credits)} برای هر خروجی`
          : "بدون کسر اعتبار اضافه برای دانلود",
      ],
      ctaLabel: "ورود به فضای کار",
      ctaTo: "/login",
      featured: false,
    },
  ];
}

export function InkOrbitPricing({
  plans,
  tariffs,
  eyebrow = "شفاف و مبتنی بر اعتبار",
}: InkOrbitPricingProps) {
  const [mode, setMode] = useState<PricingViewMode>("packs");
  const hasTariffs = tariffs !== null;
  const activeMode: PricingViewMode =
    mode === "tariffs" && hasTariffs ? "tariffs" : "packs";

  const cards =
    activeMode === "tariffs" && tariffs
      ? buildTariffCards(tariffs)
      : buildPackCards(plans, tariffs);

  return (
    <section className="ip-section" aria-label="تعرفه‌ها و بسته‌های اعتبار گاماس">
      <div className="ip-inner">
        <div className="ip-head">
          <span className="ip-eyebrow">
            <span className="ip-eyebrow-dot" aria-hidden="true" />
            {eyebrow}
          </span>

          <div className="ip-toggle-wrap">
            {hasTariffs && (
              <div
                className="ip-toggle"
                role="group"
                aria-label="نمای تعرفه‌ها"
                data-active={activeMode === "tariffs" ? "second" : "first"}
              >
                <span className="ip-pill" aria-hidden="true" />
                <button
                  type="button"
                  className="ip-toggle-btn"
                  aria-pressed={activeMode === "packs"}
                  onClick={() => setMode("packs")}
                >
                  <span>بسته‌های اعتبار</span>
                  <span className="ip-toggle-chip nums">{toFa(plans.length)}</span>
                </button>
                <button
                  type="button"
                  className="ip-toggle-btn"
                  aria-pressed={activeMode === "tariffs"}
                  onClick={() => setMode("tariffs")}
                >
                  <span>تعرفهٔ مصرف ابزارها</span>
                </button>
              </div>
            )}

            {tariffs && (
              <ul className="ip-tariff-strip">
                <li>ساخت هر کتابچه: {formatCredits(tariffs.booklet_credits)}</li>
                <li>هر سؤال تولیدشده: {formatCredits(tariffs.question_credits)}</li>
                <li>
                  خروجی گرفتن:{" "}
                  {tariffs.export_credits > 0
                    ? formatCredits(tariffs.export_credits)
                    : "رایگان"}
                </li>
              </ul>
            )}
          </div>
        </div>

        <div className="ip-grid">
          {cards.map((card) => (
            <article
              key={`${activeMode}-${card.id}`}
              className={`ip-card${card.featured ? " is-featured" : ""}`}
            >
              {card.featured && (
                <>
                  <span className="ip-corner ip-corner-tl" aria-hidden="true" />
                  <span className="ip-corner ip-corner-tr" aria-hidden="true" />
                  <span className="ip-corner ip-corner-bl" aria-hidden="true" />
                  <span className="ip-corner ip-corner-br" aria-hidden="true" />
                </>
              )}

              <div className="ip-card-top">
                <span className="ip-card-kicker">{card.kicker}</span>
                {card.badge && (
                  <span
                    className={`ip-badge${
                      card.badgeTone === "accent"
                        ? " is-accent"
                        : card.badgeTone === "discount"
                          ? " is-discount nums"
                          : ""
                    }`}
                  >
                    {card.badge}
                  </span>
                )}
              </div>

              <div className="ip-metric-wrap">
                <CreditTicker
                  value={card.metricValue}
                  fallbackText={card.metricLabel}
                />
                <p className="ip-subtitle">{card.subtitle}</p>
              </div>

              <hr className="ip-divider" />

              <ul className="ip-features">
                {card.features.map((feature) => (
                  <li key={feature} className="ip-feature-item">
                    <CheckMark />
                    <span>{feature}</span>
                  </li>
                ))}
              </ul>

              <div className="ip-cta-wrap">
                <Magnetic strength={0.22}>
                  <Link className="ip-cta" to={card.ctaTo}>
                    {card.ctaLabel}
                  </Link>
                </Magnetic>
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
