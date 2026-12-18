// Local browser regression: fixture-backed, no AWS or DUSIB calls. Run after npm ci in frontend and scripts/e2e.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import axe from "axe-core";
import { runInsights } from "./insights.mjs";
import { runAllocation } from "./allocation.mjs";

const root = fileURLToPath(new URL("../../", import.meta.url));
const base = "http://127.0.0.1:4173";
const fixture = JSON.parse(await readFile(new URL("../../backend/eval/data/20261217T1809-9e6331.json", import.meta.url), "utf8"));
const { snapshot_id, source, page_generated_at, fetched_at, last_night, summary, shelters } = fixture;
const meta = { snapshot_id, source, page_generated_at, fetched_at, last_night };
const last = (s) => s.nights.findLast(n => n.count !== null && n.reported_at) ?? { count: null, night: null, reported_at: null };
const city = { ...meta, summary, ingest: null, shelters: shelters.map(s => ({ ...s, last: last(s), last_night_count: s.nights.at(-1).count })) };
const selected = [shelters.find(s => s.code === "018"), shelters.find(s => s.code === "098")];

const server = spawn(process.execPath, [root + "frontend/node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", "4173", "--strictPort"], {
  cwd: root + "frontend", env: { ...process.env, VITE_API_URL: base + "/api", VITE_MAP_KEY: "" }, stdio: "inherit",
});

async function ready() {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base)).ok) return; } catch { /* starting */ }
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  throw new Error("Local Vite server did not start");
}

