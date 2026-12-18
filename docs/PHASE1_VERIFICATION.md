# Phase 1 engineering verification — 18 December 2026

## Independent baseline

The clean `main` checkout and `p0-baseline` both resolved to `0b2c405199c579e6f20729ff51634dd7a9694d40`. The annotated historical rollback tag `pre-p0` has tag object `a75514caaa7ab00488f58599db65fe68b387fe24` and peels to commit `5d542308ee497b857763f0ae8aa47a20f17d47b6`, matching the handover. Neither tag was moved.

| Check | Executed P0 result | Phase 1 local result |
|---|---|---|
| Python locked dependency install | `uv sync --locked` succeeded (31 packages) | Succeeded (32, including locked Ruff) |
| Backend lint and pytest | clean; 328 passed | clean; 341 passed |
| npm locked install / audit | 100 packages, zero vulnerabilities reported | locked frontend retained; Playwright installed independently |
| TypeScript / Vitest / Vite | passed; 5 tests; build succeeded | passed; 9 tests; build succeeded |
| gitleaks | 45 commits scanned, zero findings | staged source changes scanned, zero findings |
| Evaluation | P0 addendum regenerated to a temp file, exactly identical to committed addendum | frozen original unchanged |
| SAM | existing stack `UPDATE_COMPLETE` | `sam validate --lint` and `sam build` passed |
| Browser fixtures | historical P0 runs described in AWS checklist | Chromium 1280×800 and 390×844 passed; fixture-backed service |

The broad untracked-directory secret scan included ignored dependencies and local configuration and reported findings; the repository/history and staged-source scans are the relevant checked-in security gates. No ignored local configuration was staged. There was no separate Python dependency vulnerability scanner in the baseline.

### Executed production P0 checks

- Vercel returned HTTP 200. API `/health` returned `ok=true`, `/city` returned snapshot `20261218T0909-fd9bc9`, last observed night 17 December.
- The AWS CLI profile authenticated and the selected Region was `ap-southeast-2`. The project was FREE and ACTIVE, with 178.95 USD in reported remaining credits at the time of the read. Lambda concurrency and unreserved concurrency were both 10.
- Updated `scripts/p0_live.py` uses at most five concurrent requests, performs no ingestion, and attempts cancellation of the isolated test referrals when done.
- Actual P0 run: 20 same-key creates → one 201, nineteen 200, one referral and one requested event. Changed body → 409 `idempotency_conflict`; different key for same decision → 409 `decision_used`; cross-workspace read → 404. Capacity save with stale version → 409; repeat hold → 409. Five simultaneous holds for two places → two held, three `not_enough_places`. No 429/503 retries. 66 total HTTP responses, including expected validation failures and cleanup. These actions were simulated.

## Residual audit

| Finding | Status and implementation | Verification / limits |
|---|---|---|
| B1 marker loss | Confirmed. Expiry verifies attempt and exact deadline before a transition. Reconciliation retains a current unresolved obligation and advances a durable bounded cursor past failed items. | Injected Busy, Conflict and DynamoDB throttling; successful expiration followed by failed marker deletion; repeated replay and failed-marker starvation regression. AWS scheduling was not fault-injected. |
| B2 incomplete sweep | Confirmed. A transactional `HOLD#<code>#<rid>` marker accompanies holds and extensions and is deleted on release/arrival. A shelter-specific query checks the active total against a consistent versioned pool. Legacy/mismatched state uses at most ten pages of 200 history rows and fails closed if incomplete. | New and legacy holds beyond 205 historical records, existing capacity races; query complexity depends on active holds rather than total history for indexed shelters. |
| B3 publication | Confirmed. Per-cell timestamps compare on overlapping nights; loss of previously timestamped evidence or failure to read the previous snapshot rejects a publication. Semantic hash includes all shelter facts, including names, labels, types, counts, timestamps and coordinate provenance. Snapshot object identity includes semantic hash. | Regression under advancing global frontier, existing ingest tests. DUSIB exposes no revision IDs. A changed count with the same timestamp can be a correction but cannot be independently verified; it remains historical evidence. |
| B4 search again | Confirmed. Explicit search-again navigation retains last referral and pickup; server binds exclusions to identical normalized intake, workspace, snapshot and an absolute one-hour lineage window. New evidence or changed intake resets exclusion. Repeated fallback/refresh inherits prior exclusions. A separate new-referral entry clears the lineage. Evidence freshness remains city-wide, even when candidates are excluded. | Direct workspace/intake/time/snapshot tests and browser fixture for exhausted options and an independent new intake. |
| B5 ranking/routing | Confirmed short-list truncation. Ranking keeps D-40 (evidence group, explicit suitability, travel time, code). Incomplete matrices, invalid duration/distance or service errors use straight-line estimates, with a visible travel source. | Domain test for short router results and unchanged historical addendum; no threshold experiment. |
| B6 client identity | Confirmed. Single-flight volunteer initialization; creation identity and request body persisted in session storage for uncertain responses and reloads. Session expiry requires an explicit workspace reset. Reads and keyed creation have bounded retry on 429/503/network, while unkeyed mutations refresh state after errors before further actions. | Four Vitest regressions plus browser lost-response replay with identical key. Cross-tab simultaneous first-use remains a limitation. |

