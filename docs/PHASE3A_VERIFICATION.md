# Phase 3A verification

18 December 2026 · Local regression and archived data. [API contract](INSIGHTS_API.md) · [Release verification](FINAL_VERIFICATION.md)

## Baseline and corrections

The clean local `main`, private GitHub `main` and `phase2-baseline` resolved to `36e87805e9c586a5fe4844d58d3f9cbf8bd5e82a`. The Phase 1 final commit is `78b7fe1`; `p0-baseline` resolves to `0b2c405`. The locked dependency baseline reproduced 341 backend and nine frontend tests. The browser smoke used locked Playwright with bundled Chromium. Production uses Hearth and the existing AWS region `ap-southeast-2`.

| Finding | Correction |
|---|---|
| The old snapshot summary counted 230 occupants at shelter 831 against capacity elsewhere and classified the listed-zero shelter as over capacity. | Retain all 230 in the DUSIB population. Use matched positive capacities and occupants for occupancy ratios and over-capacity classifications. Apply this to city and type totals, markers and details. Legacy S3 objects stay readable through the new projection. |
| Parsing could retain a valid count after removing an invalid filing timestamp. City classified these counts as reported without qualification. Details mixed a validated last report with a newer undated chart value. | Keep the numerical count and label the filing time unverified. City markers use a separate context-needed state. Details show the latest observed count with its own provenance. Recommendation evidence excludes malformed and future-snapshot filings. |
| About skipped the suitability sort and exact tie-break. A failed browser refresh could leave previously loaded city metrics displayed without a local warning. | Explain D-40 evidence, suitability, travel and shelter-code ordering, including the limit of rounded travel times. City and insights show retained-data warnings. Capacity displays use Unknown for missing or unusable denominators. |

## Analytical definitions

- The window is the latest seven distinct observed dates in one published snapshot, or all dates if fewer. Each shelter code and date contributes at most one observation. When duplicates occur, prefer the latest validated filing. Identical copies count once. Conflicting counts at the same filing time are ambiguous and project as unknown. Snapshot revisions of the same seven dates are evaluated separately.
- A non-negative integer count contributes to numerical reporting, including reported zero. Unreported is unknown. A validated filing has a timezone, falls on or after the observed Delhi date and is no later than the snapshot fetch. Coverage distinguishes numerical from validated counts. Completeness = shelter-nights with counts ÷ (shelters × observed nights). Persistent gap = zero numerical counts throughout the window. Intermittent = at least one count and at least one missing date.
- Known capacity coverage = sum of positive capacities where a count exists ÷ all positive listed capacity. Comparable occupancy = sum of counts at those shelters ÷ the matched positive capacity. Both ratios are null if their denominator is zero. Capacity is a listing attribute that can be zero or unavailable. The fixed cohort requires positive capacity and a validated count on every observed date.
- Exceedance = a numerical count greater than its positive listed capacity. Exactly-at-capacity counts have their own total. Repeat = at least two exceedance nights. The shelter-level denominator is the number of numerical observations compared with positive capacity. Peak ratio = peak count ÷ listed capacity and maximum excess = largest non-negative count minus positive capacity, bounded below by zero. A filing uncertainty indicator accompanies numerical observations. None of these calculations establish current space or city-wide demand.
- Filing offsets in hours use midnight beginning the next Delhi calendar date as a fixed reference. Samples must be timestamp-validated and at or after that reference. The API returns sample size, count before the reference, median, maximum and latest filing timestamp. The offset is relative to the calendar, since DUSIB does not supply an end-of-shift time or filing deadline.
- Proximity compares six static scenarios from five curated origins within 12 km straight-line reach. The production calculation calls `assess` and `haversine_m`. The nearest geolocated, nearest not ruled out and nearest complete documented match are independent minima. Distance gaps use the unrounded distances. Equal distances tie by shelter code. Recent evidence means a validated count on the snapshot's latest timestamped night if that night is within two Delhi calendar days of fetch. A separate stale flag is evaluated at request time. The browser does not persist scenario choices. A shelter's labels give reasons to clarify admission and access.

## Independent historical results

Run these commands from the repository root.

```sh
uv run --project backend python backend/eval/phase3a_audit.py
uv run --project backend python backend/eval/phase3a_audit.py --verify --benchmark
```

The reference calculates counts directly from sanitized records without production dependencies. Proximity is checked with a unit-sphere chord calculation and an independent oracle over captured label flags, using four scenarios at three landmarks. With `--verify`, it compares results against the production engine. Both snapshots agreed exactly on the checked nightly aggregates, cohort, repeated shelter codes and exceedance counts, radius populations, verdict populations, nearest codes and rounded distances, and recent-evidence counts. The proximity oracle uses labels already captured in the archive, so it validates the comparison and interpretation for the selected scenarios and shares the archive's source limitations.

The two publications are `20261217T1507-510bd2` (fetched 15:07 IST) and `20261217T1809-9e6331` (fetched 18:09 IST). Both observe 10–16 December 2026. The later revision adds five counts on 16 December and reports 334 more occupants for that date. All 1,577 numerical observations in the later publication have validated filing times.

| Night | Shelters reporting / 382 | Reported occupants | Comparable occupants / places | Above / exactly at capacity | Fixed cohort occupancy |
|---|---:|---:|---:|---:|---:|
| 10 Dec | 190 | 4,687 | 4,687 / 14,791 | 4 / 4 | 29.71% |
| 11 Dec | 190 | 4,553 | 4,433 / 14,281 | 6 / 2 | 29.24% |
| 12 Dec | 195 | 4,705 | 4,705 / 14,851 | 3 / 1 | 29.37% |
| 13 Dec | 252 | 6,121 | 5,946 / 17,094 | 8 / 4 | 29.68% |
| 14 Dec | 254 | 6,423 | 6,213 / 17,134 | 19 / 5 | 29.98% |
| 15 Dec | 251 | 6,085 | 5,880 / 16,584 | 18 / 5 | 29.80% |
| 16 Dec | 245 | 6,165 | 5,935 / 15,888 | 19 / 11 | 29.72% |

