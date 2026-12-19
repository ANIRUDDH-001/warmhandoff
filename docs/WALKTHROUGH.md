# Walkthrough: how WarmHandoff works

Written so either teammate can explain any part in an interview. Follow one request from the DUSIB page to the volunteer's screen.

## 1. Getting the data (ingest)

`backend/src/warmhandoff/ingest/`

- **Fetch** (`pipeline.fetch`): one GET of DUSIB's occupancy report, at most every 3 hours. EventBridge Scheduler runs the ingest Lambda (`rate(3 hours)`, flexible 15-minute window, one retry).
- **Sanitise** (`sanitise.py`): caretaker and agency names and phone numbers are removed *before* anything is stored or logged. Raw HTML never goes to S3 or git.
- **Parse** (`parse.py`): each cell says "Reported by … On … At …". We keep the count and the report time, never the reporter.
- **Validate** (`validate.py`): totals must match the page, the denominators must add up, and timestamps must be plausible. If validation fails, the old snapshot stays live (last-known-good) and the failure is surfaced in the app as an amber dot on "Latest DUSIB report".
- **Publish** (`pipeline.run`): write the snapshot to S3, then move a `CURRENT` pointer in DynamoDB with a conditional write. Readers either see the old snapshot or the new one, never half of one.

Four separate times are kept and shown:

| Time | Meaning |
|---|---|
| `observed_night` | The night the count describes (e.g. 16 Dec) |
| `reported_at` | When the shelter filed that count (per cell) |
| `page_generated_at` | When DUSIB built the page; it equals request time, so we never treat it as freshness (D-24) |
| `fetched_at` | When we fetched it |

**Coordinates.** Taken from DUSIB detail pages, with swapped lat/lng fixed. Shelters with no coordinates were geocoded once with Amazon Location (`IntendedUse=Storage`, score ≥ 0.6, inside Delhi) and are labelled "location approximate" on option cards, referral pages and the shelter panel (not on map markers). The 49 shelters still without a location are counted but never ranked by distance (D-23).

## 2. The city view (`GET /city`)

The app reports occupancy **only among shelters that reported** (e.g. 38% = 5,831 people in 15,358 places across 240 shelters). Coverage is shown separately: shelters that did not report are hatched as *unknown*, never counted as empty. Over-capacity shelters and silent shelters get their own counts.

## 3. Deciding where to go (`POST /options`)

`backend/src/warmhandoff/domain/` contains pure, deterministic code with no AI.

1. **Suitability** (`suitability.py`) checks hard constraints, using only the shelter's explicit DUSIB label.
   - Each shelter gets `yes` / `unknown` / `no` for every person in the group. The group stays together, so one `no` rules the shelter out.
   - A missing label means *unknown* ("ask when you call"), never *eligible*.
   - A ground floor never implies wheelchair access.
2. **Evidence tier** (`ranking.evidence`) records how fresh a shelter's report is.
   - **A**: reported for the latest night.
   - **B**: only an earlier report.
   - **C**: no report at all.
   - "Had room" means capacity minus the last count is at least the group size.
   - Recent over-capacity is flagged separately.
3. **Shortlist, then route.**
   - Nearest suitable shelters by straight line: up to 8, within 12 km.
   - One Amazon Location route-matrix call then gives road travel times for the shortlist only, which keeps costs down.
   - If routing fails, the app falls back to a labelled straight-line estimate.
4. **Rank.** Evidence group comes first: A with room, then B with room, then reported but full, then silent. Within a group, a shelter whose label says it suits everyone comes before one whose suitability is unknown; travel time comes last. The top 5 are shown; the rest are listed as "set aside", each with its reason.
   - Suitable shelters *nearer* than the first option that have no report showing spare beds last night are returned separately as `unverified_nearby` (up to 3): worth a call, never "available" (D-41).
   - A group-aware alternative ranking (`suit_tolerance_m`) exists but is off: it failed the replay's adoption rule (D-40, `docs/RESULTS.md`).
