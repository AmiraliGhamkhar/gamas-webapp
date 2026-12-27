import { useState } from "react";
import DotGrid from "./reactbits/DotGrid";

/**
 * The homepage study grid. A React Bits DotGrid (WebGL) sits behind the hero
 * when the browser can run it and the visitor has not asked for less motion;
 * otherwise a static CSS dot ruling stands in. Colours come from the design
 * tokens in index.css, converted to hex at runtime, so no colour literal lives
 * in this file.
 */

type DotColors = { base: string; active: string };

/** "26 14 8" (RGB channels from a token) to a hex string, or null if malformed. */
export function channelsToHex(channels: string): string | null {
  const parts = channels.trim().split(/\s+/).map(Number);
  if (parts.length !== 3 || parts.some((n) => !Number.isInteger(n) || n < 0 || n > 255)) {
    return null;
  }
  return `#${parts.map((n) => n.toString(16).padStart(2, "0")).join("")}`;
}

function canRunDotGrid(): boolean {
  if (typeof window === "undefined") return false;
  if (!("IntersectionObserver" in window) || !("ResizeObserver" in window)) return false;
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return false;
  try {
    const probe = document.createElement("canvas");
    return Boolean(probe.getContext("webgl2"));
  } catch {
    return false;
  }
}

function readDotColors(): DotColors | null {
  const styles = getComputedStyle(document.documentElement);
  const base = channelsToHex(styles.getPropertyValue("--faint"));
  const active = channelsToHex(styles.getPropertyValue("--accent"));
  return base && active ? { base, active } : null;
}

export function HeroField() {
  const [colors] = useState<DotColors | null>(() => {
    if (!canRunDotGrid()) return null;
    return readDotColors();
  });

  return (
    <div className="hero-field" aria-hidden="true">
      {colors ? (
        <DotGrid
          className="hero-dotgrid"
          dotSize={4}
          gap={22}
          baseColor={colors.base}
          activeColor={colors.active}
          proximity={120}
          shockRadius={260}
          shockStrength={3}
          opacity={0.5}
        />
      ) : (
        <span className="hero-dot-fallback" />
      )}
    </div>
  );
}
