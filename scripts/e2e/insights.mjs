import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import axe from "axe-core";

const generator = fileURLToPath(new URL("./phase3a_fixture.py", import.meta.url));
const backend = fileURLToPath(new URL("../../backend/", import.meta.url));

export async function runInsights(browser, base, snapshot) {
  const python = process.env.PHASE3A_PYTHON;
  const args = python ? [generator] : ["run", "--locked", "--project", backend, "python", generator];
  const responses = JSON.parse(execFileSync(python || "uv", args, {encoding: "utf8"}));
  const insights = responses["/insights"];
  const screenshots = process.env.PHASE3A_SCREENSHOTS;
  if (screenshots) await mkdir(screenshots, {recursive: true});
  const noData = { ...insights, window: [], nightly: [], directory: [], by_type: [],
    summary: { shelters: 0, shelter_nights: 0 }, stale: true, latest_timestamped_night: null,
    proximity: { ...insights.proximity, comparisons: [], recent_evidence_night: null } };

  for (const width of [1280, 390, 320]) {
    const context = await browser.newContext({ viewport: {width, height: width === 1280 ? 900 : 844} });
    const page = await context.newPage();
    let mode = "archive";
    let cityFailed = false;
    const detailCodes = new Set();
    const attempts = [];
    const captures = async (name, screenshot = false) => {
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width, `${name} overflow at ${width}px`);
      if (process.env.PHASE2_AXE) {
        await page.evaluate(axe.source);
        const violations = await page.evaluate(async () => (await axe.run({
          runOnly: {type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"]},
        })).violations.map(v => [v.id, v.nodes.map(node => node.target)]));
        assert.deepEqual(violations, [], `axe ${name} at ${width}px`);
      }
      if (screenshots && screenshot) await page.screenshot({path: resolve(screenshots, `${name}-${width}.png`)});
    };
    await page.route("**/api/**", async route => {
      const req = route.request();
      const path = new URL(req.url()).pathname.slice(4);
      if (req.method() !== "GET") {
        attempts.push(path);
        return route.fulfill({ status: 405, json: {error: {message: "Unexpected mutation"}} });
      }
      if (path === "/city" && !cityFailed) return route.fulfill({json: responses[path]});
      if (path.startsWith("/shelters/")) {
        const source = snapshot.shelters.find(s => s.code === path.split("/").at(-1));
        detailCodes.add(source.code);
        const shelter = source.code === "831" ? {...source, nights: source.nights.map((n, i) =>
          i === 6 ? {...n, reported_at: null} : n)} : source;
        const {snapshot_id, fetched_at, page_generated_at, last_night} = snapshot;
        return route.fulfill({json: {snapshot_id, fetched_at, page_generated_at, last_night, shelter}});
      }
      if (path === "/insights" && mode === "archive") return route.fulfill({json: insights});
      if (path === "/insights" && mode === "empty") return route.fulfill({json: noData});
      if (path === "/insights" && mode === "stale") return route.fulfill({json: {
        ...insights, stale: true, ingest: { ok: false, at: 0, message: "Last fetch failed" },
      }});
      return route.fulfill({status: 404, json: {error: {code: "not_found", message: "Unavailable"}}});
    });
    try {
      await page.goto(base);
      await page.getByRole("heading", {name: "Tonight in Delhi"}).waitFor();
      await page.getByText("37.4%", {exact: true}).first().waitFor();
      await page.getByText(/230 reported occupants have no usable/).waitFor();
      await page.getByRole("button", {name: "List", exact: true}).click();
      await page.getByRole("textbox", {name: "Search shelters"}).fill("831");
      await page.getByRole("button", {name: /Subway at AIIMS Safdarjung.*Count needs context/}).click();
      await page.getByText("Filing time unverified.", {exact: true}).waitFor();
      await page.getByText("Listed capacity is zero", {exact: false}).waitFor();
      await page.getByRole("button", {name: "Close", exact: true}).click();
      if (width === 1280) {
        cityFailed = true;
        await page.evaluate(() => window.dispatchEvent(new Event("focus")));
        await page.getByText(/Refresh failed. Showing the previously loaded historical report/).waitFor();
        cityFailed = false;
      }
      await page.getByRole("link", {name: "Shelter intelligence", exact: true}).click();
      await page.getByRole("heading", {name: "Shelter intelligence", exact: true}).waitFor();
      await page.getByText("382 shelters", {exact: false}).first().waitFor();
      await captures("overview", width !== 320);
      await page.getByRole("button", {name: "Pressure", exact: true}).click();
      await page.getByText("19 above / 244 comparable", {exact: true}).waitFor();
      await page.getByText("Nightly counts, denominators and filing times").click();
      await page.getByRole("table", {name: "Nightly coverage and historical capacity comparisons"}).waitFor();
      await captures("nightly-expanded");
      await page.getByText("Nightly counts, denominators and filing times").click();

      const findings = page.getByRole("region", {name: "Investigate shelters"});
      const byType = findings.locator("summary", {hasText: "Reporting gaps and pressure by shelter type"});
      await byType.click();
      await findings.getByRole("table", {name: "Reporting gaps and pressure by shelter type"}).waitFor();
      await captures("shelter-types-expanded");
      await byType.click();
      const filter = page.getByLabel("Reporting and pressure filter");
      await filter.selectOption("silent");
      await findings.getByText(`${insights.summary.silent} matching shelters.`).waitFor();
      await page.getByRole("combobox", {name: /Shelter type/}).selectOption("tent");
      const tents = insights.by_type.find(x => x.type === "tent");
      await findings.getByText(`${tents.silent} matching shelters.`).waitFor();
      await page.getByRole("combobox", {name: /Shelter type/}).selectOption("all");
      await filter.selectOption("unlocated");
      await findings.getByText(`${insights.summary.without_coordinates} matching shelters.`).waitFor();
      await filter.selectOption("repeated");
      await findings.getByText(`${insights.summary.repeat_exceedance_shelters} matching shelters.`).waitFor();
      await findings.getByRole("heading").evaluate(el => el.scrollIntoView({block: "start"}));
      await captures("pressure-directory", width === 1280);
      const open = findings.locator(".insight-directory button").first();
      await open.focus();
      await page.keyboard.press("Enter");
      await findings.getByText("View report data").click();
      await findings.getByRole("table", {name: "Shelter counts and filing times"}).waitFor();
      await captures("shelter-detail", width === 390);
      await page.keyboard.press("Escape");
      await page.waitForFunction(() => document.activeElement?.matches(".insight-directory button"));

      const scenario = page.getByLabel("Outreach scenario");
      await scenario.focus();
      await page.keyboard.press("End");
      assert.equal(await scenario.inputValue(), "deaddiction");
      await scenario.selectOption("wheelchair");
      await page.getByLabel("Reference landmark").selectOption("aiims");
      await page.getByText("No supported listing in range").waitFor();
      await page.getByText("Nearest shelters to clarify").click();
      await page.getByRole("heading", {name: "Proximity and suitability"}).evaluate(el => el.scrollIntoView({block: "start"}));
      await captures("scenario", width !== 320);
      assert.deepEqual([...detailCodes].sort(), ["054", "831"], "only selected shelters fetch details");
      assert.equal(await page.evaluate(() => sessionStorage.getItem("wh.intake")), null);
      assert.equal(await page.evaluate(() => localStorage.length), 0);

      if (width !== 320) {
        mode = "stale";
        await page.getByRole("button", {name: "Refresh evidence"}).click();
        await page.getByText(/The last DUSIB fetch failed/).waitFor();
        mode = "error";
        await page.getByRole("button", {name: "Refresh evidence"}).click();
        await page.getByText(/Refresh failed. Showing the previously loaded analysis/).waitFor();
        await page.getByRole("heading", {name: "Night by night"}).waitFor();
        await page.reload();
        await page.getByRole("heading", {name: "Shelter intelligence unavailable"}).waitFor();
        mode = "empty";
        await page.getByRole("button", {name: "Try again"}).click();
        await page.getByText("The published snapshot contains no observed shelter-nights.").waitFor();
        await captures("empty");
      }
      await page.getByRole("link", {name: "Start a referral", exact: true}).click();
      await page.waitForURL(/\/new$/);
      const pickup = page.getByLabel("Confirm approximate pickup area");
      await page.getByRole("button", {name: "Kashmere Gate ISBT"}).click();
      assert.equal(await pickup.isChecked(), false);
      assert.deepEqual(attempts, []);
      console.log(`Passed intelligence, overflow and keyboard checks at ${width}px`);
    } finally {
      await context.close();
    }
  }
}