5. **Outcome** (D-25):
   - **Recommend**: #1 is tier A with room and suits everyone.
   - **Confirm first**: #1 is tier A with room, but someone's suitability is unknown. Shown in amber.
   - **Abstain**: no suitable shelter reported room on the latest night. The app says so plainly and lists shelters worth calling.
6. **Saved decision.** The server stores the options it just worked out (a `DEC#` item, 15 minutes, same workspace) and returns a `decision_id`.
   - A referral is created from `decision_id` + the chosen option's position, never from option data sent by the browser. A forged or edited option list cannot become a referral.
   - After 15 minutes the decision expires and the app asks the volunteer to search again with the latest data.
   - The intake has no free-text field (D-30): only categories, needs and a rounded pickup point.

## 4. The handoff (referrals)

`backend/src/warmhandoff/referrals.py` stores everything in one DynamoDB table, keyed by workspace.

```
REQUESTED ──hold──> HELD ──arrived──> ARRIVED
    │                 │  └─extension requested/granted─┘
    ├─declined──> DECLINED ─┐
    ├─timeout───> EXPIRED  ─┼─fallback──> REQUESTED (next option)
    └─cancel────> CANCELLED ┘
```

- **Unknown suitability needs a call first.** If the chosen shelter's listing doesn't say whether it takes someone in the group, the volunteer must tick "I called and the shelter confirmed…". The server refuses the request (`confirm_suitability`) without it, on create, on fallback to the next option, and again on hold. The confirmation is stored in the audit event and shown to the caretaker.
- **One place count per shelter.** Each shelter has one pool per workspace: `free` (empty beds, including ones held for WarmHandoff), `held`, `available = free − held`, and a `version`.
  - The caretaker sets `free` once; every request card for that shelter shows the same numbers.
  - A save sends the version it was shown. If a hold or another save happened in between, it is refused (`pool_changed`) and the card reloads. `free` can never be set below what is held (`below_held`).
  - Earlier, saving the count from a second card could silently re-open beds a first card had just held. Regression test: `test_stale_place_count_cannot_reopen_a_held_place`.
- **Holds cannot oversell.** A hold moves places from `available` to `held` in a DynamoDB transaction with the condition `available ≥ group size`. Arrival removes them from both `held` and `free`; cancel, decline or expiry returns them to `available`.
- **Live race tests** (`scripts/p0_live.py`, run against production 17 Dec):
  - 20 parallel creates with one idempotency key → 1 referral.
  - 8 parallel holds for 3 places → 3 held, 5 refused.
  - A stale place count re-sent after the holds → refused (`pool_changed`).
  - After cancelling everything the pool is back to 3 free, 0 held.
- **Timeouts.**
  - Every open state has an `expires_at`. Every read and write checks it, so a late reply is refused even if no job has run yet (lazy expiry).
  - A one-time EventBridge Scheduler schedule also fires the expiry Lambda as a backstop, and deletes itself afterwards.
  - DynamoDB TTL only cleans up old items after 3 days.
- **Arriving after the hold ends.** If the trip is longer than the hold, the referral page warns about it and offers "Ask for 15 more minutes".
- **Retries are safe.** `POST /referrals` needs an `idempotency-key`. The key is written in the same transaction as the referral (condition: key not seen), so two simultaneous retries cannot both create one; the loser gets the existing referral back. The app keeps the same key after a network or 5xx error, so tapping the button again is safe. Under a burst the account's 10-way Lambda limit can make API Gateway return 503 (seen live: 7 of 20 parallel calls, matching 7 Lambda throttles); those calls never reach the code, and retrying them returns the one referral.
- **Audit.** Every transition appends an event: who did it, when, and `simulated: true` for anything done in the shelter view. The journey timeline is drawn from these events.

## 5. Sessions and isolation

`backend/src/warmhandoff/auth.py`

