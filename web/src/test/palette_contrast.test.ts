import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Guardrails for the light paper palette (see DESIGN.md, "Tokens"). Reads the
 * token values straight from src/index.css so a palette change that breaks
 * readability fails here instead of on a user's screen.
 */

const SRC = join(process.cwd(), "src");
const css = readFileSync(join(SRC, "index.css"), "utf8");

function token(name: string): [number, number, number] {
  const match = css.match(new RegExp(`--${name}:\\s*(\\d+)\\s+(\\d+)\\s+(\\d+);`));
  if (!match) throw new Error(`token --${name} not found in src/index.css`);
  return [Number(match[1]), Number(match[2]), Number(match[3])];
}

function luminance([r, g, b]: [number, number, number]): number {
  const channel = (value: number) => {
    const c = value / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

function contrast(a: string, b: string): number {
  const la = luminance(token(a));
  const lb = luminance(token(b));
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

const SURFACES = ["canvas", "panel", "panel-2", "panel-3"];

function collect(dir: string, ext: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === "test" || entry === "assets") continue;
      out.push(...collect(full, ext));
    } else if (entry.endsWith(ext)) {
      out.push(full);
    }
  }
  return out;
}

describe("obsidian dark palette", () => {
  it.each(["fg", "muted", "faint"])("text token %s reads at 4.5:1 or more on every surface", (text) => {
    for (const surface of SURFACES) {
      expect(contrast(text, surface), `${text} on ${surface}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("accent links read at 4.5:1 on canvas, panel and the soft accent state", () => {
    for (const surface of ["canvas", "panel", "accent-soft"]) {
      expect(contrast("accent", surface), `accent on ${surface}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("button pairs read at 4.5:1", () => {
    expect(contrast("on-primary", "primary")).toBeGreaterThanOrEqual(4.5);
    expect(contrast("on-accent", "accent")).toBeGreaterThanOrEqual(4.5);
  });

  it("the bright orange is decorative only and never colours text", () => {
    expect(contrast("accent-bright", "canvas")).toBeGreaterThanOrEqual(4.5);
    const violations: string[] = [];
    for (const file of [...collect(SRC, ".css"), ...collect(SRC, ".tsx")]) {
      const source = readFileSync(file, "utf8");
      if (/(?:^|[;{\s])color:\s*rgb\(var\(--accent-bright\)/m.test(source) || /\btext-accentBright\b/.test(source) || /color:\s*#ff5b14/i.test(source)) {
        violations.push(file.replace(SRC, "src"));
      }
    }
    expect(violations).toEqual([]);
  });
});
