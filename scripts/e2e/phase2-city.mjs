import assert from "node:assert/strict";
import { chromium } from "playwright";
import axe from "axe-core";

// Bounded, read-only live check of the real map and searchable directory.
const base = process.argv[2] ?? "https://warmhandoff.vercel.app";
const api = process.argv[3] ?? "https://gykjpr9j12.execute-api.ap-southeast-2.amazonaws.com";
const response = await fetch(api + "/city");
assert.ok(response.ok);
const city = await response.json();
const locations = new Map();
for (const shelter of city.shelters) {
  if (shelter.lat === null || shelter.lng === null) continue;
  const key = shelter.lat + "," + shelter.lng;
  const group = locations.get(key) ?? [];
  group.push(shelter);
  locations.set(key, group);
}
const group = [...locations.values()].find(group => {
  if (group.length < 2) return false;
  const prefix = group[0].name.split(" ").slice(0, 3).join(" ").toLowerCase();
  const matches = city.shelters.filter(s => s.name.toLowerCase().includes(prefix));
  return matches.length === group.length && matches.every(s => group.some(g => g.code === s.code));
});
assert.ok(group, "Expected a co-located group with a searchable shared name");
const query = group[0].name.split(" ").slice(0, 3).join(" ");
const browser = await chromium.launch();
try {
  const page = await browser.newPage({viewport:{width:1440,height:900}});
  await page.goto(base);
  await page.getByRole("heading",{name:"Tonight in Delhi"}).waitFor();
  await page.locator(".map-cluster").first().waitFor({timeout:20000});
  await page.evaluate(axe.source);
  const violations = await page.evaluate(async () => (await axe.run({runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21aa"]}})).violations.map(v=>v.id));
  assert.deepEqual(violations,[]);
  await page.getByRole("textbox",{name:"Search shelters"}).fill(query);
  await page.getByText(new RegExp(group.length + " shelters ·")).waitFor();
  const marker = page.getByRole("button",{name:new RegExp("^" + group.length + " shelters:")});
  await marker.waitFor({timeout:10000});
  await marker.click();
  await page.getByRole("heading",{name:group.length + " shelters at this location"}).waitFor({timeout:10000});
  if (process.env.PHASE2_SCREENSHOTS) await page.screenshot({path:process.env.PHASE2_SCREENSHOTS+"/live-colocated-1440.png",fullPage:true});
  await page.getByRole("button",{name:"Show all results"}).click();
  await page.getByRole("textbox",{name:"Search shelters"}).fill("");
  await page.getByLabel("Reporting status").selectOption("x");
  await page.getByText(new RegExp(city.summary.over_capacity_last_night + " shelters ·")).waitFor();
  await page.getByLabel("Reporting status").selectOption("unlocated");
  await page.getByText(new RegExp((city.summary.shelters-city.summary.with_location) + " shelters ·")).waitFor();
  console.log("Passed real map clustering, co-located selection, over-capacity and no-coordinate filters, and axe scan.");
} finally {
  await browser.close();
}