- `POST /sessions` creates a new workspace and returns a short-lived HMAC-signed token with the role *volunteer*. The signing key lives in SSM Parameter Store.
- `POST /sessions/caretaker` returns a *caretaker* token for the same workspace; this powers the simulated shelter view.
- Every item is keyed by workspace, so two judges testing at the same time never see each other's referrals.
- "Demo workspace" in the header starts a fresh workspace.
- Tokens are stateless and last 12 hours. There is no per-token revocation; rotating the SSM key revokes every token at once (red-team F-13). A leaked token reaches only its own anonymous, fictional workspace.
- Rate limits (D-77): per source (the gateway-provided source IP, stored only as an HMAC per time window), then per workspace, then globally, so one client cannot lock out everyone else.

## 6. Frontend

`frontend/src/`

- **Stack:** React + Vite + TypeScript with plain CSS tokens from the approved v3 design (D-27). Maps use maplibre with Amazon Location tiles; the key is restricted to tiles and our origins (D-26).
- **Pages:**
  - `City`: map, occupancy, coverage, four times.
  - `Intake`: up to 8 people; needs are yes / no / don't know.
  - `Options`: verdict, ranked cards (arrow keys move the selection), set-aside list.
  - `Referral`: countdown, timeline, fallback.
  - `Caretaker`: simulated view.
  - `About`.
- **States covered:** loading, empty, abstain, error with retry, offline banner, timeout, no more options, arrival after the hold ends, 404.
- **Layout:** on screens ≤ 899 px the map moves on top, a bottom tab bar replaces the nav, and the main action is pinned to the bottom.

## 7. AWS resources (`backend/template.yaml`)

| Resource | Use |
|---|---|
| API Gateway HTTP API | Public API; CORS limited to the production Vercel origin (local development uses the Vite proxy); throttled at 20 rps, burst 40 |
| Lambda: Api, Ingest, Expiry | Python 3.12; no reserved concurrency (the account limit is 10) |
| DynamoDB (on-demand) | Snapshot pointer, shelter facts, referrals, events, place counts |
| S3 | Sanitised snapshots; a lifecycle rule removes superseded snapshots after 30 days |
| EventBridge Scheduler | 3-hourly ingest plus one-time expiry backstops |
| Amazon Location | Route matrix (server), map tiles (browser key), one-off stored geocodes |
| SSM Parameter Store | Session signing key |
| CloudWatch Logs | 3-day retention |

Spending controls: the free plan with credits, an AWS Budgets alert, throttling, short log retention, and routing only for the shortlist. Bedrock was never enabled (D-06); the released app uses no generative AI.

## 8. Testing

- `backend/tests`:
  - Parser and validator on fixtures.
  - Suitability and ranking rules.
  - The referral state machine, including concurrency and expiry.
  - API shape and privacy.
- Frontend unit tests (Vitest): formatting helpers and the API client's session and retry rules.
- Backend total at release: 504 tests (`docs/FINAL_VERIFICATION.md`).
- **Historical replay** (`backend/eval/replay.py`, results in `docs/RESULTS.md`):
  - Replays 6 past nights at 23:00 IST using only report cells filed by then. `tests/test_replay.py` rewrites every later cell and checks that no pick changes, so the future cannot leak in.
  - Each pick is scored by that night's own report: spare beds, full, or no report. A report is not an admission, so "spare beds" never means "would have been accepted".
  - Compares the ranking with three simple baselines, and a candidate change on separate dev and test nights, using rules fixed in code before the test run.
