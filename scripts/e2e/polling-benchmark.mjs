// Sixty-second, fixture-backed request count; no production traffic.
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { readFile } from "node:fs/promises";
import { chromium } from "playwright";

const root = fileURLToPath(new URL("../../", import.meta.url));
const base = "http://127.0.0.1:4174";
const snap = JSON.parse(await readFile(new URL("../../backend/eval/data/20261217T1809-9e6331.json", import.meta.url), "utf8"));
const shelter = snap.shelters.find(s => s.code === "018");
const option = { code: shelter.code, name: shelter.name, lat: shelter.lat, lng: shelter.lng, eta_s: 540,
  suitability: "yes", evidence_tier: "A", needs_capacity_confirmation: false };
const server = spawn(process.execPath, [root + "frontend/node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", "4174"], {
  cwd: root + "frontend", env: { ...process.env, VITE_API_URL: base + "/api", VITE_MAP_KEY: "" }, stdio: "ignore",
});

try {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(base)).ok) break; } catch { /* starting */ }
    await new Promise(resolve => setTimeout(resolve, 100));
    if (i === 99) throw Error("Vite did not start");
  }
  const browser = await chromium.launch();
  try {
    const results = await Promise.all(["REQUESTED", "ARRIVED"].map(async state => {
      const context = await browser.newContext();
      const page = await context.newPage();
      const now = Math.floor(Date.now() / 1000);
      let reads = 0;
      await page.addInitScript(() => localStorage.setItem("wh.volunteer", JSON.stringify({ token: "fixture", workspace: "ws_fixture" })));
      await page.route("**/api/**", route => {
        if (route.request().url().endsWith("/city")) return route.fulfill({ json: { ...snap, ingest: null } });
        reads++;
        return route.fulfill({ json: { id: "ref_fixture", state, version: 1, attempt: 0, created_at: now,
          updated_at: now, expires_at: now + 180, places: 1, intake: { people: [{ category: "woman", wheelchair: "no", deaddiction: "no", unwell: "no" }], group_size: 1, pickup: { lat: 28.65, lng: 77.19 } },
          current: option, options: [option], events: [], server_time: now,
          ...(state === "REQUESTED" ? { seconds_left: 180 } : {}) } });
      });
      await page.goto(base + "/referrals/ref_fixture");
      await page.getByRole("heading", { name: /Community Hall/ }).waitFor();
      const first = reads;
      await page.waitForTimeout(60000);
      const result = { state, duration_seconds: 60, initial_reads: first, subsequent_reads: reads - first, p0_configured_interval_seconds: 4 };
      await context.close();
      return result;
    }));
    console.log(JSON.stringify(results, null, 2));
  } finally { await browser.close(); }
} finally { server.kill(); }
