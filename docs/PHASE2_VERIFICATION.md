# Phase 2 verification — Hearth product experience

18 December 2026. Phase 1 baseline: 78b7fe1. Product approval: Hearth (direction A). This record covers a frontend-only redesign, its regression checks, deployment and observed limitations.

## Implementation and design review

| Workflow | Before | Phase 2 |
|---|---|---|
| Shell | Navy and pale blue, compact conventional prototype | Forest, linen, warm amber, editorial titles, consistent controls and a responsive four-destination navigation. Demo workspace is explicit on mobile and desktop. |
| City | Map with unclustered dots, side metrics, limited search results | Live Amazon Location map, status-composition cluster rings, co-located choices, searchable complete shelter directory, map/list and status filters, three independent coverage/occupancy metrics and source dates. |
| Details | Compact night bars and summary | Focused shelter identity, seven-night chart, labelled values/capacity and distinct missing reports, accessible report table with filing times, location source and DUSIB label disclosure. |
| Intake | Person inputs followed by pickup and static presets | Two-column desktop workflow, mobile sequence, keyboard-operable category/need choices, curated search aliases, rounded pickup confirmation and retained draft. |
| Options | Rank cards and selected action | Highlighted first contact, evidence dates and travel source, pairwise comparison, separate nearby unverified shelters, accessible request and confirmation flow. |
| Referral + caretaker | Functional simulated status, pool count and actions | Hearth timeline and simulated context, listed/empty/held/unreserved numbers, retained conflict draft, clear hold/decline/arrival actions, completed requests and release via cancellation. |

The design uses plain CSS, system sans-serif typography and Georgia editorial typography. It removes the remote font request, adds no frontend runtime dependency, and uses real existing data and real map tiles. The sole new development dependency is axe-core in the browser-test package.

D-40 and D-44–D-64 remain in force. No API, datastore, routing policy, AWS resource, historical evaluation, privacy boundary or infrastructure was changed. The exact same backend and existing Vercel project serve the application. Curated landmark search uses the existing five bundled coordinates; external geocoding/autocomplete under D-57 remains deferred.

## Regression evidence

