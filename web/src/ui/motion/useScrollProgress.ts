import { useEffect } from "react";

const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";

function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return true;
  }
  return window.matchMedia(REDUCED_MOTION_QUERY).matches;
}

function clamp01(v: number): number {
  return v < 0 ? 0 : v > 1 ? 1 : v;
}

/**
 * Lightweight, rAF-throttled scroll-linked progress engine.
 * Batches all DOM reads before writes (zero layout thrashing) and writes
 * normalized 0..1 CSS custom properties (--scroll-page and per-section --sp).
 */
export function useScrollProgress(scopeKey: string): void {
  useEffect(() => {
    if (typeof window === "undefined" || typeof document === "undefined") return;

    const root = document.documentElement;
    const sections = Array.from(
      document.querySelectorAll<HTMLElement>("[data-scroll-section]"),
    );

    if (prefersReducedMotion()) {
      root.style.setProperty("--scroll-page", "0");
      for (const sec of sections) {
        sec.style.setProperty("--sp", "0.5");
      }
      return;
    }

    let rafId = 0;

    const update = () => {
      rafId = 0;

      // 1. Batch all DOM reads first
      const scrollY = window.scrollY || window.pageYOffset || 0;
      const vh = window.innerHeight || 900;
      const maxScroll = Math.max(1, document.documentElement.scrollHeight - vh);
      const pageProgress = clamp01(scrollY / maxScroll);

      const sectionValues = sections.map((sec) => {
        const rect = sec.getBoundingClientRect();
        const mode = sec.dataset.scrollSection;
        if (mode === "hero") {
          // 0 at top of page, 1 as hero exits the viewport
          return clamp01(-rect.top / Math.max(1, rect.height * 0.85));
        }
        // 0 as section top enters viewport bottom, 1 as section center passes upper third
        const total = vh + rect.height * 0.5;
        return clamp01((vh - rect.top) / Math.max(1, total));
      });

      // 2. Batch all CSS variable writes
      root.style.setProperty("--scroll-page", pageProgress.toFixed(4));
      for (let i = 0; i < sections.length; i++) {
        sections[i].style.setProperty("--sp", sectionValues[i].toFixed(4));
      }
    };

    const schedule = () => {
      if (rafId === 0) {
        rafId = window.requestAnimationFrame(update);
      }
    };

    update();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule, { passive: true });

    return () => {
      if (rafId !== 0) window.cancelAnimationFrame(rafId);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, [scopeKey]);
}