- **Reference evaluation** (`backend/eval/reference_eval.py`, results in `docs/REFERENCE_EVAL.md`):
  - `eval/reference.py` is a second implementation of the suitability, room and outcome rules, written from the original design spec. It never imports production's suitability code, so production is not used as its own answer key. Where the spec is open it accepts a set of answers instead of guessing one.
  - `eval/golden_suitability.csv` holds expected verdicts written by hand from real DUSIB names and invented adversarial ones (for example "Ladies Park Road (Men)").
  - Every disagreement is classed: *unsafe* (production says suits without evidence), *excludes* (hides a usable shelter), *conservative* (asks to confirm what the spec settles).
  - `tests/test_reference.py` and `tests/test_boundaries.py` hold the golden checks and hand-written edge cases (exactly full, filed at the cut-off, 12 km, missing capacity or coordinates, ties).
  - Limitation: the same builder wrote both implementations and the golden table, so a shared misreading of the spec would not be caught.
- CI (`.github/workflows/ci.yml`): gitleaks, backend tests, frontend type-check, tests and build. The pre-commit hook runs gitleaks and the tests before every commit.
- Live checks against the deployed stack: `scripts/p0_live.py` (concurrency) and the Playwright scripts in `scripts/e2e/` (referral flow on desktop and mobile, error and offline states, map fallback with the Referer stripped). Results are in `docs/AWS_CHECKLIST.md`.

## 9. P0 hardening (18 Dec): what changed and how to explain it
Full detail: decisions D-44 to D-57 and [P0_VERIFICATION.md](P0_VERIFICATION.md); the resulting contracts are in [ARCHITECTURE.md](ARCHITECTURE.md). In short:
- **Suitability:** a de-addiction need is never met by a men's label. Wheelchair access is never inferred from a "Handicapped" label or a ground floor. Both stay "unknown" and need confirmation.
- **Retries are safe:** the same Idempotency-Key with the same request returns the same referral for 24 h, even after the recommendation expired. A changed request with the same key is refused. One recommendation can start only one referral.
- **Beds can't be double-counted:**
  - every pool edit carries the version the caretaker started from;
  - counts are bounded by capacity;
  - holds, releases and arrivals are conditional writes in one transaction.
- **Explicit states:** an allowed-transition table; fallback starts a clean attempt and only while the recommendation is fresh (60 min, same DUSIB night).
- **Expiry survives failures:** a DUE marker is written with every deadline. A 5-minute reconciler expires what a lost schedule missed, and reads expire overdue referrals anyway.
- **Snapshots never go backwards:** an older night, an older report frontier or a partial page is rejected.
- **Confirmation is enforced by the server, and labelled simulated:** unknown suitability and weak capacity evidence each need a recorded, shelter-bound (simulated) confirmation.
- **Evidence:** `docs/P0_VERIFICATION.md` (328 tests; live AWS checks) and `docs/EVALUATION_ADDENDUM_P0.md`.

## 10. Phase 1 engineering (18 Dec)

### Architecture and responsibility boundaries

```mermaid
flowchart LR
  V[Volunteer / simulated caretaker browser] -->|HTTPS, role-scoped session| A[HTTP API + Python Lambda]
  A -->|versioned writes and consistent reads| T[(DynamoDB)]
  A -->|published snapshot| S[(Private S3)]
  A -->|shortlisted destinations only| L[Amazon Location]
  A -->|deadline schedule| E[EventBridge Scheduler]
  E --> X[Expiry Lambda]
  X -->|conditional transition and release| T
  D[DUSIB public report] -->|3-hour ingest| I[Ingest Lambda]
  I -->|sanitize, validate, immutable snapshot| S
  I -->|compare-and-swap CURRENT| T
```

Frontend manages transient interaction state, timers and recovery. API validates role, request shape and workspace, then calls a deterministic decision engine or state machine. The storage layer is responsible for atomic capacity and audit updates. The ingester independently controls which historical snapshot becomes the city source. Scheduler provides redundant recovery; Lambda lazy expiry guards every mutation even while Scheduler is delayed. The decisions are explainable without model inference.

### Low-level storage and read paths

