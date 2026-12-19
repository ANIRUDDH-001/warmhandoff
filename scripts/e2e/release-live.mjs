// Read-only release check of the deployed app at the seven release widths.
// Per width it loads Tonight in Delhi, Shelter intelligence, the allocation explorer (one
// simulated explore call, no operational writes), New referral and About. It fails on
// horizontal overflow, console errors, CSP violations or (at 390 and 1280) axe WCAG 2.1 AA findings.
// Usage: node release-live.mjs [frontend-url]; RELEASE_SCREENSHOTS=<dir> saves full-page screenshots.
import assert from "node:assert/strict";
import { resolve } from "node:path";
import { chromium } from "playwright";
import axe from "axe-core";

const base = (process.argv[2] ?? "https://warmhandoff.vercel.app").replace(/\/$/, "");
const shots = process.env.RELEASE_SCREENSHOTS;
const widths = [320, 375, 390, 768, 1024, 1280, 1440];
const axeWidths = new Set([390, 1280]);

const pages = [
  { name: "city", path: "/", ready: p => p.getByRole("heading", { name: "Tonight in Delhi" }).waitFor() },
  { name: "insights", path: "/insights", ready: p => p.getByRole("heading", { level: 1 }).first().waitFor() },
  {
    name: "allocation", path: "/allocation", ready: async p => {
      await p.getByRole("button", { name: "Load example" }).click();
      await p.getByRole("button", { name: "Check feasibility" }).click();
      await p.getByLabel("Allocation objective").waitFor({ timeout: 30000 });
    },
  },
  { name: "new-referral", path: "/new", ready: p => p.getByRole("heading", { level: 1 }).first().waitFor() },
  { name: "about", path: "/about", ready: p => p.getByRole("heading", { level: 1 }).first().waitFor() },
];

const browser = await chromium.launch();
const failures = [];
const timings = [];
try {
  for (const width of widths) {
    const context = await browser.newContext({ viewport: { width, height: width < 768 ? 844 : 900 } });
    await context.addInitScript(() => {
      window.__csp = [];
      document.addEventListener("securitypolicyviolation", e => window.__csp.push(`${e.violatedDirective} ${e.blockedURI}`));
    });
    const page = await context.newPage();
    const errors = [];
    page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
    page.on("pageerror", e => errors.push(String(e)));
    for (const spec of pages) {
      const label = `${spec.name} @ ${width}px`;
      try {
        const started = Date.now();
        await page.goto(base + spec.path, { waitUntil: "domcontentloaded" });
        await spec.ready(page);
        await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
        timings.push([label, Date.now() - started]);
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        assert.ok(overflow <= 0, `${label}: horizontal overflow of ${overflow}px`);
        const csp = await page.evaluate(() => window.__csp);
        assert.deepEqual(csp, [], `${label}: CSP violations`);
        if (axeWidths.has(width)) {
          await page.evaluate(axe.source);
          const violations = await page.evaluate(async () => (await axe.run({
            runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] },
          })).violations.map(v => `${v.id}: ${v.nodes.map(n => n.target).join(" ")}`));
          assert.deepEqual(violations, [], `${label}: axe`);
        }
        if (shots) await page.screenshot({ path: resolve(shots, `release-${spec.name}-${width}.png`), fullPage: true });
      } catch (e) {
        failures.push(`${label}: ${e.message.split("\n")[0]}`);
      }
    }
    if (errors.length) failures.push(`console errors @ ${width}px: ${errors.slice(0, 3).join(" | ")}`);
    await context.close();
  }
} finally {
  await browser.close();
}
const ms = timings.map(t => t[1]).sort((a, b) => a - b);
console.log(`checked ${timings.length} page loads; ready-time median ${ms[Math.floor(ms.length / 2)]} ms, max ${ms.at(-1)} ms`);
console.log("slowest:", [...timings].sort((x, y) => y[1] - x[1]).slice(0, 3).map(([l, t]) => `${l} ${t} ms`).join("; "));
if (failures.length) {
  console.log(failures.join("\n"));
  process.exit(1);
}
console.log("All pages passed at 320, 375, 390, 768, 1024, 1280 and 1440 px: no overflow, console errors or CSP violations; axe clean at 390 and 1280.");