## Measurement protocol

`python scripts/benchmark.py <api> <frontend> 5` creates one fictional volunteer/caretaker workspace, sequentially measures five identical request cycles and terminally declines each fictional referral. It sends at most one in-flight request, no DUSIB fetches. End-to-end timing includes network and JSON/HTML body transfer. Each observed range's maximum is also the empirical nearest-rank p95 with five observations. This is reported as the upper endpoint of the range; it is insufficient to establish a stable population p95. p99 is not estimated. HTML timing measures document transfer; the separate local browser experiment below measures readiness and first paint.

| Endpoint | P0 median ms | P0 min–max ms | P0 body bytes |
|---|---:|---:|---:|
| Frontend HTML | 386.1 | 173.1–497.8 | 1,004 |
| City | 1,150.1 | 1,055.1–1,362.3 | 99,763 |
| Shelter | 625.6 | 609.4–756.8 | 1,177 |
| Options | 1,049.9 | 922.8–1,216.8 | 5,898 |
| Referral create | 885.4 | 762.9–1,019.6 | 5,402 |
| Referral read | 686.0 | 613.8–1,098.4 | 5,402 |
| Referral list | 835.2 | 650.7–1,056.3 | 5,056–25,024 |
| Caretaker list | 906.0 | 647.9–1,104.6 | 5,257–25,225 |
| Simulated decline | 732.7 | 658.6–839.3 | 5,540 |

P0 benchmark 47 requests (45 measured cycle calls and two session requests), all successful. The live run is for engineering comparison, with no claim of capacity at larger traffic levels.

### After deployment (same five-cycle workload)

The Phase 1 run also returned 47 successful responses; zero errors or timeouts. The same city snapshot payload size was observed. Values below are direct observations of sequential internet requests, independently timed from the same machine.

| Endpoint | P0 median ms | Phase 1 median ms | Phase 1 min–max ms |
|---|---:|---:|---:|
| Frontend HTML | 386.1 | 449.7 | 159.1–532.5 |
| City | 1,150.1 | 1,259.2 | 975.1–1,727.5 |
| Shelter | 625.6 | 800.4 | 613.8–849.8 |
| Options | 1,049.9 | 972.5 | 874.2–1,009.1 |
| Referral create | 885.4 | 836.9 | 720.0–1,025.1 |
| Referral read | 686.0 | 816.1 | 603.5–888.4 |
| Referral list | 835.2 | 853.8 | 658.7–1,205.1 |
| Caretaker list | 906.0 | 788.9 | 724.3–1,063.7 |
| Simulated decline | 732.7 | 731.6 | 624.3–856.2 |

Median options, creation and caretaker listing were lower during this run; several other medians increased. The observed ranges overlap materially, so these samples do not establish a general latency improvement. The targeted improvements are bounded query work, lower idle polling frequency and conditional payload transfer. A deployed `/city` GET returned `ETag`, `Cache-Control: public, max-age=60, must-revalidate` and `X-Request-Id`; a matching conditional GET returned 304 with zero body bytes, versus 99,763 bytes in the unconditional benchmark. End-to-end timing includes network variability and may include cold invocations.

