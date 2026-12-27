/**
 * Capture the redesign mockup at shipped sizes for the finish review.
 *
 * The sandbox has no system browser, so the Chromium build comes from the
 * npm-packaged `@sparticuz/chromium` (binary and its shared libraries are
 * inside the package tarball). Usage:
 *
 *   node scripts/capture-mockup.mjs
 */
import { mkdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import Chromium, { inflate } from "@sparticuz/chromium";
import { chromium } from "playwright-core";

const BASE = process.env.MOCKUP_BASE ?? "http://127.0.0.1:5173";
const OUT = new URL("../../.impeccable/review", import.meta.url).pathname;

const SHOTS = [
  { name: "desktop", path: "/mockup/workspace", width: 1440, height: 900 },
  { name: "mobile", path: "/mockup/workspace", width: 390, height: 844 },
  { name: "desktop-landing", path: "/mockup", width: 1440, height: 900 },
  { name: "mobile-landing", path: "/mockup", width: 390, height: 844 },
  { name: "desktop-booklet", path: "/mockup/booklet", width: 1440, height: 900 },
  { name: "mobile-booklet", path: "/mockup/booklet", width: 390, height: 844 },
];

await mkdir(OUT, { recursive: true });

// The package only unpacks its bundled shared libraries on Amazon Linux, so
// do it by hand here: this sandbox has no system Chromium libraries.
const binPath = join(process.cwd(), "node_modules/@sparticuz/chromium/bin");
await inflate(join(binPath, "al2023.tar.br"));
process.env.LD_LIBRARY_PATH = [
  join(tmpdir(), "al2023", "lib"),
  process.env.LD_LIBRARY_PATH,
]
  .filter(Boolean)
  .join(":");

const executablePath = await Chromium.executablePath();
const browser = await chromium.launch({
  executablePath,
  args: [...Chromium.args, "--font-render-hinting=none", "--lang=fa-IR"],
});

const problems = [];
for (const shot of SHOTS) {
  const page = await browser.newPage({
    viewport: { width: shot.width, height: shot.height },
    deviceScaleFactor: 1,
  });
  const errors = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("pageerror", (error) => errors.push(String(error)));

  await page.goto(`${BASE}${shot.path}`, { waitUntil: "networkidle", timeout: 45000 });
  await page.waitForTimeout(900);

  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  if (overflow > 1) problems.push(`${shot.path}@${shot.width} scrolls sideways by ${overflow}px`);
  if (errors.length) problems.push(`${shot.path}@${shot.width} console: ${errors.join(" | ")}`);

  await page.screenshot({ path: `${OUT}/${shot.name}.png`, fullPage: false });
  console.log(`captured ${shot.name}.png`);
  await page.close();
}

await browser.close();

if (problems.length) {
  console.error("PROBLEMS:\n" + problems.join("\n"));
  process.exit(2);
}
console.log("clean");
