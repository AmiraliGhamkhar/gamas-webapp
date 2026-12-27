// capture.mjs — frame inspection driver for the mockup (adapted from the
// 3dviz-pro-max capture contract: window.__sceneReady / window.__viewer /
// window.__booklet). Uses playwright-core with @sparticuz/chromium because the
// sandbox has no system browser and python-playwright is unavailable
// (deviation recorded in docs/VALIDATION.md).
// Waits poll the scene's own state (window.__booklet.state) instead of fixed
// sleeps, so capture is deterministic even when frames render slowly.
import { chromium as pw } from "playwright-core";
import chromium from "@sparticuz/chromium";
import { mkdirSync } from "node:fs";

const BASE = process.env.BASE_URL || "http://localhost:5199";
const OUT = process.env.OUT || "captures";
mkdirSync(OUT, { recursive: true });

const exe = await chromium.executablePath();
const browser = await pw.launch({ executablePath: exe, args: chromium.args, headless: true });

const routes = [
  { path: "/", name: "home", scene: true },
  { path: "/app", name: "app-dashboard" },
  { path: "/app/library", name: "app-library" },
  { path: "/app/review", name: "app-review" },
];

async function waitScene(page, predicate, timeout = 40000) {
  try {
    await page.waitForFunction(`window.__sceneReady === true`, { timeout: 15000 });
    await page.waitForFunction(predicate, { timeout, polling: 250 });
    return true;
  } catch {
    console.warn("scene condition not reached on", page.url());
    return false;
  }
}

async function shoot(viewport, suffix) {
  const ctx = await browser.newContext({ viewport, reducedMotion: "no-preference", deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  for (const r of routes) {
    await page.goto(BASE + r.path, { waitUntil: "networkidle" });
    if (r.scene) {
      // hero state: cover opened and at least one page flipped across
      await waitScene(page, "window.__booklet && window.__booklet.state.opened && window.__booklet.state.left >= 2");
      await page.waitForTimeout(800);
    } else {
      await page.waitForTimeout(700);
    }
    await page.screenshot({ path: `${OUT}/${r.name}-${suffix}.png`, fullPage: true });
    console.log("captured", r.name, suffix);
  }
  // hero inspection views from the skill's checklist (small viewport: the
  // software renderer runs ~8x slower, keep per-frame cost down)
  const sctx = await browser.newContext({ viewport: { width: 980, height: 700 }, reducedMotion: "no-preference", deviceScaleFactor: 1 });
  const spage = await sctx.newPage();
  await spage.goto(BASE + "/", { waitUntil: "networkidle" });
  await waitScene(spage, "window.__booklet && window.__booklet.state.opened");
  await spage.evaluate(() => window.__viewer.setView("closeup", true));
  await spage.waitForTimeout(1200);
  await spage.evaluate(() => window.__booklet.flip());
  await spage.waitForTimeout(1400); // mid-flip frame
  await spage.screenshot({ path: `${OUT}/scene-closeup-${suffix}.png`, fullPage: false });
  await spage.evaluate(() => window.__viewer.setView("top", true));
  await spage.waitForTimeout(1500);
  await spage.screenshot({ path: `${OUT}/scene-top-${suffix}.png`, fullPage: false });
  console.log("captured scene views", suffix);
  await ctx.close();
  await sctx.close();
}

await shoot({ width: 1440, height: 1000 }, "desktop");
await shoot({ width: 390, height: 844 }, "mobile");

await browser.close();
console.log("DONE");
