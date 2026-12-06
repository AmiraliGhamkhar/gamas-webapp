/**
 * Build-time PWA guarantees: the dist validator, the build-id hash and the
 * service worker stamp — exercised against temporary fixture directories.
 */
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import {
  SW_PLACEHOLDER,
  collectDistEntries,
  computeBuildId,
  stampDist,
  stampServiceWorker,
  validateManifest,
} from "../../scripts/build-sw.mjs";

const repoPublic = path.resolve(__dirname, "../../public");
const tmpDirs: string[] = [];

afterEach(() => {
  while (tmpDirs.length) rmSync(tmpDirs.pop()!, { recursive: true, force: true });
});

function makeTmp(): string {
  const dir = mkdtempSync(path.join(os.tmpdir(), "gamas-dist-"));
  tmpDirs.push(dir);
  return dir;
}

const validManifest = {
  name: "گاماس",
  short_name: "گاماس",
  start_url: "/",
  scope: "/",
  display: "standalone",
  theme_color: "#FBF8F1",
  background_color: "#FBF8F1",
  icons: [
    { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
    { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
    { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
  ],
};

describe("stampServiceWorker", () => {
  it("replaces exactly one placeholder with the version", () => {
    const source = `const SW_VERSION = "${SW_PLACEHOLDER}";`;
    const stamped = stampServiceWorker(source, "0123456789abcdef");
    expect(stamped).toBe('const SW_VERSION = "0123456789abcdef";');
  });

  it("rejects malformed versions and missing placeholders", () => {
    expect(() => stampServiceWorker(`const v = "${SW_PLACEHOLDER}";`, "nope!")).toThrow();
    expect(() => stampServiceWorker("const v = 1;", "0123456789abcdef")).toThrow();
    expect(() =>
      stampServiceWorker(`${SW_PLACEHOLDER} ${SW_PLACEHOLDER}`, "0123456789abcdef"),
    ).toThrow();
  });
});

describe("computeBuildId", () => {
  it("is deterministic, content-sensitive and ignores sw.js", async () => {
    const entries = [
      { path: "index.html" },
      { path: "assets/index-abc12345.js" },
      { path: "sw.js" },
    ];
    const base = new Map([
      ["index.html", Buffer.from("<html>v1</html>")],
      ["assets/index-abc12345.js", Buffer.from("console.log(1)")],
      ["sw.js", Buffer.from("placeholder-v1")],
    ]);
    const idA = computeBuildId(entries, base);
    const idB = computeBuildId(entries, base);
    expect(idA).toBe(idB);

    const changedSw = new Map(base);
    changedSw.set("sw.js", Buffer.from("placeholder-v2"));
    expect(computeBuildId(entries, changedSw)).toBe(idA);

    const changedAsset = new Map(base);
    changedAsset.set("assets/index-abc12345.js", Buffer.from("console.log(2)"));
    expect(computeBuildId(entries, changedAsset)).not.toBe(idA);
  });
});

describe("validateManifest", () => {
  it("accepts the repository manifest", () => {
    const manifest = JSON.parse(
      readFileSync(path.join(repoPublic, "manifest.webmanifest"), "utf8"),
    );
    expect(() => validateManifest(manifest, repoPublic)).not.toThrow();
  });

  it("rejects installs that would be refused by browsers", () => {
    expect(() => validateManifest({ ...validManifest, name: "" }, repoPublic)).toThrow(/name/);
    expect(() =>
      validateManifest({ ...validManifest, display: "browser" }, repoPublic),
    ).toThrow(/display/);
    expect(() =>
      validateManifest({ ...validManifest, icons: validManifest.icons.slice(0, 1) }, repoPublic),
    ).toThrow(/512x512/);
    expect(() =>
      validateManifest(
        {
          ...validManifest,
          icons: validManifest.icons.filter((i) => !i.purpose),
        },
        repoPublic,
      ),
    ).toThrow(/maskable/);
  });
});

describe("stampDist", () => {
  function writeFixtureDist(dir: string, manifest = validManifest) {
    mkdirSync(path.join(dir, "icons"), { recursive: true });
    writeFileSync(path.join(dir, "index.html"), "<html>fixture</html>");
    writeFileSync(path.join(dir, "offline.html"), "<html>offline</html>");
    writeFileSync(path.join(dir, "manifest.webmanifest"), JSON.stringify(manifest));
    writeFileSync(path.join(dir, "sw.js"), `const SW_VERSION = "${SW_PLACEHOLDER}";\n`);
    for (const icon of manifest.icons) {
      const rel = icon.src.replace(/^\//, "");
      const file = path.join(dir, rel);
      mkdirSync(path.dirname(file), { recursive: true });
      writeFileSync(file, Buffer.from(`fake-png-${icon.src}`));
    }
  }

  it("stamps dist/sw.js with a content-derived version", async () => {
    const dir = makeTmp();
    writeFixtureDist(dir);
    const version = await stampDist(dir);
    expect(version).toMatch(/^[a-f0-9]{16}$/);
    const stamped = readFileSync(path.join(dir, "sw.js"), "utf8");
    expect(stamped).toContain(version);
    expect(stamped).not.toContain(SW_PLACEHOLDER);
  });

  it("fails the build when a required file is missing", async () => {
    const dir = makeTmp();
    writeFixtureDist(dir);
    rmSync(path.join(dir, "offline.html"));
    await expect(stampDist(dir)).rejects.toThrow(/offline\.html/);
  });

  it("fails the build when an icon referenced by the manifest is missing", async () => {
    const dir = makeTmp();
    writeFixtureDist(dir);
    rmSync(path.join(dir, "icons", "icon-512.png"));
    await expect(stampDist(dir)).rejects.toThrow(/icon-512/);
  });
});

describe("collectDistEntries", () => {
  it("lists files recursively with POSIX separators, sorted", async () => {
    const dir = makeTmp();
    mkdirSync(path.join(dir, "assets"), { recursive: true });
    writeFileSync(path.join(dir, "b.js"), "b");
    writeFileSync(path.join(dir, "assets", "a.js"), "a");
    const entries = await collectDistEntries(dir);
    expect(entries.map((e) => e.path)).toEqual(["assets/a.js", "b.js"]);
  });
});
