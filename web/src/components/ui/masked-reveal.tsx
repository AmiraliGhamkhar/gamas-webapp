"use client";

import { motion, useInView } from "motion/react";
import { useRef, useSyncExternalStore, type ReactNode } from "react";

export type MaskedRevealProps = {
  /** One string or rich inline node per line of the heading. */
  lines: (string | ReactNode)[];
  /** Optional plain-text label for screen readers when `lines` contains JSX nodes. */
  srText?: string;
  /** Optional id for the rendered element (e.g. aria-labelledby targets). */
  id?: string;
  /** The heading or text element to render. */
  as?: "h1" | "h2" | "h3" | "h4" | "p";
  /** Seconds before the first line starts. */
  delay?: number;
  /** Seconds between one line and the next. */
  stagger?: number;
  /** Seconds for each line to slide up. */
  duration?: number;
  /** Play only the first time the heading enters the viewport. */
  once?: boolean;
  /** Draw an accent line under the last line once it has landed. */
  underline?: boolean;
  underlineColor?: string;
  className?: string;
};

const EASE = [0.16, 1, 0.3, 1] as const;

const REDUCED = "(prefers-reduced-motion: reduce)";

/** Reduced motion preference. The server and the first client render both say false, so hydration always matches. */
function useStill() {
  return useSyncExternalStore(
    (notify) => {
      if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
        return () => {};
      }
      const query = window.matchMedia(REDUCED);
      query.addEventListener("change", notify);
      return () => query.removeEventListener("change", notify);
    },
    () =>
      typeof window !== "undefined" && typeof window.matchMedia === "function"
        ? window.matchMedia(REDUCED).matches
        : false,
    () => false,
  );
}

function MaskedRevealObserved({
  lines,
  srText,
  id,
  as: Tag = "h2",
  delay = 0,
  stagger = 0.12,
  duration = 0.9,
  once = true,
  underline = true,
  underlineColor = "rgb(var(--accent))",
  className = "",
}: MaskedRevealProps) {
  const ref = useRef<HTMLSpanElement>(null);
  const inView = useInView(ref, { once, amount: 0.35 });
  const reduce = useStill();
  const show = reduce || inView;
  const last = lines.length - 1;
  const accessibleText =
    srText ??
    lines
      .map((line) => (typeof line === "string" ? line : ""))
      .filter(Boolean)
      .join(" ");

  return (
    <Tag id={id} className={className}>
      {accessibleText ? <span className="sr-only">{accessibleText}</span> : null}
      <span ref={ref} aria-hidden="true" className="block">
        {lines.map((line, i) => (
          // The padding gives descenders and the underline room inside the mask.
          <span key={i} className="-mb-[0.16em] block overflow-hidden pb-[0.16em]">
            <motion.span
              className="relative inline-block"
              initial={reduce ? false : { y: "115%" }}
              animate={{ y: show ? "0%" : "115%" }}
              transition={
                reduce
                  ? { duration: 0 }
                  : {
                      duration: show ? duration : 0.3,
                      delay: show ? delay + i * stagger : 0,
                      ease: EASE,
                    }
              }
            >
              {line}
              {underline && i === last ? (
                <motion.span
                  className="absolute inset-x-0 top-full h-[0.07em] min-h-[2px] w-full ltr:origin-left rtl:origin-right rounded-full"
                  style={{ backgroundColor: underlineColor }}
                  initial={reduce ? false : { scaleX: 0 }}
                  animate={{ scaleX: show ? 1 : 0 }}
                  transition={
                    reduce
                      ? { duration: 0 }
                      : {
                          duration: show ? 0.7 : 0.2,
                          delay: show ? delay + last * stagger + duration * 0.75 : 0,
                          ease: EASE,
                        }
                  }
                />
              ) : null}
            </motion.span>
          </span>
        ))}
      </span>
    </Tag>
  );
}

/** A multi-line heading whose lines slide up from behind a mask, one after another, as it enters the viewport. */
export function MaskedReveal(props: MaskedRevealProps) {
  if (typeof IntersectionObserver === "undefined") {
    const {
      lines,
      srText,
      id,
      as: Tag = "h2",
      underline = true,
      underlineColor = "rgb(var(--accent))",
      className = "",
    } = props;
    const last = lines.length - 1;
    const accessibleText =
      srText ??
      lines
        .map((line) => (typeof line === "string" ? line : ""))
        .filter(Boolean)
        .join(" ");

    return (
      <Tag id={id} className={className}>
        {accessibleText ? <span className="sr-only">{accessibleText}</span> : null}
        <span aria-hidden="true" className="block">
          {lines.map((line, i) => (
            <span key={i} className="-mb-[0.16em] block overflow-hidden pb-[0.16em]">
              <span className="relative inline-block">
                {line}
                {underline && i === last ? (
                  <span
                    className="absolute inset-x-0 top-full h-[0.07em] min-h-[2px] w-full rounded-full"
                    style={{ backgroundColor: underlineColor }}
                  />
                ) : null}
              </span>
            </span>
          ))}
        </span>
      </Tag>
    );
  }

  return <MaskedRevealObserved {...props} />;
}

export default MaskedReveal;