| Key pattern | Access pattern / consistency |
|---|---|
| `CURRENT / SNAPSHOT` | Published snapshot pointer; conditional version protects competing ingestion runs |
| `WS#ws / REF#rid` | Strongly consistent point read; workspace-scoped cursor pages ordered by immutable referral key |
| `WS#ws / DEC#id` | Immutable decision, 15-minute explicit deadline |
| `WS#ws / DECREF#id`, `IDEM#key` | Create locks and request hash; stored in the same transaction as referral |
| `WS#ws / POOL#code` | Shared simulated place count; optimistic version controls edits |
| `WS#ws / HOLD#code#rid` | Strongly consistent shelter-specific active hold index; transactional with the referral, pool and expiry marker |
| `WS#ws#REF#rid / EV#timestamp#suffix` | Append-only audit, chronological key order |
| `DUE / deadline#ws#rid#attempt` | Deadline query, globally ordered; reconciler cursor advances in bounded batches |
| `QUOTA#action#scope / window` | Atomic fixed-window usage counter with TTL cleanup |

The common capacity edit or confirm reads only the target pool and its active hold index. It checks the pool version again and the sum of indexed held places. Pre-Phase-1 holds have no index; if the total does not match, the store queries workspace history for compatibility, capped at ten DynamoDB pages. It refuses a mutation if completeness cannot be established. All new holds, releases and arrivals update the index in the same transaction as the referral and pool. Index consistency does not replace the conditional `available >= places` capacity invariant. Work per indexed shelter grows with active holds, not past terminal referrals; each marker is compact, and every write still adds one transactional item. This is a material access-pattern improvement without a secondary index or new service.

### API pagination and recovery

- `GET /referrals?limit=50&cursor=...` and `GET /caretaker/referrals?limit=50&cursor=...` return `referrals`, `server_time`, `next_cursor` (null at the end). Caretaker also returns relevant workspace pools. The bounded page limit is 1–100. Stable ascending referral-key order replaces the old in-memory date sort. The browser offers Next page and First page. New records inserted before a cursor become visible when revisiting the first page. Deleting the cursor's former record is safe because its immutable key still identifies the position. A DynamoDB cursor can lead to an empty final page.
- `GET /referrals/{id}/events?limit=50&cursor=...` returns chronological `events` and `next_cursor`. The normal journey detail continues to include its short audit timeline. The cursor is signed with a separate page context, workspace and collection scope. Other roles, workspaces or malformed tokens receive 400. Strongly consistent pages are independent reads, so a paginated result is not a frozen snapshot of concurrent changes.
- Request errors include a correlation identifier when the gateway provides one. 400 indicates an invalid request/cursor; 401 an invalid or expired role/session; 404 missing or inaccessible record; 409 stale or conflicting state; 429 window exhaustion; 503 transient contention/availability. Rate-window exhaustion supplies `Retry-After`; public GET responses may return 304. Private data remains `no-store`.
- The client retries reads and idempotency-keyed referral creation only, at most two retries within a 20-second overall deadline. It preserves the exact logical creation request after an ambiguous response and reload. A non-idempotent mutation waits for a subsequent read before enabling another uncertain action. Requests authenticated in expired sessions return a clear recovery state requiring a new workspace. The polling hook coalesces refreshes, cancels on exit, waits for settlement, uses backoff with jitter and pauses hidden/offline browsing.

### Failure and concurrency model

The state machine and capacity invariants in §4 remain in force. Every initial reply, hold or extension deadline is committed with its DUE marker. Reconciliation verifies both attempt sequence and exact deadline and retains unresolved markers. A persisted continuation advances beyond a failed marker and wraps at the end. Duplicate invocations see terminal or superseded obligations and repeat deletion safely. Conditional writes protect against late expiry racing with a transition. DynamoDB TTL is eventual cleanup.

Snapshot publication hashes all suitability-relevant facts and compares per-cell filing timestamps across overlapping shelter-nights. An older or disappearing previously timestamped cell rejects the publication even when the newest global report advances. Older nights outside the new report window can roll off. When stored previous evidence cannot be retrieved, ingestion retains the current pointer. This deliberately favors historical consistency under ambiguous upstream revisions. An exact same-time count correction remains possible because DUSIB has no revision identifier.

