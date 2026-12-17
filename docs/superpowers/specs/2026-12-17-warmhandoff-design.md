# WarmHandoff — design (v2)

Status: **v2, revised to the team's mandatory requirements, awaiting approval** · 2026-12-17
Supersedes v1 (same file, git history). Decision log: `docs/DECISIONS.md`. Evaluation: `docs/EVALUATION.md`. AWS checks: `docs/AWS_CHECKLIST.md`.

## 1. Problem and intent

At night during a Delhi cold wave, a rescue-team attendant or NGO outreach volunteer is with someone who has agreed to go to a night shelter (*rain basera*). They must choose **where to take this person**. DUSIB publishes per-shelter occupancy, but the data is partial and late, and suitability is mostly undocumented.

What the public report actually shows (fetched 17 Dec 2026, page generated 13:36 IST; numbers recomputed with reporting-only denominators):

| Measure (night of 16 Dec) | Value |
|---|---|
| Shelters listed | 382 (82 RCC, 98 porta cabin, 172 tent, 10 special drive, 7 temporary, 13 summer) |
| Shelters that reported that night | 240 of 382 (62.8%) |
| Capacity covered by those reports | 15,358 of 20,940 beds (73.3%) |
| Occupancy **among reporting shelters** | 5,831 / 15,358 = **38.0%** |
| …RCC / porta cabin / tent (reporting only) | 27.5% / 37.6% / **96.4%** |
| Shelters over capacity on ≥1 reported night (10–16 Dec) | 34 |
| Shelters with no night report on any of 7 nights | 99 (78 tents, 13 summer shelters, 8 others) |
| When the 16 Dec night counts were filed | 17 Dec 07:22 → 13:05 (median ~10:00) |
| Shelters explicitly labelled women / family / de-addiction / handicapped | 6 / 6 / 5 / 1 |

We do **not** claim any number of beds is free: missing reports are unknown, not zero, and reported counts are 10+ hours old by the time they are published.

WarmHandoff gives a volunteer a **defensible, explainable choice and a tracked handoff**: which suitable shelters to try, in what order, how much the evidence supports each, and what happens if one falls through. When the evidence is too thin it **abstains** and says so.

**Positioning:** DUSIB already runs the Rain Basera app (citizen reports → control room → rescue vans). WarmHandoff is a decision and handoff layer, not a rescue service. Caretaker confirmation and physical dispatch are **simulated**, clearly labelled, and still run the real backend workflow.

## 2. Goals, non-goals, anti-goals

**Goals (all real, deployed, end to end)**
- Scheduled live ingestion of the DUSIB report with sanitisation, validation, last-known-good snapshots and history.
- Correct statistics: coverage reported separately from occupancy-among-reporting; four timestamps kept distinct.
- Deterministic suitability filtering + explainable ranking + explicit abstention.
- Referral workflow with persistence, holds, explicit expiry, timeouts, automatic fallback and a full audit trail.
- Role-scoped volunteer and (simulated) caretaker sessions; public read-only browsing.
- Offline evaluation by historical replay against a nearest-suitable baseline, without future-data leakage.
- Deployed: frontend on Vercel Hobby, backend on AWS; verified in a real browser on desktop and mobile.

**Non-goals**: real dispatch or caretaker calls; DUSIB integration; other cities; native apps; Blanket Run or any supply logistics.

**Anti-goals (failure even if it "works")**
- Stating or implying a bed is free when the evidence is a stale or missing report.
- Treating "ground floor" or any heuristic as wheelchair accessibility.
- An LLM deciding suitability or ranking.
- Storing personal details of people referred, or DUSIB's caretaker contact names/phone numbers.
- Simulated steps presented as real.
- Any spend beyond the existing $100 credits without explicit approval.

## 3. Constraints (verified 17 Dec — see AWS_CHECKLIST.md)
- Deadline 20 Dec 23:59 IST; repo history from 17 Dec.
- AWS project on the **Free plan**, $100 credits, region **ap-southeast-2** only; Lambda account concurrency **10**.
- Bedrock invocation currently **blocked** ("Operation not allowed", NOT_AUTHORIZED) → optional feature behind a flag; support case to be raised by the team.
- Amazon Location: default Places results may not be stored long-term; storing needs `intendedUse=Stored` (higher price). Route matrix billed per origin×destination pair. Free monthly allowance for 3 months (20k geocodes, 10k routes, 500k tiles).

## 4. Data model and time semantics

### 4.1 Four times, never conflated
| Field | Meaning | Source |
|---|---|---|
| `observed_night` | The night the count describes (e.g. 2026-12-16) | table column date |
| `reported_at` | When the shelter's report was filed | per-cell tooltip "On dd/mm/yyyy At hh:mm:ss" |
| `page_generated_at` | When DUSIB generated the page | "Report Last Updated on …" |
| `fetched_at` | When we fetched it | our clock |

Freshness shown to users = age of `observed_night` (e.g. "count is from last night, filed 10:01 today"), never just "updated X min ago".

