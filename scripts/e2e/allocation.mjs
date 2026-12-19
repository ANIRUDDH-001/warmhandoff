import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import axe from "axe-core";

const generator = fileURLToPath(new URL("./allocation_fixture.py", import.meta.url));
const backend = fileURLToPath(new URL("../../backend/", import.meta.url));

export async function runAllocation(browser, base) {
  const python = process.env.PHASE3A_PYTHON;
  const args = python ? [generator] : ["run", "--locked", "--project", backend, "python", generator];
  const child = spawn(python || "uv", args, {stdio: ["pipe", "pipe", "inherit"]});
  const lines = createInterface({input: child.stdout})[Symbol.asyncIterator]();
  // City and insights can request concurrently. Keep request and response lines in order.
  let pending = Promise.resolve();
  function backendResponse(path, body) {
    const next = pending.then(async () => {
      child.stdin.write(JSON.stringify({path, body}) + "\n");
      const response = await lines.next();
      assert.equal(response.done, false, "Allocation fixture stopped");
      return JSON.parse(response.value);
    });
    pending = next.catch(() => {});
    return next;
  }
  const screenshots = process.env.PHASE3B_SCREENSHOTS;
  if (screenshots) await mkdir(screenshots, {recursive: true});
  try {
    for (const width of [1280, 390, 320]) {
      const context = await browser.newContext({viewport: {width, height: width === 1280 ? 900 : 844}});
      try {
        const page = await context.newPage();
        let fault = null;
        let delay;
        let operational = 0;
        await page.route("**/api/**", async route => {
          const req = route.request();
          const path = new URL(req.url()).pathname.slice(4);
          if (!["/sessions", "/city", "/insights", "/allocation/explore"].includes(path)) {
            operational++;
            return route.fulfill({status: 404});
          }
          if (path === "/allocation/explore" && delay) {
            const gate = delay;
            delay = null;
            gate.entered();
            await gate.release;
            return route.abort();
          }
          if (path === "/allocation/explore" && fault) {
            const [status, code] = fault;
            return route.fulfill({status, json: {error: {code, message: "Review the latest snapshot."}}});
          }
          const response = await backendResponse(path, path === "/allocation/explore" ? req.postDataJSON() : undefined);
          return route.fulfill({status: response.statusCode, headers: response.headers, body: response.body});
        });
        const check = async (name, locator) => {
          assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width, `${name} overflows ${width}px`);
          if (process.env.PHASE2_AXE) {
            await page.evaluate(axe.source);
            const violations = await page.evaluate(async () => (await axe.run({
              runOnly: {type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"]},
            })).violations.map(v => [v.id, v.nodes.map(n => n.target)]));
            assert.deepEqual(violations, [], `axe ${name} at ${width}px`);
          }
          if (screenshots && locator) await locator.screenshot({
            path: resolve(screenshots, `${name}-${width}.png`),
            style: ".nav, .ptabs { visibility: hidden; }",
          });
        };
        const load = async id => {
          await page.getByLabel("Example scenario").selectOption(id);
          await page.getByRole("button", {name: "Load example"}).click();
        };
        const assess = async () => {
          await page.getByRole("button", {name: "Check feasibility"}).click();
          await page.getByLabel("Allocation objective").waitFor();
        };
        const results = page.getByRole("region", {name: "Simulated allocation results"});
        const calculate = async () => {
          await page.getByRole("button", {name: "Calculate allocations"}).click();
          await results.waitFor();
        };
        const card = name => results.locator("article").filter({has: page.getByRole("heading", {name})});
        const coverage = async (name, groups, people) => {
          assert.deepEqual(await card(name).locator("dd").allTextContents().then(values => values.slice(0, 2)), [String(groups), String(people)]);
        };
        await page.goto(base + "/insights");
        await page.getByRole("link", {name: "Open allocation explorer"}).click();
        await page.getByRole("heading", {name: "Allocation explorer"}).waitFor();
        await page.getByRole("button", {name: "Add group"}).click();
        await page.getByRole("button", {name: "Remove Group 3"}).click();
        await page.getByLabel("Search by shelter name or code").fill("191");
        await page.getByLabel("Select a shelter").selectOption("191");
        await page.getByRole("button", {name: "Add shelter"}).click();
        await page.getByLabel("Simulated confirmed places for #191").fill("0");
        await page.getByRole("button", {name: "Remove shelter 191"}).click();
        await load("competition");
        await check("scenario", page.locator(".allocation-page > .allocation-columns"));
        await assess();
        await calculate();
        await coverage("Sequential baseline", 1, 2);
        await coverage("Exact allocation", 2, 5);
        await card("Sequential baseline").getByText("Unallocated", {exact: true}).waitFor();
        await check("results", results);
        await page.getByRole("button", {name: "Move Group 2 earlier"}).click();
        await results.waitFor({state: "detached"});
        await assess();
        await calculate();
        await coverage("Sequential baseline", 2, 5);
        await load("wheelchair");
        await assess();
        const one = page.getByRole("checkbox", {name: /Group 1 at #191/});
        const two = page.getByRole("checkbox", {name: /Group 1 at #202/});
        assert.equal(await page.getByRole("checkbox", {name: /Simulate suitability/}).count(), 2);
        await calculate();
        await coverage("Exact allocation", 1, 3);
        await two.check();
        assert.equal(await one.isChecked(), false);
        await results.waitFor({state: "detached"});
        await check("confirmation", page.getByRole("region", {name: "Review feasibility"}));
        await calculate();
        await coverage("Exact allocation", 2, 5);
        await page.getByLabel("Pickup for Group 1").selectOption("jama-masjid");
        await one.waitFor({state: "detached"});
        await assess();
        assert.equal(await two.isChecked(), false);
        fault = [409, "snapshot_changed"];
        await page.getByRole("button", {name: "Calculate allocations"}).click();
        await page.getByRole("alert").getByText("Review the latest snapshot.").waitFor();
        assert.equal(await page.getByRole("button", {name: "Calculate allocations"}).count(), 0);
        fault = null;
        await load("tradeoff");
        await assess();
        await calculate();
        await coverage("Exact allocation", 2, 2);
        await page.getByLabel("Allocation objective").selectOption("people");
        await calculate();
        await coverage("Exact allocation", 1, 3);
        await load("excluded");
        await assess();
        await calculate();
        await coverage("Exact allocation", 0, 0);
        await card("Exact allocation").getByText("Incompatible with the listing").first().waitFor();
        let entered, release;
        const entering = new Promise(resolve => { entered = resolve; });
        delay = {entered, release: new Promise(resolve => { release = resolve; })};
        await page.getByRole("button", {name: "Calculate allocations"}).click();
        await entering;
        await page.getByLabel("People in Group 1").selectOption("1");
        release();
        await results.waitFor({state: "detached"});
        fault = [404, "not_found"];
        await page.getByRole("button", {name: "Check feasibility"}).click();
        await page.getByRole("alert").getByText(/allocation explorer is unavailable/).waitFor();
        await page.getByRole("link", {name: /Shelter intelligence/}).click();
        await page.getByRole("heading", {name: "Night by night"}).waitFor();
        assert.equal(operational, 0);
        console.log(`Passed allocation + accessibility checks at ${width}px`);
      } finally {
        await context.close();
      }
    }
  } finally {
    child.stdin.end();
    child.kill();
  }
}