Amazon Location routing uses short deadlines and no SDK-level retries; invalid, missing or misaligned route cells fall back to a deterministic labelled estimate. The order remains evidence group, suitability label, travel time and shelter code. Expensive options searches carry workload quotas. Anonymous session creation is limited globally; rotating anonymous workspaces still shares the global options cap. Abuse protection is limited by the absence of real authentication and the stage-level throttles.

The privacy boundary is the verified workspace and role. Public occupancy data can be cached for 60 seconds with response ETags; the private API never shares case data in public caches. Raw request paths, intake, tokens, contact details and pickup traces do not enter routine logs. Structured endpoint names, error category, request identifier and durations support investigation with existing CloudWatch retention. There is no real caretaker integration or genuine reservation. The design is intentionally a small serverless decision and simulation tool; DynamoDB single-partition hotspots, 10 Lambda concurrent invocations, provider latency, quotas and the external reporting cadence impose real limits. See [Phase 1 verification](PHASE1_VERIFICATION.md) for measurements and documented limitations.

## 11. Phase 2 — Hearth product experience

Hearth is the approved product design. The React routes and shared plain-CSS design system use a forest and linen palette, editorial headings, consistent interaction states, desktop navigation and mobile navigation with a clear simulated shelter view. Maps remain lazy-loaded and use the real Amazon Location tile provider.

- City uses actual public occupancy evidence. The three independent metrics are historical occupancy among reporting shelters, report coverage and capacity coverage. Status flags partition the shelters into latest report within/over listed capacity, earlier-only and missing seven-night reports. Cluster rings show counts for those mutually exclusive statuses. Search, list view and status filters also work without coordinates or tiles. Co-located clusters open the available shelter choices.
- Shelter details use the existing shelter endpoint and show the seven-night values, capacity threshold, missing reports, filing times, location provenance and DUSIB label evidence. The report table provides an accessible equivalent of the chart.
- Intake keeps the group categories and tri-state requirements and stores drafts in session storage. Search filters the existing landmark list locally. Confirming the pickup is scoped to its rounded coordinates, and changing the point requires confirmation again. No additional personal data or remote landmark queries are introduced.
- Recommendations remain the server's ranked list, with first contact, explainable historical and suitability evidence, filed times, travel source, pairwise comparison and separate nearby shelters lacking sufficient recent evidence. Confirmation is still bound to the selected shelter, and pending creation retains its original operation identity.
- Volunteer referrals and the simulated caretaker share the same authoritative state machine. The caretaker displays listed and simulated pool capacity, captures the version when editing, retains the draft on conflict and surfaces completed requests. Release uses the existing cancellation or expiry path. History and arrival are labelled simulated.

The Phase 2 frontend changes do not require changes to AWS resources or backend policy. See [PHASE2_VERIFICATION.md](PHASE2_VERIFICATION.md) for the browser and regression record.

## 12. Phase 3A — Shelter intelligence

Open Shelter intelligence from Tonight in Delhi. The nightly view displays numerical reporting and historical occupancy with comparable capacities. Investigate shelters filters repeated exceedance, intermittent reporting, full-window gaps, undated counts and missing locations. Its matrix aligns each shelter's counts with the seven observed dates. A selected shelter reuses the existing detail panel and checks its snapshot identity against the workspace. The referral link opens the normal intake and its pickup confirmation step.

The API Lambda reads the same CURRENT pointer and sanitized S3 object as City. The history projection provides one fact per shelter and observed date. The analytics engine builds coverage, pressure and scenario comparisons from those facts. It reports an all-night dated cohort beside the nightly population, which can change as shelters file. A valid numerical count can survive with no usable filing time. Such counts enter numerical historical totals, and their filing uncertainty remains visible in detail. Referral evidence requires a validated timestamp at the decision cutoff and keeps the D-40 ordering.

