/**
 * Shared chrome for the redesign mockup: the print-shop letterhead, the
 * recoloured Gamas monogram and the paper rules that hang under it.
 *
 * The monogram keeps the product's own ECG trace; only its plates change
 * (ink square, ruling-red trace) so the mark survives the new world.
 */

import { Link } from "react-router-dom";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import "./mockup.css";

const TRACE =
  "M6 18 h10 l3-9 4 15 3-11 3 5 h11";

/**
 * Whether the sheet is laid out in one column. The mockup uses this to move
 * the primary action between the title block and the colophon so that
 * exactly one copy of it exists in the document at any width — one button,
 * one accessible name, one tab stop.
 */
export function useSingleColumn(breakpoint = 1080) {
  const query = `(max-width: ${breakpoint}px)`;
  const [single, setSingle] = useState(() => {
    try {
      return (
        typeof window !== "undefined" &&
        typeof window.matchMedia === "function" &&
        window.matchMedia(query).matches
      );
    } catch {
      return false;
    }
  });

  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const list = window.matchMedia(query);
    const sync = () => setSingle(list.matches);
    sync();
    list.addEventListener("change", sync);
    return () => list.removeEventListener("change", sync);
  }, [query]);

  return single;
}

export function MockupMonogram({ size = 26 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 40 40"
      aria-hidden="true"
      focusable="false"
      style={{ display: "block", flex: "none" }}
    >
      <rect width="40" height="40" style={{ fill: "var(--mp-ink)" }} />
      <path
        d={TRACE}
        fill="none"
        style={{ stroke: "var(--mp-rule)" }}
        strokeWidth="3"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export const MOCKUP_SECTIONS = [
  { to: "/mockup/workspace", label: "داشبورد" },
  { to: "/mockup/workspace", label: "کتابخانه" },
  { to: "/mockup/booklet", label: "مرور" },
  { to: "/mockup/workspace", label: "اکسپلور" },
  { to: "/mockup/workspace", label: "فایل به جزوه" },
  { to: "/mockup/workspace", label: "گفتار محلی" },
  { to: "/mockup/workspace", label: "کیف پول" },
];

/** The letterhead: name at the start edge, a printed contents row, account at the end. */
export function MockupLetterhead({
  active,
  right,
}: {
  active: string;
  right?: ReactNode;
}) {
  return (
    <>
      <header className="mp-letterhead">
        <Link to="/mockup" className="mp-masthead" style={{ textDecoration: "none", color: "inherit" }}>
          <MockupMonogram />
          <span className="wordmark">گاماس</span>
          <span className="sub">جزوهٔ منبع‌دار</span>
        </Link>
        <nav className="mp-contents" aria-label="بخش‌های گاماس">
          {MOCKUP_SECTIONS.map((section) => (
            <a
              key={section.label}
              href={section.to}
              aria-current={section.label === active ? "page" : undefined}
            >
              {section.label}
            </a>
          ))}
        </nav>
        <span className="mp-spacer" />
        {right ?? (
          <>
            <span className="mp-credit-pill">
              اعتبار <b>۱٬۲۴۰</b> دقیقه
            </span>
            <span className="mp-account">
              <span className="seal">ر</span>
              ریحانه موسوی
            </span>
          </>
        )}
      </header>
      <div className="mp-rule-heavy" />
      <div className="mp-rule-thin" />
    </>
  );
}

/** The print-shop double rule under the letterhead. */
export function MockupRules() {
  return (
    <>
      <div className="mp-rule-heavy" />
      <div className="mp-rule-thin" />
    </>
  );
}
