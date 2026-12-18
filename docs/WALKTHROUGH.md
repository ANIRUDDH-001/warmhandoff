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
| API Gateway HTTP API | Public API; CORS limited to the Vercel domain and localhost; throttled at 20 rps, burst 40 |
| Lambda: Api, Ingest, Expiry | Python 3.12; no reserved concurrency (the account limit is 10) |
| DynamoDB (on-demand) | Snapshot pointer, shelter facts, referrals, events, place counts |
| S3 | Sanitised snapshots, with a lifecycle rule |
| EventBridge Scheduler | 3-hourly ingest plus one-time expiry backstops |
| Amazon Location | Route matrix (server), map tiles (browser key), one-off stored geocodes |
| SSM Parameter Store | Session signing key |
| CloudWatch Logs | 3-day retention |

Spending controls: the free plan with credits, an AWS Budgets alert, throttling, short log retention, and routing only for the shortlist. Bedrock is switched off (D-06), and the app needs no AI to work.

## 8. Testing

- `backend/tests`:
  - Parser and validator on fixtures.
  - Suitability and ranking rules.
  - The referral state machine, including concurrency and expiry.
  - API shape and privacy.
- `frontend/src/format.test.ts`: formatting helpers.
- **Historical replay** (`backend/eval/replay.py`, results in `docs/RESULTS.md`):
  - Replays 6 past nights at 23:00 IST using only report cells filed by then. `tests/test_replay.py` rewrites every later cell and checks that no pick changes, so the future cannot leak in.
  - Each pick is scored by that night's own report: spare beds, full, or no report. A report is not an admission, so "spare beds" never means "would have been accepted".
  - Compares the ranking with three simple baselines, and a candidate change on separate dev and test nights, using rules fixed in code before the test run.
- **Reference evaluation** (`backend/eval/reference_eval.py`, results in `docs/REFERENCE_EVAL.md`):
  - `eval/reference.py` is a second implementation of the suitability, room and outcome rules, written from the design spec. It never imports production's suitability code, so production is not used as its own answer key. Where the spec is open it accepts a set of answers instead of guessing one.
  - `eval/golden_suitability.csv` holds expected verdicts written by hand from real DUSIB names and invented adversarial ones (for example "Ladies Park Road (Men)").
  - Every disagreement is classed: *unsafe* (production says suits without evidence), *excludes* (hides a usable shelter), *conservative* (asks to confirm what the spec settles).
  - `tests/test_reference.py` and `tests/test_boundaries.py` hold the golden checks and hand-written edge cases (exactly full, filed at the cut-off, 12 km, missing capacity or coordinates, ties).
  - Limitation: the same builder wrote both implementations and the golden table, so a shared misreading of the spec would not be caught.
- CI (`.github/workflows/ci.yml`): gitleaks, backend tests, frontend type-check, tests and build. The pre-commit hook runs gitleaks and the tests before every commit.
- Live checks against the deployed stack: `scripts/p0_live.py` (concurrency) and the Playwright scripts in `scripts/e2e/` (referral flow on desktop and mobile, error and offline states, map fallback with the Referer stripped). Results are in `docs/AWS_CHECKLIST.md`.

## 9. P0 hardening (18 Dec): what changed and how to explain it
Full detail: `docs/CODEX_HANDOVER.md` §11 and decisions D-44 to D-57. In short:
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
