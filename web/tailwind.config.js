/**
 * Gamas tokens. Palette values are defined once as CSS variables in
 * `src/index.css`; Tailwind utilities consume those variables. Components must
 * never carry literal colours — see `src/test/design_lint.test.ts`.
 */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        bg: "rgb(var(--canvas) / <alpha-value>)",
        surface: "rgb(var(--panel) / <alpha-value>)",
        surface2: "rgb(var(--panel-2) / <alpha-value>)",
        surface3: "rgb(var(--panel-3) / <alpha-value>)",
        line: "rgb(var(--fg) / 0.08)",
        line2: "rgb(var(--fg) / 0.14)",
        text: "rgb(var(--fg) / <alpha-value>)",
        muted: "rgb(var(--muted) / <alpha-value>)",
        faint: "rgb(var(--faint) / <alpha-value>)",
        brand: "rgb(var(--accent) / <alpha-value>)",
        brandInk: "rgb(var(--on-accent) / <alpha-value>)",
        brandSoft: "rgb(var(--accent-soft) / <alpha-value>)",
        paper: "rgb(var(--paper) / <alpha-value>)",
        primary: "rgb(var(--primary) / <alpha-value>)",
        onPrimary: "rgb(var(--on-primary) / <alpha-value>)",
        primaryHover: "rgb(var(--primary-hover) / <alpha-value>)",
        paper2: "rgb(var(--paper-2) / <alpha-value>)",
        ink: "rgb(var(--paper-ink) / <alpha-value>)",
        inkMuted: "rgb(var(--paper-muted) / <alpha-value>)",
        trace: "rgb(var(--accent) / <alpha-value>)",
        marker: "rgb(var(--marker) / <alpha-value>)",
        ok: "rgb(var(--ok) / <alpha-value>)",
        okSoft: "rgb(var(--ok-soft) / <alpha-value>)",
        okInk: "rgb(var(--ok-ink) / <alpha-value>)",
        bad: "rgb(var(--bad) / <alpha-value>)",
        badSoft: "rgb(var(--bad-soft) / <alpha-value>)",
        badInk: "rgb(var(--bad-ink) / <alpha-value>)",
        banner: "rgb(var(--panel-2) / <alpha-value>)",
      },
      fontFamily: {
        sans: [
          "Vazirmatn Variable",
          "Vazirmatn",
          "Segoe UI",
          "Tahoma",
          "system-ui",
          "sans-serif",
        ],
        display: ["Lalezar", "Vazirmatn Variable", "sans-serif"],
      },
      fontSize: {
        display: ["var(--type-display)", { lineHeight: "var(--leading-display)" }],
        subheading: ["var(--type-subheading)", { lineHeight: "var(--leading-subheading)" }],
        body: ["var(--type-body)", { lineHeight: "var(--leading-body)" }],
        "display-xl": ["var(--type-display)", { lineHeight: "var(--leading-display)" }],
        "display-l": ["var(--type-display)", { lineHeight: "var(--leading-display)" }],
        "display-m": ["var(--type-subheading)", { lineHeight: "var(--leading-subheading)" }],
        title: ["var(--type-subheading)", { lineHeight: "var(--leading-subheading)" }],
      },
      borderRadius: {
        card: "20px",
        field: "12px",
        key: "14px",
        pill: "999px",
      },
      boxShadow: {
        paper: "0 18px 44px -24px rgba(0, 0, 0, 0.78), 0 4px 12px -8px rgba(0, 0, 0, 0.5)",
        lift: "0 24px 70px -28px rgba(0, 0, 0, 0.82), 0 8px 24px -14px rgba(0, 0, 0, 0.55)",
        key: "0 10px 0 rgb(var(--panel-3)), 0 18px 24px -12px rgba(0, 0, 0, 0.75)",
      },
      transitionTimingFunction: {
        smooth: "cubic-bezier(0.22, 0.61, 0.36, 1)",
      },
      keyframes: {
        rise: {
          "0%": { opacity: "0", transform: "translateY(8px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        fade: {
          "0%": { opacity: "0" },
          "100%": { opacity: "1" },
        },
        sheet: {
          "0%": { opacity: "0", transform: "translateY(28px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        ecg: {
          "0%": { strokeDashoffset: "560" },
          "100%": { strokeDashoffset: "0" },
        },
        beamDrift: {
          "0%": { transform: "translate3d(-1.5%, -1%, 0) rotate(-1deg)" },
          "100%": { transform: "translate3d(1.5%, 1%, 0) rotate(1deg)" },
        },
        paletteIn: {
          "0%": { opacity: "0", transform: "scale(0.98)" },
          "100%": { opacity: "1", transform: "scale(1)" },
        },
      },
      animation: {
        rise: "rise 0.28s cubic-bezier(0.22,0.61,0.36,1) both",
        fade: "fade 0.22s ease-out both",
        sheet: "sheet 0.26s cubic-bezier(0.22,0.61,0.36,1) both",
        ecg: "ecg 2.2s linear infinite",
        "beam-drift": "beamDrift 52s ease-in-out infinite alternate",
        "palette-in": "paletteIn 160ms ease-out both",
      },
    },
  },
  plugins: [],
};
