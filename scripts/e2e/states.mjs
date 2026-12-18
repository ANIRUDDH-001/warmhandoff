// Error and recovery states on a deployed site: /city down then Retry, approximate-location label,
// "Search again" after every option declines, offline banner on an open referral.
import { chromium } from "playwright";
const base = process.argv[2];
const out = process.argv[3];
const b = await chromium.launch();
const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
const page = await ctx.newPage();
const log = (m) => console.log(m);
page.on("pageerror", (e) => log("PAGE ERROR " + e.message));

// 1. /city fails on first load, then recovers with Retry
let failCity = true;
await page.route(/execute-api.*\/city/, (r) => (failCity ? r.abort() : r.continue()));
await page.goto(base + "/");
await page.getByRole("button", { name: /try again|retry/i }).first().waitFor({ timeout: 20000 });
log("1. /city down: error state shown = true");
failCity = false;
await page.getByRole("button", { name: /try again|retry/i }).first().click();
await page.locator("text=/shelters reported/").first().waitFor({ timeout: 20000 });
log("1. retry after recovery: city loaded = true");
await page.unroute(/execute-api.*\/city/);

// 2. approximate-location label on options (AIIMS pickup)
await page.goto(base + "/new");
await page.getByRole("radio", { name: "Man", exact: true }).first().click();
await page.getByRole("button", { name: "AIIMS" }).click();
await page.getByLabel("Confirm approximate pickup area").check();
await page.locator("button.btn-primary:visible", { hasText: "Find shelters" }).first().click();
await page.waitForURL(/\/options/);
await page.waitForTimeout(1000);
const approxCount = await page.locator("text=/location approximate/i").count();
log(`2. options for AIIMS: "location approximate" labels = ${approxCount}`);

// 3. Search again after the last option
await page.locator("button.btn-primary:visible", { hasText: /Request a place|to confirm/ }).first().click();
await page.waitForURL(/\/referrals\/ref_/);
const refUrl = page.url();
for (let i = 0; i < 6; i++) {
  await page.goto(base + "/caretaker");
  const card = page.locator(".ct-card").first();
  await card.waitFor({ timeout: 15000 });
  await card.getByRole("button", { name: "Full tonight" }).click();
  await page.waitForTimeout(1500);
  await page.goto(refUrl);
  const next = page.locator("button", { hasText: /^Try option/ });
  const again = page.getByRole("button", { name: "Search again" });
  await Promise.race([next.waitFor({ timeout: 15000 }), again.waitFor({ timeout: 15000 })]).catch(() => {});
  if (await again.count()) {
    log(`3. after ${i + 1} declines: "No more options" + Search again shown = true`);
    await page.screenshot({ path: `${out}/search-again.png` });
    await again.click();
    await page.waitForURL(/\/new/);
    log("3. Search again goes to /new = true");
    break;
  }
  const confirm = page.locator(".confirmbox input[type=checkbox]");
  if (await confirm.count()) await confirm.check();
  await next.click();
  await page.waitForTimeout(1500);
}

// 4. offline banner while a referral is open
await page.goto(refUrl);
await page.waitForTimeout(2000);
await page.route(/execute-api.*\/referrals\//, (r) => r.abort());
await page.locator("text=/Can't reach the server/").waitFor({ timeout: 30000 });
log("4. API unreachable on open referral: offline banner shown = true");
await page.screenshot({ path: `${out}/offline.png` });
await page.unroute(/execute-api.*\/referrals\//);
await page.locator("text=/Can't reach the server/").waitFor({ state: "detached", timeout: 30000 });
log("4. connection back: banner cleared = true");
await b.close();
