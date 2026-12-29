import { useEffect } from "react";

const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";

function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return true;
  }
  return window.matchMedia(REDUCED_MOTION_QUERY).matches;
}

/**
 * Progressive-enhancement viewport reveal engine using a single IntersectionObserver
 * plus a self-removing scroll sweep so fast trackpad jumps or anchor links never leave
 * elements stuck hidden above the viewport.
 */
export function useRevealObserver(scopeKey: string): void {
  useEffect(() => {
    if (typeof document === "undefined") return;

    const root = document.documentElement;
    const targets = Array.from(
      document.querySelectorAll<HTMLElement>("[data-reveal], [data-reveal-group]"),
    );

    if (targets.length === 0) return;

    const revealAll = () => {
      root.removeAttribute("data-reveal-ready");
      for (const el of targets) {
        el.setAttribute("data-revealed", "true");
      }
    };

    if (prefersReducedMotion() || typeof IntersectionObserver === "undefined") {
      revealAll();
      return;
    }

    root.setAttribute("data-reveal-ready", "true");

    const pending = new Set<HTMLElement>();

    const markRevealed = (el: HTMLElement, observer?: IntersectionObserver) => {
      el.setAttribute("data-revealed", "true");
      pending.delete(el);
      observer?.unobserve(el);
    };

    const vh = window.innerHeight || 900;
    for (const el of targets) {
      const rect = el.getBoundingClientRect();
      if (rect.top < vh * 0.94) {
        el.setAttribute("data-revealed", "true");
      } else {
        el.removeAttribute("data-revealed");
        pending.add(el);
      }
    }

    if (pending.size === 0) return;

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting || entry.boundingClientRect.top < window.innerHeight) {
            markRevealed(entry.target as HTMLElement, observer);
          }
        }
        if (pending.size === 0) {
          window.removeEventListener("scroll", sweepOnScroll);
        }
      },
      {
        threshold: 0.08,
        rootMargin: "0px 0px -24px 0px",
      },
    );

    let rafId = 0;
    const sweepOnScroll = () => {
      if (rafId !== 0 || pending.size === 0) return;
      rafId = window.requestAnimationFrame(() => {
        rafId = 0;
        const limit = (window.innerHeight || 900) * 0.96;
        for (const el of Array.from(pending)) {
          if (el.getBoundingClientRect().top < limit) {
            markRevealed(el, observer);
          }
        }
        if (pending.size === 0) {
          window.removeEventListener("scroll", sweepOnScroll);
        }
      });
    };

    for (const el of pending) {
      observer.observe(el);
    }

    window.addEventListener("scroll", sweepOnScroll, { passive: true });

    return () => {
      if (rafId !== 0) window.cancelAnimationFrame(rafId);
      window.removeEventListener("scroll", sweepOnScroll);
      observer.disconnect();
    };
  }, [scopeKey]);
}