Backend changes deployed successfully through SAM to the existing stack, with no resource replacements. Frontend deployment returned the identical entry JavaScript asset hash (`index-CQzf4jMr.js`) as the verified local build. Engineering commit `b795c3c` was pushed to private `main`, with [CI success](https://github.com/ANIRUDDH-001/warmhandoff/actions/runs/50222929240). The historical baseline and rollback tags remain intact.

### Browser verification after deployment

The local fixture smoke covers shelter search and details, map fallback, intake, shelter-bound confirmation, expired decision refresh, lost create response using the same key, stale pool edit, hold, extension, simulated arrival, pagination, declined fallback and exhausted-option search preserving referral lineage. A controlled blocked read checks that simultaneous focus refreshes do not overlap; a failed read followed by recovery verifies the offline banner clears. Both viewport runs passed. The optional `scripts/e2e/live-smoke.mjs` then passed 1280×800 and 390×844 against the deployed application, using two fictional isolated workspaces and cancelling each test referral after its simulated hold. An initial browser run timed out on the create navigation before recording a completed flow; the retry waited for the recommendation heading before applying confirmation and passed both flows. Live mobile intentionally blocked map tiles; the fixture independently verifies the accessible map-unavailable state. No external-service outage or real shelter admission was induced.

For the controlled initial-load experiment, the frozen P0 tag was archived into a temp directory and built with its locked dependencies; Phase 1 was built to a separate temp directory. `scripts/e2e/frontend-load.mjs` served both builds locally, used the same sanitized city fixture, disabled remote map requests and opened five fresh 390×844 Chromium contexts per version. This tests cold browser caches under local fixture conditions, not WAN or full map-tile loading.

| Readiness metric | P0 median (range) ms | Phase 1 median (range) ms |
|---|---:|---:|
| City heading ready | 297 (275–331) | 273 (255–293) |
| First contentful paint | 216 (196–256) | 204 (184–220) |
| DOM content loaded | 161.1 (150.9–204.4) | 158.0 (139.7–163.2) |
| Resource requests before city readiness | 6 each | 6 each |

The local median differences are modest and ranges overlap. The verified entry bundle grew from 313.65 KB to about 318.18 KB uncompressed JavaScript in the final Phase 1 build; the map chunk remains lazy-loaded. No broad frontend speedup is claimed.

### Backend execution and external routing telemetry

Read-only CloudWatch Logs queries over the two benchmark time windows recovered five request-level durations per endpoint, except the P1 city window also included two conditional-cache probes. Handler duration is the in-process millisecond measurement, separate from internet transfer, Lambda initialization and gateway overhead.

| Endpoint | P0 handler median ms | P1 handler median ms |
|---|---:|---:|
| City | 4 (n=5) | 6 (n=7) |
| Shelter | 0 | 0 |
| Options | 243 | 276 |
| Referral create | 157 | 143 |
| Referral read | 8 | 9 |
| Referral list | 9 | 11 |
| Caretaker list | 38 | 18 |
| Decline | 34 | 33 |

For a separate bounded post-deployment Lambda REPORT sample (from 04:13:30 UTC), 85 reports without an initialization field had median execution 18.94 ms (1.41–653.07), while two cold reports had median execution 773.43 ms (696.95–849.91) and median initialization 377.92 ms (371.98–383.85). These are heterogeneous routes, so cold/warm comparisons are descriptive, and the cold sample is too small for inference. Eight structured Amazon Location routing entries had median 196.5 ms (164–583). The provider's latency is included in options handler duration. These observations establish the measurement path and avoid attributing network variation to code changes.

### Polling and payload impact

Nominal ten-minute foreground sessions, ignoring startup and user-triggered refreshes: active referral every 4s → 150 reads in either version; terminal referral every 60s → 10 versus 150; idle referral list every 60s → 10 versus 60; idle caretaker every 12s → 50 versus 150. These are calculated request budgets at configured intervals, not measured usage. Slow fetches extend the interval because the next timeout starts only after the current request settles. Hidden or offline views suppress new polling until focus/connectivity returns. Public snapshots use a 60-second HTTP cache and an ETag for the actual response, permitting 304 with zero response body on an unchanged representation. Private workspace responses remain `no-store`.

**Measured fixture polling:** `node scripts/e2e/polling-benchmark.mjs` opened active and terminal referrals in two fresh local browser contexts for 60 seconds after their initial read. The active view made 14 subsequent reads, and the terminal view made one subsequent read (P0 configured expectation of 15 for either state). The expanded smoke also passed a real browser offline/online round trip and a controlled hidden tab interval with zero additional reads. This count is a controlled browser measurement; it is independent of AWS request usage.

## AWS usage and boundaries

Observed stack inventory: three Lambda functions, one HTTP API/stage, one on-demand DynamoDB table, one S3 bucket, two recurring Scheduler jobs and one expiry schedule group, IAM roles and three log groups. Session signing key is an external SSM SecureString. The stage config was 20 rps and burst 40, no route overrides. A 24-hour AWS/Lambda Invocations metric query returned no datapoints for all three physical function names; observed invocation volume and cold-start distribution are therefore unavailable from that read.

The fixed hourly global options ceiling is 300 requests, and each workspace may make ten in a fixed minute. Session creation has a global ceiling of 30/minute. Expensive routing is limited to at most eight destinations; new anonymous sessions cannot bypass the global options ceiling. The fixed window can allow boundary bursts, so stage throttling remains important. This controls usage and does not establish identity or bot detection. A sustained worst-case 300 options/hour for 24 hours is 7,200 options and at most 57,600 routed destinations/day; that is a ceiling calculation, not a recommended workload. A demo workload of 10 volunteers each making six searches/day uses 60 options and at most 480 destinations/day. No long-term route-result caching was introduced.

At 30 days, recurring ingest (3h) schedules about 240 invocations and reconciliation (5m) about 8,640 before retries. Each create/hold/extension creates one one-time schedule. Other cost drivers include Lambda/API requests and duration, DynamoDB transactional read/write operations, Amazon Location destination and tile requests, S3 storage/requests, and CloudWatch log ingestion. Three-day log and demo data TTL, 30-day S3 lifecycle, Scheduler auto-delete and the existing budget remain. TTL deletion is asynchronous. No new services or paid monitoring were added. Teardown continues to depend on removing one-time schedules, bucket contents and the stack; teardown remains deferred.
