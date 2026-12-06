/**
 * Responsive and safe-area contracts. jsdom has no layout engine, so these
 * tests pin the CSS/HTML contracts that make the UI hold together on phones,
 * landscape screens and notched devices — the same static-lint style the
 * repo uses for the design system (see design_lint.test.ts).
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const root = path.resolve(__dirname, "../..");
const read = (rel: string) => readFileSync(path.join(root, rel), "utf8");

const indexHtml = read("index.html");
const indexCss = read("src/index.css");
const websiteCss = read("src/styles/website.css");
const pwaCss = read("src/pwa/pwa.css");
const manifest = JSON.parse(read("public/manifest.webmanifest")) as {
  orientation?: string;
};

describe("mobile viewport and notches", () => {
  it("allows content under the notch with viewport-fit=cover", () => {
    expect(indexHtml).toContain("viewport-fit=cover");
  });

  it("declares a safe-area bottom token for the authenticated shell", () => {
    expect(indexCss).toContain("env(safe-area-inset-bottom");
  });

  it("keeps the PWA chrome clear of notches and the home indicator", () => {
    expect(pwaCss).toContain("env(safe-area-inset-bottom");
    expect(pwaCss).toContain("env(safe-area-inset-top");
  });

  it("gives PWA chrome touch targets of at least 44px", () => {
    expect(pwaCss).toMatch(/min-height:\s*44px/);
    expect(pwaCss).toMatch(/min-width:\s*44px/);
  });

  it("allows either orientation (no install-time lock)", () => {
    expect(manifest.orientation).toBe("any");
  });
});

describe("responsive breakpoints and reading comfort", () => {
  it("collapses the public site at tablet and phone widths", () => {
    expect(websiteCss).toContain("max-width: 900px");
    expect(websiteCss).toContain("max-width: 560px");
  });

  it("wraps long Persian lines instead of overflowing", () => {
    // Long article bodies and RTL paragraphs must wrap, not clip.
    expect(websiteCss).toMatch(/overflow-wrap|word-break/);
  });

  it("keeps visible keyboard focus on interactive elements", () => {
    expect(indexCss).toContain(":focus-visible");
  });

  it("respects reduced-motion preferences", () => {
    expect(indexCss).toContain("prefers-reduced-motion");
    expect(pwaCss).toContain("prefers-reduced-motion");
  });
});