### 4.2 Records
- `Shelter`: code, name, area text, type, capacity, `seasonal` flag (summer shelters), suitability attributes (each `yes | no | unknown` with `evidence` text), coordinates + `coord_source` (`dusib` | `dusib_swapped_fixed` | `geocoded_stored` | `manual` | `missing`) + `coord_confidence`.
- `NightObservation`: shelter, observed_night, occupancy or `null` (missing ≠ 0), reported_at, snapshot id.
- `Snapshot`: fetched_at, page_generated_at, s3 key (sanitised HTML), row count, validation result, `is_last_known_good`.

### 4.3 Ingestion pipeline
EventBridge Scheduler (every 3 h) → `ingest` Lambda: fetch (timeout, 1 retry, size cap) → **sanitise** (drop contact tables before anything is stored or logged) → parse → **validate** (schema; 300–450 rows; totals row matches sum of rows; capacities > 0; dates parse; per-type counts) → on pass write snapshot to S3 + upsert DynamoDB + mark last-known-good; on fail keep last-known-good, record failure, alarm metric. Coordinates: DUSIB detail page per shelter (polite, cached; fix swapped lat/lng using Delhi bounds); remaining missing → Amazon Location geocode with `intendedUse=Stored`, flagged approximate; shelters with no usable location are listed but never routed to.

## 5. Suitability (hard constraints) vs ranking (preferences)

### 5.1 Person needs (intake, no identity)
Gender category (man / woman / transgender / unknown), accompanying children, needs step-free/wheelchair access, seeking de-addiction support, notes (free text, not stored beyond the referral, never logged).

### 5.2 Hard constraints → each shelter is `eligible | ineligible | unknown` for this person
| Need | Eligible only if | Unknown when |
|---|---|---|
| Woman | labelled women-only or family | label absent (most shelters) |
| Woman + child | labelled family or women-only (children allowed not stated → unknown) | label absent |
| Wheelchair access | explicitly labelled handicapped/accessible | anything else (floor hints are **not** evidence) |
| De-addiction | labelled de-addiction (others remain eligible-unknown for basic shelter) | — |
| Man | not labelled women-only/family-only | — |
Seasonal (summer) shelters and shelters with no location are excluded.

### 5.3 Evidence tiers per candidate
- **A — Recent report**: last night reported, not over capacity, ≥ k spare by that count.
- **B — Historical only**: no report last night; ≥ 3 reported nights in last 7. Used only to order who to call.
- **C — No evidence**: no reports in 7 nights.
- Over-capacity on recent nights is a separate warning flag.

### 5.4 Ranking (deterministic, explained)
1. Filter to `eligible` (then, separately, `unknown` suitability — shown as "call to confirm suitability").
2. Shortlist ≤ 8 by straight-line distance; Amazon Location route matrix (≤ 1 × 8 elements) for drive time; fallback to straight-line if the API fails.
3. Order: evidence tier (A before B before C) → no recent over-capacity → drive time → spare by last report. Each candidate carries plain reasons ("3.1 km · 9 min · last count 13/110 for 16 Dec, filed 10:02").
4. **Outcome**: `RECOMMEND` (≥1 eligible tier-A within 30 min), `CONFIRM_FIRST` (only tier-B or unknown suitability), or `ABSTAIN` ("not enough evidence: call DUSIB control room") with the closest options listed for calling.
Bedrock (if unblocked) only converts free text into intake fields, which the volunteer confirms; it never sees or ranks shelters.

## 6. Referral workflow (real state machine)
States: `PENDING_CONFIRMATION → CONFIRMED → ARRIVED` with exits `DECLINED`, `EXPIRED`, `CANCELLED`; on `DECLINED/EXPIRED` the system proposes the next candidate (`FALLBACK`), and the volunteer accepts with one tap.
- **Holds**: creating a referral places a hold on the shelter with an explicit `expires_at`; at most N concurrent holds per shelter derived from last-report spare (or 1 for tier B). DynamoDB `TransactWriteItems` with condition expressions prevents over-claiming; every write checks `expires_at` against now (TTL is only for cleanup).
- **Timeouts**: an EventBridge Scheduler one-time schedule fires at `expires_at` to expire and trigger fallback; reads also lazily expire. Demo mode uses short timeouts (configurable per workspace).
- **Idempotency**: every mutating request carries an `Idempotency-Key`; replays return the original result.
- **Audit**: append-only events (who/role, action, from→to state, timestamp, reason) shown as a timeline.
- **Simulated caretaker**: a caretaker session scoped to one shelter sees incoming referrals and can Confirm / Full / No answer; these call the same API and drive the same transitions.

## 7. Access, sessions and privacy
- Public: read-only city view and shelter details (no contacts).
- Volunteer and caretaker actions require an authenticated, role-scoped session (mechanism: **pending team decision**, see DECISIONS.md D-07). Each demo workspace is isolated so judges' trials don't collide.
- No names, phone numbers, photos or exact pickup addresses of people are stored; pickup location is rounded (~100 m) and referrals auto-purge after 7 days.
- Logs: structured, no request bodies, 3-day retention.

## 8. Architecture

