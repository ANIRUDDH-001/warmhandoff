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
4. **Rank.** Evidence group comes first: A with room, then B with room, then reported but full, then silent. Travel time comes second. The top 5 are shown; the rest are listed as "set aside", each with its reason.
5. **Outcome** (D-25):
   - **Recommend**: #1 is tier A with room and suits everyone.
   - **Confirm first**: #1 is tier A with room, but someone's suitability is unknown. Shown in amber.
   - **Abstain**: no suitable shelter reported room on the latest night. The app says so plainly and lists shelters worth calling.

## 4. The handoff (referrals)

`backend/src/warmhandoff/referrals.py` stores everything in one DynamoDB table, keyed by workspace.

```
REQUESTED ──hold──> HELD ──arrived──> ARRIVED
    │                 │  └─extension requested/granted─┘
    ├─declined──> DECLINED ─┐
    ├─timeout───> EXPIRED  ─┼─fallback──> REQUESTED (next option)
    └─cancel────> CANCELLED ┘
```

- **Holds cannot oversell.** A hold decrements the shelter's free places inside a DynamoDB transaction, with a condition that free places are at least the group size. The live race test (`scripts/race_test.py`) sends 8 parallel holds for 3 places: exactly 3 succeed and 5 are refused.
- **Timeouts.**
  - Every open state has an `expires_at`. Every read and write checks it, so a late reply is refused even if no job has run yet (lazy expiry).
  - A one-time EventBridge Scheduler schedule also fires the expiry Lambda as a backstop, and deletes itself afterwards.
  - DynamoDB TTL only cleans up old items after 3 days.
- **Arriving after the hold ends.** If the trip is longer than the hold, the referral page warns about it and offers "Ask for 15 more minutes".
- **Retries are safe.** `POST /referrals` takes an `idempotency-key`, so a retried request never creates a second referral.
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
- CI (`.github/workflows/ci.yml`): gitleaks, backend tests, frontend type-check, tests and build. The pre-commit hook runs gitleaks and the tests before every commit.
- Live checks against the deployed stack: `scripts/race_test.py` plus manual desktop and mobile runs (see `docs/AWS_CHECKLIST.md`).
