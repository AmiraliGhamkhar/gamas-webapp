/**
 * Web app manifest and icons: installability contract.
 *
 * These tests parse the real `public/manifest.webmanifest` and the real
 * icon files, so an asset renamed or a field dropped fails CI — not the
 * store review.
 */
import { readFileSync, existsSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const publicDir = path.resolve(__dirname, "../../public");
const manifestPath = path.join(publicDir, "manifest.webmanifest");
const indexHtml = readFileSync(path.resolve(__dirname, "../../index.html"), "utf8");

const manifest = JSON.parse(readFileSync(manifestPath, "utf8")) as Record<
  string,
  unknown
> & { icons: { src: string; sizes: string; purpose?: string }[] };

function pngSize(file: string): { width: number; height: number } {
  const bytes = readFileSync(file);
  expect(bytes.subarray(0, 8).toString("hex")).toBe("89504e470d0a1a0a");
  return {
    width: bytes.readUInt32BE(16),
    height: bytes.readUInt32BE(20),
  };
}

describe("web app manifest", () => {
  it("declares the required installability fields", () => {
    expect(manifest.name).toBeTruthy();
    expect(manifest.short_name).toBeTruthy();
    expect(manifest.description).toBeTruthy();
    expect(manifest.start_url).toBe("/");
    expect(manifest.scope).toBe("/");
    expect(["standalone", "minimal-ui", "fullscreen"]).toContain(manifest.display);
    expect(manifest.theme_color).toMatch(/^#[0-9a-f]{6}$/i);
    expect(manifest.background_color).toMatch(/^#[0-9a-f]{6}$/i);
    expect(manifest.lang).toBe("fa");
    expect(manifest.dir).toBe("rtl");
    expect(manifest.id).toBe("/");
  });

  it("keeps theme color in sync with the HTML meta tag", () => {
    const htmlMatch = /name="theme-color" content="([^"]+)"/.exec(indexHtml);
    expect(htmlMatch?.[1]).toBe(manifest.theme_color);
  });

  it("ships maskable and regular icons at 192 and 512", () => {
    expect(Array.isArray(manifest.icons)).toBe(true);
    const purposes = new Map<string, { width: number; height: number }[]>();
    for (const icon of manifest.icons) {
      const rel = icon.src.replace(/^\//, "");
      const file = path.join(publicDir, rel);
      expect(existsSync(file), `missing icon ${icon.src}`).toBe(true);
      const size = pngSize(file);
      const declared = icon.sizes.split(/\s+/)[0].split("x").map(Number);
      expect([size.width, size.height]).toEqual(declared);
      const purpose = (icon.purpose ?? "any").split(/\s+/)[0];
      const list = purposes.get(purpose) ?? [];
      list.push(size);
      purposes.set(purpose, list);
    }
    for (const required of [192, 512]) {
      expect(purposes.get("any")?.some((s) => s.width === required)).toBe(true);
      expect(purposes.get("maskable")?.some((s) => s.width === required)).toBe(true);
    }
  });

  it("resolves the scope to the root so the SPA works installed", () => {
    expect(String(manifest.scope)).toBe(String(manifest.start_url));
  });
});

describe("index.html install metadata", () => {
  it("links the manifest and icons", () => {
    expect(indexHtml).toContain('rel="manifest"');
    expect(indexHtml).toContain("/manifest.webmanifest");
    expect(indexHtml).toContain('rel="apple-touch-icon"');
    expect(indexHtml).toContain("/apple-touch-icon.png");
    expect(indexHtml).toContain('rel="icon"');
  });

  it("keeps the Persian RTL document shell and viewport-fit for safe areas", () => {
    expect(indexHtml).toContain('lang="fa"');
    expect(indexHtml).toContain('dir="rtl"');
    expect(indexHtml).toContain("viewport-fit=cover");
  });

  it("ships a description for richer install surfaces", () => {
    expect(/<meta name="description" content="[^"]{10,}"/.test(indexHtml)).toBe(true);
  });
});
