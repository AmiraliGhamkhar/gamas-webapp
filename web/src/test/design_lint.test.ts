import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Guardrails for the shared Gamas brand. The named register classes in
 * index.css are the only legal way to request the heavyweight visual effects.
 */

const SRC = join(process.cwd(), "src");
const INDEX_CSS = join(SRC, "index.css");

function collectTsxFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === "test" || entry === "assets") continue;
      out.push(...collectTsxFiles(full));
    } else if (entry.endsWith(".tsx")) {
      out.push(full);
    }
  }
  return out.sort();
}

const HEX_LITERAL = /#[0-9A-Fa-f]{3,8}\b/;
const BANNED_EFFECTS = [/backdrop-blur/, /bg-gradient/, /drop-shadow-glow/];
const REGISTER_CLASSES = ["glass", "beams", "key", "hero-glow"];
const MARKER_TOKEN = /\b(?:marker-underline|(?:bg|text|border|ring|decoration)-marker)(?:\/\d+)?\b/g;

const files = collectTsxFiles(SRC);
const label = (file: string) => file.replace(SRC, "src");

describe("anti-slop design lint", () => {
  it("lints every component file", () => {
    expect(files.length).toBeGreaterThan(5);
    expect(files.map(label)).toContain("src/App.tsx");
    expect(files.map(label)).toContain("src/ui/primitives.tsx");
  });

  it("components carry no raw colour literal", () => {
    const violations = files
      .filter((file) => HEX_LITERAL.test(readFileSync(file, "utf8")))
      .map(label);
    expect(violations).toEqual([]);
  });

  it("heavy visual effects are used only through named CSS registers", () => {
    const violations: string[] = [];
    for (const file of files) {
      const source = readFileSync(file, "utf8");
      if (BANNED_EFFECTS.some((pattern) => pattern.test(source))) {
        violations.push(label(file));
      }
    }
    expect(violations).toEqual([]);

    const css = readFileSync(INDEX_CSS, "utf8");
    for (const register of REGISTER_CLASSES) {
      expect(css, `missing .${register} register in src/index.css`).toMatch(
        new RegExp(`\\.${register}(?:\\s|\\{|:)`),
      );
    }
  });

  it("uses the marker token no more than once per page component", () => {
    const violations: string[] = [];
    for (const file of files) {
      const source = readFileSync(file, "utf8");
      const usages = source.match(MARKER_TOKEN) ?? [];
      if (usages.length > 1) {
        violations.push(`${label(file)} (${usages.length})`);
      }
    }
    expect(violations).toEqual([]);
  });
});
