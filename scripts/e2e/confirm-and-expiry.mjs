// Mobile: Request without the group-confirmation tick sends nothing, scrolls to the box and explains.
// Decision expiry: bogus decision_id -> Search again; 16-minute-old search -> stale; phone clock 2 h fast -> still usable.
import { webkit, chromium } from "playwright";
const base = process.argv[2], out = process.argv[3];
const log = (m) => console.log(m);

// A. Mobile: tapping the sticky button without ticking sends nothing, scrolls to the box and shows why.
{
  const b = await webkit.launch();
  const page = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  let posts = 0;
  page.on("request", (r) => { if (r.method() === "POST" && /\/referrals$/.test(r.url())) posts++; });
  await page.goto(base + "/new");
  await page.getByRole("radio", { name: "Transgender person", exact: true }).first().click();
  await page.getByRole("button", { name: "AIIMS" }).click();
    await page.getByLabel("Confirm approximate pickup area").check();
  await page.locator("button.btn-primary:visible", { hasText: "Find shelters" }).first().click();
  await page.waitForURL(/\/options/);
  await page.waitForTimeout(1200);
  const box = page.locator("#confirm-group");
  log(`A. confirm box present=${await box.count() === 1}; in view before tap=${await box.isVisible() && (await box.boundingBox()).y < 844}`);
  await page.locator(".mob-only button.btn-primary, .sticky button.btn-primary, button.btn-primary:visible").last().click();
  await page.waitForTimeout(900);
  const bb = await box.boundingBox();
  const err = page.locator(".errbox[role=alert]");
  log(`A. after tap: POSTs sent=${posts}; box in viewport=${bb && bb.y > 0 && bb.y < 844}; error shown=${await err.isVisible()} ("${(await err.innerText()).slice(0, 60)}…"); focused=${await box.evaluate((e) => document.activeElement === e)}`);
  await page.screenshot({ path: `${out}/mobile-confirm-after-tap.png` });
  await box.check();
  log(`A. after ticking: error cleared=${!(await err.count())}`);
  await b.close();
}

// B. Decision expiry: bogus decision_id -> 409 -> Search again -> fresh search -> request succeeds.
//    Past received_at -> button switches to "Search again" without a server call.
{
  const b = await chromium.launch();
  const page = await (await b.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  await page.goto(base + "/new");
  await page.getByRole("radio", { name: "Man", exact: true }).first().click();
  await page.getByRole("button", { name: "Kashmere Gate ISBT" }).click();
    await page.getByLabel("Confirm approximate pickup area").check();
  await page.locator("button.btn-primary:visible", { hasText: "Find shelters" }).first().click();
  await page.waitForURL(/\/options/);
  await page.evaluate(() => {
    const d = JSON.parse(sessionStorage.getItem("wh.decision"));
    sessionStorage.setItem("wh.decision", JSON.stringify({ ...d, decision_id: "dec_doesnotexist" }));
  });
  await page.reload();
  const cta = page.locator("button.btn-primary:visible", { hasText: /Request a place|Search again|to confirm/ }).first();
  await cta.click();
  await page.waitForTimeout(1500);
  log(`B1. bogus decision: error="${(await page.locator(".errbox").first().innerText()).slice(0, 70)}"; button now="${await cta.innerText()}"`);
  await cta.click(); // Search again
  await page.waitForTimeout(2500);
  log(`B1. after Search again: button="${await cta.innerText()}"`);
  await cta.click();
  await page.waitForURL(/\/referrals\/ref_/, { timeout: 15000 });
  log("B1. request after fresh search: referral created = true");
  await page.goBack();
  // received 16 minutes ago on this browser's clock
  await page.goto(base + "/new");
  await page.locator("button.btn-primary:visible", { hasText: "Find shelters" }).first().click();
  await page.waitForURL(/\/options/);
  await page.evaluate(() => {
    const d = JSON.parse(sessionStorage.getItem("wh.decision"));
    sessionStorage.setItem("wh.decision", JSON.stringify({ ...d, received_at: Date.now() - 16 * 60 * 1000 }));
  });
  await page.reload();
  await page.waitForTimeout(800);
  log(`B2. received 16 min ago: button="${await cta.innerText()}"; notice=${await page.locator("text=/more than 15 minutes old/").count() > 0}`);
  // phone clock 2 hours fast: fresh decision must still be usable
  await page.goto(base + "/new");
  await page.addInitScript(() => { const real = Date.now; Date.now = () => real() + 2 * 3600 * 1000; });
  await page.reload();
  await page.locator("button.btn-primary:visible", { hasText: "Find shelters" }).first().click();
  await page.waitForURL(/\/options/);
  await page.waitForTimeout(800);
  log(`B3. phone clock 2 h fast, fresh search: button="${await cta.innerText()}"`);
  await b.close();
}
