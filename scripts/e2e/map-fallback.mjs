// Map tiles with and without a Referer header in Chromium, Firefox and WebKit: blocked tiles must show the
// "Map unavailable" notice, never a blank map.
import { chromium, firefox, webkit } from "playwright";
const base = process.argv[2] || "http://localhost:5173";
for (const [name, type] of [["chromium", chromium], ["firefox", firefox], ["webkit", webkit]]) {
  let browser;
  try { browser = await type.launch(); } catch (e) { console.log(`${name.padEnd(8)} could not launch: ${e.message.split("\n")[0]}`); continue; }
  for (const strip of [false, true]) {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await ctx.newPage();
    let tiles = { ok: 0, bad: 0 };
    if (strip) {
      await page.route(/\/v2\/tiles\//, async (route) => {
        const h = { ...route.request().headers() };
        delete h.referer;
        try {
          const resp = await route.fetch({ headers: h });
          await route.fulfill({ response: resp });
        } catch { await route.abort(); }
      });
    }
    page.on("response", (r) => { if (r.url().includes("/v2/tiles/")) (r.status() === 200 ? tiles.ok++ : tiles.bad++); });
    await page.goto(base + "/", { waitUntil: "domcontentloaded" });
    let state = "timeout";
    try {
      await page.waitForFunction(() => document.querySelector(".map canvas") || document.querySelector(".map .state"), null, { timeout: 25000 });
      await page.waitForTimeout(strip ? 6000 : 4000);
      state = (await page.$(".map .state")) ? "fallback shown" : (await page.$(".map canvas")) ? "map canvas" : "none";
    } catch {}
    const list = await page.locator("text=Tonight in Delhi").count();
    console.log(`${name.padEnd(8)} referer ${strip ? "stripped" : "sent    "} -> ${state}; tiles ok=${tiles.ok} bad=${tiles.bad}; side panel present=${list > 0}`);
    await ctx.close();
  }
  await browser.close();
}
