"use client";

import GradientASCII from "./ui/GradientASCII";

const GAMAS_RISE_PALETTE = [
  "rgb(41 41 41)",
  "rgb(255 107 53)",
  "rgb(255 179 138)",
  "rgb(247 245 242)",
];

export function AsciiArtBlocksDemo({ english = false }: { english?: boolean }) {
  return (
    <section
      className="w-full bg-bg py-16 md:py-24 px-4 sm:px-6 lg:px-8"
      aria-label={
        english
          ? "Persian Heritage of Knowledge Interactive ASCII Showcase"
          : "نمایش تعاملی جملهٔ دانش در ثریا"
      }
      dir={english ? "ltr" : "rtl"}
    >
      <div className="mx-auto max-w-6xl">
        <div className="gamas-ascii-stage">
          <div className="absolute inset-0">
            <GradientASCII
              colors={GAMAS_RISE_PALETTE}
              shape="rise"
              characters=" =+xX0S8#@"
              cellSize={18}
              density={0.82}
              glyphOpacity={0.85}
              gradientOpacity={0.88}
              glow={0.25}
              flicker={0.2}
              softness={0.55}
              scale={1}
              flow={0.5}
              speed={1}
              grain={0.08}
              mouseInteraction
              scrambleRadius={0.1}
              clickEffect="wave"
              intro
            />
          </div>

          <div
            className="gamas-ascii-scrim pointer-events-none relative z-10 flex min-h-[360px] sm:min-h-[440px] lg:min-h-[520px] flex-col items-center justify-center px-6 py-12 sm:px-12 text-center"
          >
            <blockquote className="max-w-5xl">
              <p
                dir="rtl"
                className="gamas-ascii-quote font-display text-3xl sm:text-4xl lg:text-5xl leading-[1.4] sm:leading-[1.35] tracking-normal"
              >
                «دانش اگر در{" "}
                <span className="gamas-ascii-quote-accent">ثریا</span>{" "}
                باشد،
                <br className="hidden sm:inline" />{" "}
                مردمی از سرزمین پارس به آن دست خواهند یافت»
              </p>

              {english && (
                <p
                  dir="ltr"
                  className="mt-5 max-w-2xl mx-auto text-sm sm:text-base font-medium leading-relaxed text-text/90"
                >
                  “Even if knowledge were in the Pleiades, people from the land of Persia would reach it.”
                </p>
              )}
            </blockquote>

            <div className="mt-8 inline-flex items-center gap-2 rounded-full border border-line2 bg-bg/95 px-4 py-1.5 text-xs font-medium text-text/90">
              <span className="gamas-ascii-hint-dot shrink-0" aria-hidden="true" />
              <span>
                {english
                  ? "Move cursor or click to ripple the ASCII field"
                  : "ماوس را حرکت دهید یا کلیک کنید تا میدان اسکی موج بزند"}
              </span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

export default AsciiArtBlocksDemo;