async function run(browser, viewport) {
  const context = await browser.newContext({ viewport });
  const page = await context.newPage();
  const checkScreen = async (name) => {
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, name + " overflows");
    if (process.env.PHASE2_AXE) {
      await page.evaluate(axe.source);
      const findings = await page.evaluate(async () => (await axe.run({ runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] } })).violations.map(v => ({id:v.id, targets:v.nodes.map(n=>n.target)})));
      console.log("Accessibility", viewport.width, name, JSON.stringify(findings));
      assert.equal(findings.length,0,`Accessibility violations on ${name}`);
    }
    if (process.env.PHASE2_SCREENSHOTS) await page.screenshot({path: `${process.env.PHASE2_SCREENSHOTS}/fixture-${name}-${viewport.width}.png`,fullPage:true});
  };
  let intake, referral, pool, activeRequests = 0, maxRequests = 0, createCount = 0, referralReads = 0;
  let failRead = false, putConflict = true, expireDecision = true, afterReferral, slowRead;
  const keys = new Set();
  const now = Math.floor(Date.now() / 1000);
  const options = selected.map((s, i) => ({ ...s, rank: i + 1, evidence_group: i, needs_capacity_confirmation: i === 1,
    suitability: { verdict: "unknown", checks: [{ subject: "group", verdict: "unknown", reason: "Ask the shelter" }] },
    evidence: { tier: i ? "B" : "A", last_count: last(s).count, last_night: last(s).night,
      last_reported_at: last(s).reported_at, over_capacity_recently: false, had_room: true },
    travel: { meters: 2700, seconds: 540, source: "estimate" }, approx_location: s.coord_source === "geocoded" }));
  const refOptions = options.map(o => ({ code: o.code, name: o.name, lat: o.lat, lng: o.lng, eta_s: 540,
    evidence_tier: o.evidence.tier, suitability: "unknown", needs_confirmation: true, needs_capacity_confirmation: o.needs_capacity_confirmation,
    to_confirm: ["Ask the shelter"] }));
  const emit = (state, event, extra = {}) => {
    referral = { ...referral, ...extra, state, version: (referral?.version ?? 0) + 1, server_time: now,
      events: [...(referral?.events ?? []), { type: event, at: now, actor: "caretaker", detail: {}, simulated: true }] };
  };
  await page.route("**/api/**", async route => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.slice(4);
    const method = req.method();
    const body = req.postDataJSON() ?? {};
    const respond = (data, status = 200) => route.fulfill({ status, json: data });
    if (path === "/city") return respond(city);
    if (path.startsWith("/shelters/")) {
      const s = shelters.find(s => s.code === path.split("/").at(-1));
      return respond({ ...meta, shelter: s, last: last(s) });
    }
    if (path === "/sessions" || path === "/sessions/caretaker") return respond({ token: "fixture", workspace: "ws_fixture" }, 201);
    if (path === "/options") {
      afterReferral = body.after_referral;
      intake = { group_size: body.people.length, pickup: body.pickup, people: body.people.map(p => ({ category: p.category, ...p.needs })) };
      return respond({ ...meta, intake, options, decision_id: "dec_fixture", decision_expires_at: now + 900,
        decision_time: new Date(now * 1000).toISOString(), latest_night: last_night, outcome: "confirm_first", routing: "estimate",
        notes: [], set_aside: [], set_aside_count: 0, no_location_count: 0 });
    }
    if (path === "/referrals" && method === "POST") {
      if (expireDecision) {
        expireDecision = false;
        return respond({ error: { code: "decision_expired", message: "Search again." } }, 409);
      }
      createCount++;
      keys.add(req.headers()["idempotency-key"]);
      assert.equal(body.confirmed_suitability, true);
      if (!referral) {
        referral = { id: "ref_fixture", intake, places: 1, options: refOptions, current: refOptions[0], attempt: 0,
          created_at: now, updated_at: now, expires_at: now + 180, seconds_left: 180 };
        emit("REQUESTED", "requested");
      }
      if (createCount === 1) return route.abort(); // response lost after commit
      return respond(referral, 201);
    }
    if (path === "/referrals" || path === "/caretaker/referrals") {
      return respond({ referrals: referral ? [referral] : [], pools: pool ? [pool] : [], server_time: now,
        next_cursor: url.searchParams.has("cursor") ? null : "fixture-next" });
    }
    if (path.startsWith("/caretaker/places/")) {
      if (putConflict) {
        putConflict = false;
        return respond({ error: { code: "pool_changed", message: "Count changed. Check the new numbers." } }, 409);
      }
      pool = { code: selected[0].code, free: body.free, held: 0, available: body.free, version: 1, updated_at: now };
      return respond({ pool });
    }
    if (path === "/referrals/ref_fixture") {
      referralReads++;
      activeRequests++;
      maxRequests = Math.max(maxRequests, activeRequests);
      try {
        if (failRead) return await route.abort();
        if (slowRead) {
          const gate = slowRead;
          slowRead = null;
          gate.entered();
          await gate.release;
        }
        await new Promise(resolve => setTimeout(resolve, 100));
        return await respond(referral);
      } finally { activeRequests--; }
    }
    if (path.endsWith("/confirm")) {
      pool = {...pool, held:pool.held+referral.places, available:pool.available-referral.places, version:pool.version+1};
      emit("HELD", "held", { held_at: now, seconds_left: 1800, expires_at: now + 1800 });
    }
    else if (path.endsWith("/extend")) emit("HELD", path.startsWith("/caretaker") ? "extension_granted" : "extension_requested",
      { extension: path.startsWith("/caretaker") ? "granted" : "requested" });
    else if (path.endsWith("/arrived")) {
      pool = {...pool, held:pool.held-referral.places, free:pool.free-referral.places, version:pool.version+1};
      emit("ARRIVED", "arrived", { seconds_left: undefined });
    }
    else if (path.endsWith("/decline")) emit("DECLINED", "declined", { seconds_left: undefined });
    else if (path.endsWith("/fallback")) emit("REQUESTED", "fallback", { attempt: 1, current: refOptions[1], seconds_left: 180 });
    else throw new Error(`Unhandled fixture request ${path}`);
    return respond(referral);
  });

  try {
    await page.goto(base);
    await page.getByRole("heading", { name: "Tonight in Delhi" }).waitFor();
    await page.getByText(/Map unavailable in this browser/).waitFor();
    await checkScreen("city-fallback");
    await page.getByRole("button", { name: "List", exact:true }).click();
    await page.getByLabel("Reporting status").selectOption("unlocated");
    await page.getByText(/49 shelters ·/).waitFor();
    await page.getByLabel("Reporting status").selectOption("all");
    await page.getByRole("textbox", { name: "Search shelters" }).fill("018");
    const shelterRow = page.getByRole("button", { name: /Community Hall.*Regharpura/ });
    await shelterRow.focus();
    await page.keyboard.press("Enter");
    await page.getByRole("heading", { name: /Community Hall.*Regharpura/ }).waitFor();
    await page.keyboard.press("Escape");
    await shelterRow.waitFor({state:"visible"});
    await page.waitForFunction(() => document.activeElement?.classList.contains("shelter-row"));
    await page.keyboard.press("Enter");
    await page.getByRole("heading", { name: /Community Hall.*Regharpura/ }).waitFor();
    await page.getByText("View report data").click();
    await page.getByRole("table", { name: "Shelter counts and filing times" }).waitFor();
    await checkScreen("shelter");
    await page.goto(base + "/new");
    await page.getByRole("radio", { name: "Adult (gender not disclosed)", exact:true }).focus();
    await page.keyboard.press("ArrowRight");
    assert.equal(await page.getByRole("radio", {name:"Woman",exact:true}).getAttribute("aria-checked"),"true");
    await page.getByRole("textbox", { name: "Find a known landmark" }).fill("Kashmiri");
    await page.getByRole("button", { name: "Kashmere Gate ISBT" }).click();
    await page.getByLabel("Confirm approximate pickup area").check();
    await checkScreen("intake");
    await page.locator("button.btn-primary:visible", { hasText: "Find shelters" }).first().click();
    await page.waitForURL(/\/options/);
    await page.getByText("Compare two shelters").click();
    await page.getByText("Historical evidence decides the order", {exact:false}).waitFor();
    await checkScreen("recommendations");
    await page.locator("button.btn-primary:visible", { hasText: /Request a place/ }).first().click();
    assert.equal(createCount,0);
    await page.getByText(/Tick the box/).waitFor();
    await page.locator(".confirmbox input").check();
    await page.locator("button.btn-primary:visible", { hasText: /Request a place/ }).first().click();
    await page.locator("button.btn-primary:visible", { hasText: "Search again with the latest data" }).first().click();
    await page.locator(".confirmbox input").check();
    await page.locator("button.btn-primary:visible", { hasText: /Request a place/ }).first().click();
    await page.waitForURL(/\/referrals\/ref_fixture/);
    assert.equal(createCount, 2);
    assert.equal(keys.size, 1);
    await page.goto(base + "/caretaker");
    await page.locator(".ct-card").first().waitFor();
    await page.locator("input[inputmode=numeric]").fill("4");
    await page.getByRole("button", { name: "Save" }).click();
    await page.getByText(/Count changed/).waitFor();
    await page.locator("input[inputmode=numeric]").fill("4");
    await page.getByRole("button", { name: "Save" }).click();
    await page.getByText(/4 empty/).waitFor();
    await page.getByRole("button", { name: "Hold 1 place" }).click();
    await page.getByText(/Held until/).waitFor();
    await checkScreen("caretaker");
    await page.goto(base + "/referrals/ref_fixture");
    await page.getByRole("button", { name: /Ask for 15 more minutes/i }).waitFor();
    await checkScreen("journey");
    await page.getByRole("button", { name: /Ask for 15 more minutes/i }).click();
    await page.getByText(/Extension requested/).first().waitFor();
    await page.goto(base + "/caretaker");
    await page.getByRole("button", { name: "Give 15 more minutes" }).click();
    await page.getByRole("button", { name: "Mark as arrived" }).click();
    await page.getByText("3 empty · 0 held · 3 unreserved").waitFor();
    await page.goto(base + "/referrals/ref_fixture");
    await page.getByText(/Arrived/i).first().waitFor();
    await page.goto(base + "/referrals");
    await page.getByRole("button", { name: "Next page" }).click();
    await page.getByRole("button", { name: "First page" }).waitFor();
    emit("DECLINED", "declined", { attempt: 0, current: refOptions[0] });
    await page.goto(base + "/referrals/ref_fixture");
    await page.locator(".confirmbox input").check();
    await page.getByRole("button", { name: /Try option 2/ }).click();
    await page.getByRole("heading", { name: /Yamuna Bazar/ }).waitFor();
    // Measure overlap within this mounted referral view; navigation can abort an old
    // browser request while its fixture handler is still finishing.
    maxRequests = activeRequests;
    let entered, release;
    const entering = new Promise(resolve => { entered = resolve; });
    slowRead = { entered, release: new Promise(resolve => { release = resolve; }) };
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await entering;
    await page.evaluate(() => { window.dispatchEvent(new Event("focus")); window.dispatchEvent(new Event("focus")); });
    assert.equal(activeRequests, 1);
    release();
    failRead = true;
    await page.getByText(/Can't reach the server/).waitFor({ timeout: 15000 });
    failRead = false;
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await page.getByText(/Can't reach the server/).waitFor({ state: "hidden", timeout: 15000 });
    await context.setOffline(true);
    await page.getByText(/Can't reach the server/).waitFor();
    await context.setOffline(false);
    await page.getByText(/Can't reach the server/).waitFor({ state: "hidden", timeout: 15000 });
    assert.equal(maxRequests, 1);
    const count = referralReads;
    await page.evaluate(() => {
      Object.defineProperty(document, "hidden", { configurable: true, value: true });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await page.waitForTimeout(4500);
    assert.equal(referralReads, count);
    await page.evaluate(() => {
      delete document.hidden;
      document.dispatchEvent(new Event("visibilitychange"));
    });
    emit("DECLINED", "declined");
    await page.reload();
    await page.getByRole("button", { name: "Search again" }).click();
    await page.locator("button.btn-primary:visible", { hasText: "Find shelters" }).first().click();
    await page.waitForURL(/\/options/);
    assert.equal(afterReferral, "ref_fixture");
    await page.goto(base + "/new"); // a separate new referral must not inherit another group's exclusions
    await page.locator("button.btn-primary:visible", { hasText: "Find shelters" }).first().click();
    await page.waitForURL(/\/options/);
    assert.equal(afterReferral, undefined);
    // Independently exercise outcome-specific presentation with a local decision fixture.
    const original = await page.evaluate(() => JSON.parse(sessionStorage.getItem("wh.decision")));
    const show = async (decision) => {
      await page.evaluate(value => sessionStorage.setItem("wh.decision", JSON.stringify(value)), decision);
      await page.reload();
      await page.getByRole("heading", {name:"Where to take them"}).waitFor();
    };
    const normal = {...original, outcome:"recommend", options:original.options.map(o=>({...o,suitability:{verdict:"yes",checks:[{subject:"group",verdict:"yes",reason:"The listing supports this group."}]}}))};
    await show(normal);
    await page.getByText("Start with #1.", {exact:false}).waitFor();
    await page.getByText("Compare two shelters", {exact:true}).click();
    await page.getByLabel("First shelter").selectOption(normal.options[1].code);
    assert.equal(await page.getByLabel("Second shelter").inputValue(), normal.options[0].code);
    await page.getByText("#1 ranks ahead.", {exact:true}).waitFor();
    await show({...original, outcome:"abstain", notes:["The latest DUSIB report is too old to say anything about tonight."],
      options: original.options.map(o => ({...o, evidence_group: 1, needs_capacity_confirmation: true, evidence:{...o.evidence,tier:"B"}})),
      set_aside:[{code:"001",name:"Example excluded shelter",reason:"Conflicting suitability requirement"}], set_aside_count:1,
      unverified_nearby:[{code:"002",name:"Example nearby shelter",straight_m:600,suitability:"unknown",evidence:{...original.options[0].evidence,tier:"C",last_count:null}}]});
    await page.getByText("We can't recommend a shelter for this group.", {exact:false}).waitFor();
    await page.getByText("The latest DUSIB report is too old to say anything about tonight.").waitFor();
    await page.getByRole("heading", {name:"Nearby shelters to check separately"}).waitFor();
    await page.getByRole("button", {name:"Show 1 nearby shelters set aside"}).click();
    await page.getByText(/Conflicting suitability requirement/).waitFor();
    await show({...original,outcome:"abstain",options:[]});
    await page.getByRole("heading",{name:"No shelter within reach suits this group"}).waitFor();
    assert.equal(await page.locator(".cta-bar button").count(),0);
    console.log(`Passed fixture-backed smoke at ${viewport.width}×${viewport.height}`);
  } finally { await context.close(); }
}

try {
  await ready();
  const browser = await chromium.launch(process.env.CHROME_CHANNEL ? { channel: process.env.CHROME_CHANNEL } : {});
  try {
    await run(browser, { width: 1280, height: 800 });
    await run(browser, { width: 390, height: 844 });
    await runInsights(browser, base, fixture);
    await runAllocation(browser, base);
  } finally { await browser.close(); }
} finally { server.kill(); }