| Check | Result |
|---|---|
| Backend regression (uv run pytest -q) | **341 passed** in 54.79 s, equal to Phase 1 baseline. |
| Backend lint (uv run ruff check src tests eval) | All checks passed. |
| Frontend TypeScript | Passed. |
| Frontend Vitest | **9 passed** in 2 files. Existing tests retain their Phase 1 baseline. |
| Production Vite build | Passed. 39 modules transformed; map library still lazy-loaded. |
| Git diff whitespace check | Passed. No separate frontend formatter is configured. |
| Secret scans | Gitleaks repository and staged-source scans reported zero leaks. |
| Expanded local browser smoke | 1280×800 and 390×844 passed. New assertions check directory filters, shelter report table, pickup confirmation, arbitrary comparison selections, blocked request without confirmation, normal/confirm-first/abstain/stale/no-eligible outcomes, conflicting suitability, nearby unverified results and final simulated capacity. |
| Accessibility | axe-core WCAG 2 A/AA and 2.1 AA rule scans showed zero violations on six fixture screens at both widths, plus a real map scan at 1440px. The CI browser smoke now runs axe assertions. |
| CI | [Hearth implementation](https://github.com/ANIRUDDH-001/warmhandoff/actions/runs/50243755787) and [co-located/outcome regression](https://github.com/ANIRUDDH-001/warmhandoff/actions/runs/50244176142) completed successfully. The [focused shelter and unobscured actions regression](https://github.com/ANIRUDDH-001/warmhandoff/actions/runs/50247467991) is tracked alongside the final documentation commit in the repository [CI workflow](https://github.com/ANIRUDDH-001/warmhandoff/actions). |

### Workflow scenarios

| Scenario | Evidence |
|---|---|
| City, name/code search, status filtering, list and shelter detail | Fixture smoke at both sizes; six-width live-data local inspection; real deployed map and co-located pair. |
| Group composition, curated landmark and confirmed pickup | Desktop/mobile fixture and live smoke with a fictional group. A changed pickup invalidates its previous confirmation. |
| Comparison and recommendation | Real deployed desktop/mobile comparison; fixtures cover recommend, confirm-first, stale/abstain and no eligible options. The selected first/second comparison options are independent of the request selection. |
| Confirmation gate and pending operation identity | Fixture request with unchecked confirmation resulted in no create, followed by explicit confirmation. Expired decision triggered a fresh search. Lost create response reused one idempotency key. Backend regression preserved enforcement. |
| Caretaker pool, version conflict, hold and extension | Fixture and live hold/save; controlled conflict, extension request/grant and simulated arrival in fixture. |
| Arrival and release | Live desktop arrival with 3 initial empty places, 1 held, then pool 2 empty / 0 held / 2 unreserved. Live mobile cancellation with pool 3 empty / 0 held / 3 unreserved. Fixture additionally checks arrival and final capacity. |
| Decline, fallback and exhaustion | Fixture state transitions and existing backend suite. Search again preserved the correct prior-referral lineage; unrelated new searches reset it. |
| Uncertain operations, offline and recovery | Fixture blocks a read to verify one in-flight request, drops create response, induces read failure and browser offline/online recovery, tests hidden-tab polling pause. No real provider outage was generated. |
| Map failure | Fixture missing key at both sizes; real mobile smoke blocked map service requests and completed the handoff through list/landmark controls. |
| Co-located shelters | Initial live regression revealed identical points could remain clustered after zoom. Corrected by checking cluster leaves and opening the corresponding directory choices. The final read-only live test selected Nizamuddin Basti near Hazrat Nizamuddin Dargah (codes 010 and 198), then filtered over-capacity and unlocated shelters successfully. |

The live workflow script passed twice, once on the first implementation and once on the final deployed build. Each bounded run created two isolated demo workspaces. One simulated referral arrived, and the other was cancelled. All four referrals closed successfully; capacity was verified using actual backend-provided pool values. No real shelter was contacted, no raw occupancy rows were modified and no paid service was introduced.

### Responsive and accessibility inspection

Actual Chromium rendered city and intake at 320, 375, 390, 768, 1024 and 1440px. At each width the document scroll width equalled the viewport width. The complete fixture workflow was exercised at 1280×800 and 390×844; this included the new chart/table, comparison and caretaker pool. Browser screenshots were inspected before adjusting the desktop intake composition, long option name layout, cluster markers, mobile navigation and the option action area.

Keyboard Enter/Escape opened and closed shelter detail and restored focus to the original directory row. Arrow navigation selected group categories in the fixture checks. The axe scans are a useful automated regression gate and do not establish full WCAG conformance. Category and suitability groups have arrow-key and tab handling, report data has a labelled table, cluster controls have non-colour count labels, and reduced-motion preferences are considered for scrolling and cluster expansion. The directory remains an accessible map alternative. Primary controls use a minimum 44px target. The real map provider's canvas itself remains a visual interaction surface.

## Screenshots

All screenshots are in [phase2-screenshots](phase2-screenshots/). The before images show the live Phase 1 app. City, shelter, intake and live-labelled images use real DUSIB data in the deployed application. Fixture-labelled images are controlled development scenarios, including blocked maps. Report coverage legitimately changed between snapshots.

| Screen | Desktop | Mobile |
|---|---|---|
| Phase 1 city | [Before](phase2-screenshots/before-city-1440.png) | [Before](phase2-screenshots/before-city-390.png) |
| Phase 2 city | [After](phase2-screenshots/city-1440.png) | [After](phase2-screenshots/city-390.png) |
| Shelter detail | [Desktop](phase2-screenshots/shelter-1440.png) | [Mobile](phase2-screenshots/shelter-390.png) |
| Intake | [Desktop](phase2-screenshots/intake-1440.png) | [Mobile](phase2-screenshots/intake-390.png) |
| Real recommendations | [Desktop](phase2-screenshots/live-recommendations-1280.png) | [Mobile, blocked tiles](phase2-screenshots/live-recommendations-390.png) |
| Real comparison | [Desktop](phase2-screenshots/live-comparison-1280.png) | [Mobile](phase2-screenshots/live-comparison-390.png) |
| Caretaker | [Desktop](phase2-screenshots/live-caretaker-1280.png) | [Mobile](phase2-screenshots/live-caretaker-390.png) |
| Referral tracking | [Desktop](phase2-screenshots/live-journey-1280.png) | [Mobile](phase2-screenshots/live-journey-390.png) |
| Arrival | [Actual simulated arrival](phase2-screenshots/live-arrival-1280.png) | [Fixture journey](phase2-screenshots/fixture-journey-390.png) |
| Cluster selection | [Real co-located shelter choices](phase2-screenshots/live-colocated-1440.png) | [Fixture map fallback](phase2-screenshots/fixture-city-fallback-390.png) |

## Performance

Controlled five-run local comparison against the archived Phase 1 baseline 78b7fe1, using the locked existing dependencies, the same sanitized report fixture, production builds, fresh 390×844 Chromium contexts and blocked remote map requests. The existing script names its inputs P0/P1; in this run they are Phase 1/Phase 2.

| Metric | Phase 1 median (range), ms | Phase 2 median (range), ms |
|---|---:|---:|
| City heading ready | 606 (421–744) | 194 (188–204) |
| First contentful paint | 476 (344–676) | 56 (52–60) |
| DOM content loaded | 419.4 (301.9–633.3) | 23.1 (22.7–23.8) |
| Resource count | 6 | 5 |

The early Phase 2 measurement followed removal of the Google Fonts request, which affects the comparison. It measures a local fixture, not WAN latency or full map rendering, and is too small to establish general performance or a mobile-device speedup. Phase 1 entry JavaScript was approximately 318.18 KB uncompressed; the final Phase 2 build was 329.18 KB (102.94 KB compressed), a roughly 3.4% entry increase. The map chunk remains separate (about 1,036 KB uncompressed, 276 KB compressed). CSS gained reusable layout/style rules. No new API polling, provider calls or backend resources were introduced by the redesign.

## Deployment and baseline

- Private repository: ANIRUDDH-001/warmhandoff; Phase 1 base 78b7fe1.
- Implementation commits: fa7bbb4 (Hearth), 8d3a5c9 (co-located selection and outcome tests), 8457cee (focused detail, keyboard focus restoration and unobscured comparison actions).
- Frontend: [WarmHandoff](https://warmhandoff.vercel.app). Git-driven Hobby deployment served the locally verified entry asset. The final deployed entry asset was index-3_9-tFMO.js, matching the final local build. The final read-only map check and both isolated live referral workflows passed again. Final desktop/mobile screenshots were recaptured from this deployment.
- Backend remains on the existing Phase 1 AWS deployment. No SAM deployment, external provider setup, paid service or plan upgrade was needed.
- Existing historical tags pre-p0 and p0-baseline are preserved. The Phase 2 tag is created after final CI and deployment verification.

## Known limitations and approval gate

- Historical occupancy and simulated holds cannot establish real-world availability or admission. External caretaker integration is outside this phase.
- Landmark search covers the existing curated records and spelling variants. Remote autocomplete will require separate provider work.
- Server travel times are rounded before transmission. Comparison determines the first differing transmitted ranking factor; if every displayed factor ties, the exact unrounded time versus shelter-code tie-break is unavailable to the frontend. D-40 is preserved, and the UI explains that boundary.
- Shelter place-count conflict recovery retains the edit and reloads the authoritative pool. A further concurrent update may require another explicit save, as enforced by the existing server.
- The test matrix verifies actual Chromium desktop/mobile viewports, not a physical low-end Android device or every assistive technology. Slow real WAN, full keyboard-only main-flow review, screen-reader testing, exhaustive browser coverage and live provider outage were not independently validated. Fixture and backend regression cover recovery states, including expiration and stale search; live smoke does not deliberately wait for expiry.
- Map dot statuses have an equivalent textual directory. Map cluster rendering depends on real tile/provider availability and degrades to the list.

The only Phase 2 deviations from the creative mockup are the use of system fonts, a desktop shelter detail pane with a focused mobile view, and a searchable curated pickup list without new remote lookup. The design identity, evidence safeguards and simulated boundaries remain as approved.

Phase 3 is approval-gated. The next implementation order is focused operational intelligence (4–7 h), then a bounded multi-group allocation explorer (7–12 h), followed by optional field-accessibility improvements (4–8 h). Reserve 3–5 h for submission, video and final deployment verification. The core product is approximately 80–85% complete against the prioritized hackathon scope, with Phase 3 and submission still outstanding.