```
EventBridge Scheduler ─► Lambda ingest ─► S3 (sanitised snapshots, 30-day lifecycle)
                                │       └► Amazon Location (Stored geocodes, one-off)
                                ▼
                     DynamoDB (shelters, nights, snapshots, referrals, holds, events)
                                ▲
Vercel (React + Vite + TS, Tailwind, shadcn/ui, MapLibre) ──► API Gateway HTTP API
                                                                (throttled, CORS = Vercel origin, JWT auth)
                                                                 └► Lambda api
                                                                     ├► Amazon Location route matrix (shortlist only)
                                                                     ├► EventBridge Scheduler (referral timeouts)
                                                                     └► Bedrock (flagged off; intake only)
```
Infra: AWS SAM. Python 3.12 Lambdas (pydantic validation). Map tiles: Amazon Location Maps via a restricted API key (referrer-limited to the Vercel domain, maps-only actions) with required attribution — or open tiles if attribution/terms don't fit (to verify before UI build).

## 9. Reliability and cost controls
API throttling (5 req/s, burst 10); per-function reserved concurrency within the account's 10; bounded external calls (timeouts, retries ≤1, shortlist ≤8); last-known-good fallback; structured error bodies `{error:{code,message,retryable}}`; CloudWatch log retention 3 days; S3 lifecycle; DynamoDB on-demand; AWS Budgets alerts at $5/$20/$50 of credit usage; documented `make teardown` (sam delete + bucket emptying).

## 10. Engineering workflow
Tests (pytest: parser on saved fixtures, validation, suitability, ranking, state machine, concurrency; vitest for UI logic; Playwright end-to-end) + gitleaks secret scanning + GitHub Actions CI on every push. Local pre-commit runs tests and gitleaks before each automatic commit/push. Every major UI requires an approved mockup first.

## 11. Optional / later (only if they add real value and stay free)
Hindi intake via Bedrock once unblocked; Hindi voice narration via ElevenLabs for the video only. Neither is on the critical path.

## 12. Approaches considered
A. Voice rescue agent — rejected (duplicates DUSIB's app). B. Atomic-reservation-centred WarmHandoff — reservations kept as a safeguard, not the core. **C. Evidence-aware suitability routing + tracked handoff — chosen.** D. Blanket Run — out of scope.

## Implementation constraints (v2.1, approved 17 Dec)

| # | Constraint | How we meet it | Verified |
|---|---|---|---|
| 1 | Lambda concurrency quota is 10 | **No `ReservedConcurrentExecutions` anywhere**: with total = unreserved = 10, AWS rejects any reservation. Load is bounded by API Gateway throttling (5 rps, burst 10), one ingest run at a time, and bounded external calls instead. | `lambda get-account-settings` → Total 10, Unreserved 10 |
| 2 | EventBridge Scheduler is minute-precise | Expiry is enforced **lazily in the backend**: every read and every state transition checks `expires_at` against now, inside the same conditional write. One-time schedules (`at(...)`, `FlexibleTimeWindow OFF`) are only a backstop that also triggers fallback when nobody is looking. Demo timeouts under 60 s rely on lazy expiry. | CLI help |
| 3 | Amazon Location storage parameter | Python SDK `geo-places` `geocode(..., IntendedUse="Storage")` (enum `SingleUse` / `Storage`). Only for shelters without usable DUSIB coordinates; results are cached with source + confidence. | CLI help lists `SingleUse`, `Storage` |
| 4 | No eligibility from missing labels | A shelter without a restrictive label is **unknown** for women/families/children, never "eligible". Only explicit DUSIB labels give `yes`; explicit contrary labels give `no`; everything else stays `unknown` and is shown as "confirm suitability". | Unit tests |
| 5 | Workspace isolation | Every hold, referral, caretaker action and audit event is keyed by `workspace_id` (partition-key prefix). A session token is bound to one workspace and one role; cross-workspace access returns 404. Capacity holds count only the same workspace's holds, so demo sessions never affect each other. | Tests |
| 6 | Atomic snapshot publication | Ingest writes the sanitised snapshot to S3 under a new key, writes the shelter/observation items to DynamoDB, validates, and only then flips a single `CURRENT` pointer item with a conditional write (`version` must be the expected one). Readers always resolve through the pointer, so they see the old or the new snapshot, never a mix. On failure the pointer stays at the last-known-good version. | Tests |
| 7 | Minimal free text, schedules cleaned up | Intake keeps only structured fields (need flags, group size, rounded pickup). Free-text notes are optional, limited to 200 characters, stripped of phone-number patterns, never logged, and deleted with the referral (7-day TTL plus explicit purge on close). One-time schedules use `ActionAfterCompletion=DELETE` and are deleted explicitly when a referral closes before its timeout. | Tests + CLI |
| 8 | Strict free tier | No reserved concurrency, no provisioned capacity, DynamoDB on-demand, S3 lifecycle 30 d, logs 3 d, no NAT/VPC, no paid add-ons; Budgets alerts once an email is approved. Anything that might cost money is asked first. | AWS checklist |
