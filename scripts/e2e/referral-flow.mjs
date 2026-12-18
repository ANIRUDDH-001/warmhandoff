// Deployed referral flow, desktop Chromium (man, no confirmation) and mobile WebKit (transgender person: confirmation required).
// Usage: npm i && npx playwright install chromium webkit && node referral-flow.mjs <site> <screenshot dir>
import { chromium, webkit } from "playwright";
const base = process.argv[2];
const out = process.argv[3];
async function run(type, name, viewport, category) {
  const b = await type.launch();
  const page = await (await b.newContext({ viewport })).newPage();
  const log = (m) => console.log(`[${name} ${category}] ${m}`);
  page.on("pageerror", (e) => log("PAGE ERROR " + e.message));
  await page.goto(base + "/new");
  await page.getByRole("radio", { name: category, exact: true }).first().click();
  await page.getByRole("button", { name: "Kashmere Gate ISBT" }).click();
    await page.getByLabel("Confirm approximate pickup area").check();
  await page.locator("button.btn-primary:visible", { hasText: "Find shelters" }).first().click();
  await page.waitForURL(/\/options/, { timeout: 30000 });
  await page.waitForTimeout(1500);
  const confirmBox = page.locator(".confirmbox:visible");
  const cta = page.locator("button.btn-primary:visible", { hasText: /Request a place|to confirm/ }).first();
  log(`options page; confirm box shown=${await confirmBox.count() > 0}; button enabled=${await cta.isEnabled()}`);
  if (await confirmBox.count()) {
    await page.screenshot({ path: `${out}/${name}-${category.split(" ")[0]}-confirm.png`, fullPage: false });
    await confirmBox.locator("input[type=checkbox]").check();
    log(`after ticking: button enabled=${await cta.isEnabled()}`);
  }
  await cta.click();
  await page.waitForURL(/\/referrals\/ref_/, { timeout: 20000 });
  log("referral created: " + page.url().split("/").pop());
  await page.goto(base + "/caretaker");
  const card = page.locator(".ct-card").first();
  await card.waitFor({ timeout: 15000 });
  log("caretaker pool line: " + (await card.locator("p[aria-live]").innerText()));
  log(`hold enabled before saving beds: ${await card.locator("button.btn-sim").isEnabled()}`);
  await card.locator("input[inputmode=numeric]").fill("4");
  await card.getByRole("button", { name: "Save" }).click();
  await page.waitForTimeout(2500);
  const card2 = page.locator(".ct-card").first();
  log("after save: " + (await card2.locator("p[aria-live]").innerText()));
  await card2.locator("button.btn-sim").click();
  await page.waitForTimeout(2500);
  log("after hold: " + (await page.locator(".ct-card .pill").first().innerText()));
  await page.screenshot({ path: `${out}/${name}-${category.split(" ")[0]}-caretaker.png` });
  await page.goBack(); await page.goBack();
  await b.close();
}
await run(chromium, "desktop", { width: 1280, height: 800 }, "Man");
await run(webkit, "mobile", { width: 390, height: 844 }, "Transgender person");
