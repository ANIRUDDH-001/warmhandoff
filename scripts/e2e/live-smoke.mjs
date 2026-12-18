// Bounded live browser verification. Creates two isolated demo referrals; records one simulated arrival and cancels the other.
import assert from "node:assert/strict";
import { chromium } from "playwright";

const base = (process.argv[2] ?? "https://warmhandoff.vercel.app").replace(/\/$/, "");
const browser = await chromium.launch();
try {
  for (const viewport of [{ width: 1280, height: 800 }, { width: 390, height: 844 }]) {
    const context = await browser.newContext({ viewport });
    const page = await context.newPage();
    let referralUrl;
    let completed = false;
    const capture = async name => { if (process.env.PHASE2_SCREENSHOTS) await page.screenshot({path: `${process.env.PHASE2_SCREENSHOTS}/live-${name}-${viewport.width}.png`,fullPage:true}); };
    try {
      if (viewport.width < 500) await page.route(/maps\.geo\./, route => route.abort());
      await page.goto(base);
      await page.getByRole("heading", { name: "Tonight in Delhi" }).waitFor({ timeout: 30000 });
      await page.goto(base + "/new");
      await page.getByRole("radio", { name: "Woman", exact: true }).first().click();
      await page.getByRole("button", { name: "Kashmere Gate ISBT" }).click();
      await page.getByLabel("Confirm approximate pickup area").check();
      await page.locator("button.btn-primary:visible", { hasText: "Find shelters" }).first().click();
      await page.waitForURL(/\/options/, { timeout: 30000 });
      await page.getByRole("heading", { name: "Where to take them" }).waitFor();
      const compare = page.getByText("Compare two shelters", {exact:true});
      if (await compare.count()) { await compare.click(); await page.getByLabel("First shelter").waitFor(); await capture("comparison"); await compare.click(); }
      await capture("recommendations");
      const confirm = page.locator(".confirmbox input");
      if (await confirm.count()) await confirm.check();
      await page.locator("button.btn-primary:visible", { hasText: /Request a place|to confirm/ }).first().click();
      if (await page.locator(".errbox").count() && await confirm.count() && !(await confirm.isChecked())) {
        await confirm.check();
        await page.locator("button.btn-primary:visible", { hasText: /Request a place|to confirm/ }).first().click();
      }
      await page.waitForURL(/\/referrals\/ref_/, { timeout: 30000 });
      referralUrl = page.url();
      await page.goto(base + "/caretaker");
      const card = page.locator(".ct-card").first();
      await card.waitFor({ timeout: 30000 });
      await card.locator("input[inputmode=numeric]").fill("3");
      await card.getByRole("button", { name: "Save" }).click();
      await card.getByText(/3 empty/).waitFor({ timeout: 30000 });
      await card.getByRole("button", { name: "Hold 1 place" }).click();
      await card.getByText(/Held until/).waitFor({ timeout: 30000 });
      await capture("caretaker");
      await page.goto(referralUrl);
      await page.getByRole("button", { name: /Ask for 15 more minutes/ }).waitFor({ timeout: 30000 });
      assert.ok(await page.getByRole("button", { name: "Cancel referral" }).isEnabled());
      await capture("journey");
      if (viewport.width >= 900) {
        await page.goto(base + "/caretaker");
        await page.getByRole("button", {name:"Mark as arrived"}).click();
        await page.getByText("2 empty · 0 held · 2 unreserved").waitFor({timeout:30000});
        await page.goto(referralUrl);
        await page.getByText("The demo caretaker recorded arrival.", {exact:false}).waitFor({timeout:30000});
        completed = true;
        await capture("arrival");
      }
      console.log(`${viewport.width}×${viewport.height}: live request, simulated save and hold${completed ? ", arrival and final pool" : ""} passed`);
    } catch (error) {
      console.error("Live browser state:", page.url(), (await page.locator(".errbox").allTextContents()).join(" | "));
      throw error;
    } finally {
      if (referralUrl && !completed) {
        await page.goto(referralUrl);
        const cancel = page.getByRole("button", { name: "Cancel referral" });
        await cancel.waitFor({ timeout: 30000 });
        page.once("dialog", dialog => dialog.accept());
        await cancel.click();
        await cancel.waitFor({ state: "hidden", timeout: 30000 });
        await page.getByText("You cancelled this referral.", {exact:false}).waitFor({timeout:30000});
        await page.goto(base + "/caretaker");
        await page.getByText("3 empty · 0 held · 3 unreserved").waitFor({timeout:30000});
        console.log(`${viewport.width}×${viewport.height}: cancellation released the simulated pool`);
      }
      await context.close();
    }
  }
} finally { await browser.close(); }
