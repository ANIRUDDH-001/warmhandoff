// Compare two production build directories with identical local fixtures (no AWS traffic).
// Usage: node frontend-load.mjs <p0-dist> <p1-dist>
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { join, resolve, extname, sep } from "node:path";
import { chromium } from "playwright";

const snap = JSON.parse(await readFile(new URL("../../backend/eval/data/20261217T1809-9e6331.json", import.meta.url), "utf8"));
const city = { ...snap, ingest: null, shelters: snap.shelters.map(s => ({ ...s,
  last: s.nights.findLast(n => n.count !== null && n.reported_at) ?? { count: null, night: null, reported_at: null },
  last_night_count: s.nights.at(-1).count })) };
const mime = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml" };

const browser = await chromium.launch();
try {
  for (const [label, path] of [["P0", process.argv[2]], ["P1", process.argv[3]]]) {
    const root = resolve(path);
    const server = createServer(async (req, res) => {
      try {
        if (req.url === "/api/city") {
          res.writeHead(200, { "content-type": "application/json" });
          return res.end(JSON.stringify(city));
        }
        const file = resolve(join(root, req.url === "/" ? "index.html" : req.url));
        if (!file.startsWith(root + sep)) throw new Error("outside build");
        const data = await readFile(file);
        res.writeHead(200, { "content-type": mime[extname(file)] ?? "application/octet-stream" });
        res.end(data);
      } catch { res.writeHead(404); res.end(); }
    });
    await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
    try {
      const rows = [];
      for (let i = 0; i < 5; i++) {
        const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
        const page = await context.newPage();
        await page.route(/maps\.geo\./, route => route.abort());
        await page.goto(`http://127.0.0.1:${server.address().port}`);
        await page.getByRole("heading", { name: "Tonight in Delhi" }).waitFor();
        const row = await page.evaluate(() => ({ city_ready_ms: Math.round(performance.now()),
          fcp_ms: performance.getEntriesByName("first-contentful-paint")[0]?.startTime ?? null,
          dom_content_loaded_ms: performance.getEntriesByType("navigation")[0].domContentLoadedEventEnd,
          resources: performance.getEntriesByType("resource").length }));
        rows.push(row);
        await context.close();
      }
      console.log(JSON.stringify({ label, rows }));
    } finally { server.close(); }
  }
} finally { await browser.close(); }