The scenario comparisons use the same 12 km straight-line search scope and suitability function as referrals. Unknown suitability is shown as a call to clarify. A supported verdict means that the listing supports the stated scenario. No personal intake or simulated capacity enters these comparisons.

See [the public contract](INSIGHTS_API.md), [local results and screenshots](PHASE3A_VERIFICATION.md) and [release verification](FINAL_VERIFICATION.md).

## 13. Phase 3B — Allocation explorer

Open the Allocation explorer from Shelter intelligence. Load **Capacity competition**, check feasibility and calculate. The two-person fictional group takes shelter 191 in the sequential baseline because it is closer to Kashmere Gate ISBT. That leaves too few simulated places for the three-person group. The exact plan moves the first group to shelter 202 and fits the second at 191. Expand the order sensitivity results or move the second group earlier to see when the baseline reaches the same result.

The API assembles one matrix with the existing suitability assessment and Haversine distance. Review the matrix before adding a simulation confirmation. The **Step-free access needs confirmation** example keeps the unknowns specific to each group and shelter. Editing a group, pickup, order, candidate or simulated count clears the previous assessment and results. Changing the objective or a confirmation clears results and keeps the assessment visible. Try **Groups-first or people-first** for an example where priority changes the number of groups and people accommodated.

The solver holds one remaining simulated capacity per shelter and examines the feasible assignments including an unallocated choice. It compares complete-group coverage, people coverage and total straight-line travel, then breaks remaining ties by stable identifiers. The sequential allocator reads the same matrix and capacities. The Lambda responds in memory. A shelter's historical evidence stays visible in the scenario editor and carries no simulated capacity into the operational referral flow.

See the [allocation API contract](ALLOCATION_API.md), [independent evaluation](ALLOCATION_EVALUATION.md), [local checks](PHASE3B_VERIFICATION.md) and [release verification](FINAL_VERIFICATION.md).

## 14. Phase 4: red-team remediation and release (19 Dec)

An independent red-team audit found 20 issues. `docs/FINAL_REMEDIATION_REPORT.md` lists each one and what we did. The ones to be able to explain:

- **Fallback freshness (F-01, D-75).** At midnight IST, DUSIB adds an empty column for the new night, and that column is not evidence. Freshness now means the newest night with a filed report. A fallback to the next option is allowed only if that option's facts still match the current snapshot.
- **Publication integrity (F-03, D-76).** Removing even one filed cell used to reject a whole page. Now withdrawn or untimed cells count towards a more-than-5% partial-page limit. Within that limit the page publishes, and the withdrawn cell is shown as unknown, never zero. Ingest logs one publish, skip or reject line per run.
- **Rate limits (F-04, D-77).** Limits now apply per source, then per workspace, then globally. The source is API Gateway's own `sourceIp`, never a forwarding header, and it is stored only as an HMAC per time window.
- **Snapshot retention (F-06, D-78).** S3 deletes only snapshots tagged `state=superseded`, and ingest tags the previous snapshot only after a newer one is published.
- **Defence in depth:**
  - 400 instead of 500 for malformed bodies (F-05)
  - no `localhost` in production CORS (F-07)
  - ingest fails closed on email or "Reported by" residue (F-08)
  - shelters outside Delhi's bounds are never ranked by distance (F-10)
  - a Content-Security-Policy (F-11)
  - conflicting gender labels give "ask when you call" (F-15).
- **Map (D-79).** The map is pinned to the flat projection. The globe projection left unpainted areas, showing the green background, after scrolling.
- **Release (D-80).**
  - The backend went first, because the new frontend needs `/insights` and `/allocation/explore`.
  - Then came a history-preserving merge into `main`. Vercel builds commits authored by the project owner, which is why it deployed this merge (F-02).
  - Evidence and limits are in `docs/FINAL_VERIFICATION.md`.
