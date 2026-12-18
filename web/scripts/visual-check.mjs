// Visual smoke check for the public site.
//
// Serves the production build with `vite preview`, opens each public route at
// desktop, tablet and phone widths, and fails when a page throws, shows a
// broken image, scrolls sideways, or loses its keyboard focus ring. Every page
// is saved to web/visual-shots/ so reviewers can see the design in the PR's
// workflow artifacts. The API is stubbed: this checks layout, not data.
//
//   npm run build && npm i --no-save playwright && npx playwright install chromium
//   node scripts/visual-check.mjs
import { spawn } from "node:child_process";
import { mkdir } from "node:fs/promises";
import { chromium } from "playwright";

const PORT = 4179;
const BASE = `http://127.0.0.1:${PORT}`;
const OUT = "visual-shots";
const ROUTES = ["/", "/en", "/features", "/pricing", "/faq", "/blog", "/login", "/register", "/transcribe", "/missing-page"];
const VIEWPORTS = [
  ["desktop", 1440, 900],
  ["tablet", 768, 1024],
  ["phone", 390, 844],
];
const STUB = { authenticated: false, user: null, csrf_token: "visual", session_expired: false, articles: [], plans: [] };

async function waitForServer() {
  for (let attempt = 0; attempt < 60; attempt++) {
    try {
      if ((await fetch(BASE)).ok) return;
    } catch {
      // not listening yet
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error("vite preview did not start");
}

const server = spawn("npx", ["vite", "preview", "--port", String(PORT), "--strictPort", "--host", "127.0.0.1"], {
  stdio: "ignore",
});
const failures = [];
try {
  await waitForServer();
  await mkdir(OUT, { recursive: true });
  const browser = await chromium.launch();
  for (const [name, width, height] of VIEWPORTS) {
    const context = await browser.newContext({ viewport: { width, height } });
    await context.route("**/api/**", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(STUB) }),
    );
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    for (const route of ROUTES) {
      errors.length = 0;
      await page.goto(BASE + route, { waitUntil: "networkidle" });
      await page.evaluate(async () => {
        for (let y = 0; y < document.body.scrollHeight; y += 600) {
          window.scrollTo(0, y);
          await new Promise((resolve) => setTimeout(resolve, 60));
        }
        window.scrollTo(0, 0);
      });
      await page.waitForTimeout(400);
      const result = await page.evaluate(() => ({
        overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
        broken: [...document.images].filter((img) => img.complete && img.naturalWidth === 0).map((img) => img.src),
      }));
      await page.keyboard.press("Tab");
      await page.keyboard.press("Tab");
      const focusVisible = await page.evaluate(() => {
        const el = document.activeElement;
        if (!el || el === document.body) return true;
        const style = getComputedStyle(el);
        return (style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0) || style.boxShadow !== "none";
      });
      const label = `${name} ${route}`;
      if (result.overflow) failures.push(`${label}: page scrolls sideways`);
      if (result.broken.length) failures.push(`${label}: broken images ${result.broken.join(", ")}`);
      if (!focusVisible) failures.push(`${label}: focused element has no visible focus ring`);
      if (errors.length) failures.push(`${label}: ${errors[0]}`);
      const file = `${OUT}/${name}${route === "/" ? "-home" : route.replaceAll("/", "-")}.png`;
      await page.screenshot({ path: file, fullPage: true });
    }
    await context.close();
  }
  await browser.close();
} finally {
  server.kill();
}

if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
console.log(`Visual check passed: ${ROUTES.length} routes x ${VIEWPORTS.length} widths.`);