- **16 December correction.** The later snapshot has 244 comparable reporting shelters of 245 with counts. Historical comparable occupancy is **37.36%** and known-capacity coverage is **75.87%** (15,888 of 20,940 listed places). All 230 occupants without a usable denominator are from code 831. The earlier revision of the date has 240 reporters, 239 comparable reporters, 5,831 total occupants and 5,601 comparable occupants against 15,358 places.
- **Persistent reporting gaps.** 1,577 of 2,674 shelter-nights have a count (59.0%). 148 shelters reported all seven nights, 135 reported intermittently, 99 were missing throughout and 137 missed the latest night. 49 are unlocated. Among tents, 78 of 172 have no counts, and all 13 summer listings lack counts. That describes reporting for this window.
- **Pressure.** Both revisions show 19 shelters with at least two exceedances. Delhi Gate (054) exceeded its 50 listed places on 7/7 observed nights, peaking at 67 (134%, excess 17). The unlocated AIIMS footbridge tents (501) exceeded on 3/4 comparable nights and have no count on three dates. The 148-shelter fixed cohort accounts for 12,395 places. Its occupancy stayed between 29.24% and 29.98% while the full nightly reporting denominator varied. The median 16 December filing offset was 11.24 hours across 245 samples.

| Scenario and landmark | Nearest geolocated | Nearest not ruled out | Nearest complete documented match | Dated count on 16 Dec among complete matches |
|---|---:|---:|---:|---:|
| Adult woman from Kashmere Gate ISBT | 305 m (023) | 305 m (023) | 1,988 m (191), 1,684 m farther | 3 / 4 |
| Woman and child from Nizamuddin Station | 272 m (236) | 272 m (236) | 454 m (254), 182 m farther | 3 / 5 |
| Woman using a wheelchair from AIIMS | 181 m (619) | 181 m (619) | None among 223 within scope; 215 require clarification and 8 are incompatible | No complete match |
| Man seeking de-addiction support from AIIMS | 181 m (619) | 181 m (619) | 1,586 m (024), 1,406 m farther | 0 / 1 |

## Local performance and constraints

The later archive's uncompressed handler response measured 238,472 bytes. Standalone analytics JSON was 238,188 bytes and 16,419 bytes gzip-compressed locally. Across ten uncached calculations the later archive took 134–194 ms (median 148 ms). A separate local handler sample had a 252 ms first response, 6.70 ms warm 200 median and 6.29 ms 304 median (20 per warm case, snapshot and ingest reads stubbed). The caching benefit is in analysis CPU and conditional transfer. Lambda initialization, AWS I/O, network timings and actual compression in production remain unmeasured.

Seven dates and partial reporting limit comparisons. Coordinates can be approximate and 49 shelters lack usable locations. The fixed cohort describes a subset with persistent timestamped reporting. Calendar-based filing offsets cannot establish timeliness relative to a shelter's operating hours. Listing-derived suitability, including wheelchair and de-addiction checks, requires confirmation. The browser directory is capped at 1,000 shelters; aggregate denominators include the full published snapshot.

## Reproduction and verification scope

| Check | Local environment and result |
|---|---|
| Locked installs | Python 3.12.15 via uv and Node 24.11.0 with the repository locks. Reinstalled the frontend after moving aside a locked npm native binary. Browser smoke used the full bundled Chromium with `CHROME_CHANNEL=chromium`. |
| Backend pytest and Ruff | 355 passing tests. Ruff passed. Suites cover legacy projection, missing/malformed/future timestamps, capacity denominators, overlap and duplicates, equal-distance and absent matches, cache invalidation and last-known-good behaviour with moto. |
| Frontend | Nine Vitest cases, TypeScript and production Vite build passed. Shelter intelligence and map assets are lazy-loaded chunks. |
| Independent analysis | Both archived revisions agreed with the analytical reference on the checks described above. Historic evaluation results and sanitized input files were preserved. |
| Browser and axe | Passed with zero automated WCAG 2 A/AA and 2.1 AA violations on the checked screens. The Phase 2 workflow passed at 1280×800 and 390×844. Intelligence passed at 1280×900, 390×844 and 320×844, with filters, shelter detail, keyboard focus restoration, scenario selection and untouched intake confirmation. The tests cover stale responses, failed refresh, endpoint absence and an empty snapshot. Nightly and shelter-type tables stayed within local horizontal scroll regions at all three widths. |
| Review | Gitleaks and Git whitespace checks are recorded with the Phase 3A commits. No AWS, Vercel or DUSIB service calls are required for these checks. |

## Representative local browser screenshots

These captures use the sanitized 18:09 IST publication and the local fixture-backed browser. The Phase 3A API results in the browser come from the real handler.

| View | Desktop | Mobile |
|---|---|---|
| Overview | [1280 px](phase3a-screenshots/overview-1280.png) | [390 px](phase3a-screenshots/overview-390.png) |
| Pressure and evidence | [Pressure directory](phase3a-screenshots/pressure-directory-1280.png) | [Shelter detail](phase3a-screenshots/shelter-detail-390.png) |
| Scenario comparison | [AIIMS wheelchair scenario](phase3a-screenshots/scenario-1280.png) | [AIIMS wheelchair scenario](phase3a-screenshots/scenario-390.png) |

Production deployment, live data and map verification, SAM deployment validation on the original device and a live isolated referral check are deferred. They were completed in Phase 4; see [FINAL_VERIFICATION.md](FINAL_VERIFICATION.md).
