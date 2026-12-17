# Roadmap (single source of truth)

Deadline: **Sun 20 Dec 23:59 IST**. This file replaces the earlier phase tables. Decisions live in `docs/DECISIONS.md` and evaluation in `docs/RESULTS.md` (frozen), `docs/REFERENCE_EVAL.md` and `docs/SUITABILITY_REVIEW.md`. Each item ends with tests green, gitleaks clean, commit and push.

Status key: ✅ done · ◐ partial · ☐ pending · ⏸ deferred (intentionally, with reason).
"Code" points at the evidence checked on 18 Dec, so nothing below re-builds what already exists.

## 1. Where things stand

| Area | Status | Notes |
|---|---|---|
| MVP (ingest, decision engine, referral workflow, frontend, deploy) | ✅ | Deployed: API Gateway + Lambda + DynamoDB + S3 + Scheduler; Vercel frontend |
| Post-MVP phase 1: correctness (D-35–D-38) | ✅ | Server-stored decisions, transactional idempotency, versioned place pool, server-enforced confirmation, tile-failure fallback |
| Post-MVP phase 2: evaluation (D-39–D-43) | ✅ | Replay, hybrid not adopted, automated reference evaluator. Open findings in `SUITABILITY_REVIEW.md` |
| Suitability F4 fix | ☐ needs approval | Genuine defect; fix and acceptance criteria in `SUITABILITY_REVIEW.md` §3 |
| Spec reconciliation (§5.2, §5.4, 12 km reach) | ☐ needs approval | Documentation only; no behaviour change |
| Phase 3: UI | ◐ | Revised mockups `docs/mockups/phase3-r2.html` await approval. **No UI build before approval** |
| Phase 4: submission (video, writeup, public repo, teardown) | ⏸ | Deferred by the team; more enhancement work first |
| Hindi text | ⏸ | Deferred. All UI strings go through one message table (see 3.F) so Hindi is a data change later |

## 2. Engineering risks: checked against the code

| # | Risk | Status | What the code does today | Plan | Acceptance criteria |
|---|---|---|---|---|---|
| E1 | Idempotency bound to the request | ☐ | `create()` stores only the key → referral id (`referrals.py` create). The same key with a different body returns the first referral, silently | Store `sha256(canonical body)` with the key. Same key + same hash → replay; same key + different hash → `422 idempotency_mismatch` | Test: same key + different `choice` → 422 and no new referral; 20 parallel same-key/same-body creates → 1 referral |
| E2 | Recovering a created referral after the recommendation expires | ☐ | `create_referral` loads the decision (15 min) **before** checking the key, so a late retry gets `decision_expired` even though the referral exists | Check the idempotency record first; replay it regardless of decision age | Test: create, advance clock 16 min, retry with the same key → 200 with the original referral |
| E3 | Mandatory version on capacity edits | ◐ | Server checks `version` only if it is sent (`api.py` ct_places). The client sends the pool version **at save time**, so a draft typed before a poll can be paired with a newer version | Server: `version` required (400 without it). Client: capture the version when editing starts, keep it through polls, send that one; on 409 show the new numbers beside the input and keep the draft for re-entry | Tests: no version → 400; stale version → 409 `pool_changed`; UI test: poll during an edit does not change the sent version |
| E4 | Durable expiry: scheduling, retries, reconciliation | ◐ | Lazy expiry on every read (correct); Scheduler one-shot with 2 retries; schedule failures are swallowed; no DLQ; no sweep | Log failed schedule creation (structured, no ids beyond referral); add a DLQ for the expiry target; a 15-min sweep of open referrals past `expires_at` via the existing ingest-style schedule (one query per workspace partition is not possible, so the sweep uses a sparse `OPEN#` index item written with each open referral) | Fault test: scheduler raises → referral still expires on the next read and on the sweep; sweep is idempotent (version condition) |
| E5 | Monotonic snapshot publication | ◐ | Pointer update is version-conditioned (no lost update) but does not compare `page_generated_at`, so an older page fetched later could replace a newer one | Condition also on `page_generated_at` being newer or equal; keep last-known-good | Test: publishing an older page → skipped with reason, pointer unchanged |
| E6 | Structured decline reasons | ◐ | UI offers fixed chips; server accepts any text (truncated to 80) | Enum: `full`, `group_not_accepted`, `needs_not_met`, `closed`, `no_answer_simulated`, `other`; reject anything else | Test: unknown reason → 400; audit event stores the code, not free text |
| E7 | Versioned decision receipts | ◐ | Decision stores intake, options, outcome | Add `snapshot_id`, `page_generated_at`, `algorithm_version` (a constant bumped with any rule change, e.g. the F4 fix), routing source (road / straight line) | Test: receipt fields present; referral detail shows them |
| E8 | Pagination and bounded queries | ☐ | `list()` and `events()` query a whole partition, no `Limit`, no `LastEvaluatedKey` | `Limit` 50 + cursor on lists; events capped at 200; ignore expired-and-closed items older than 24 h | Test with 120 referrals: two pages, no duplicates; p95 list < 400 ms at that size |
| E9 | Fallback resets attempt fields | ☐ | `fallback()` sets attempt/current/expires_at but keeps `extension` and `held_at` from the last attempt, so the new attempt can't request an extension | Clear `extension`, `held_at`, `suitability_confirmed` (re-set only if confirmed again) on fallback | Test: held → extension requested → expired → fallback → extension can be requested again |
| E10 | Adaptive polling without overlap | ☐ | Caretaker polls every 4 s and referrals every 10 s with `setInterval`, no in-flight guard; only the referral page pauses when hidden | One polling hook: never overlaps, backs off 4 → 8 → 16 s when unchanged or on errors and on 429, pauses when hidden, refreshes on focus | Unit test of the hook; a network trace shows no concurrent identical GETs |
| E11 | Rate limits: per session, per endpoint, cost-aware | ◐ | Stage-wide 20 rps / burst 40 only | Route throttles: `/options` 2 rps (it calls Amazon Location), landmark search 3 rps; per-session counters in DynamoDB (TTL'd) for searches (e.g. 40/session/hour) and options (20/hour) → 429 with `Retry-After` | Test: 41st search in an hour → 429; UI shows "slow down" without losing input |
| E12 | Cache public data only | ◐ | Every response is `no-store` | `/city` and `/shelters/{code}`: `public, max-age=300, stale-while-revalidate=600`, keyed by snapshot id; all workspace routes stay `no-store` | Header test per route; no `Authorization` route is cacheable |
| E13 | Lambda concurrency and throttling | ◐ | No reserved concurrency (account limit 10, by design); API throttles exist; the client shows a generic error on 429/503 | Client treats 429/503 as "busy, retrying" with backoff; keep reserved concurrency off | Load test at 30 rps for 60 s: no 5xx other than 429/503; UI recovers |
| E14 | Structured logging and correlation | ◐ | JSON line per request (route, status, ms), errors by type | Add API Gateway request id and a client-sent `X-Request-Id`; error responses return it; never log bodies, search text or intake | Test: error response carries `request_id`; log line contains it; grep of logs finds no intake fields |
| E15 | Latency targets | ☐ | Not measured | Targets (warm, p95): `/city` < 500 ms, `/options` < 2.5 s (with route matrix), referral actions < 600 ms; cold start < 3 s. Measure with a script over 50 calls and record in `docs/RESULTS.md` addendum | Script output committed; any miss has a note |
| E16 | E2E, concurrency, fault-injection and regression tests | ◐ | 264 backend tests incl. concurrency (moto) and boundaries; ad hoc Playwright runs; no committed e2e | Committed Playwright smoke: intake → options → request → simulated hold → arrived, desktop + mobile; fault injection: route matrix down, scheduler down, tiles 403 | CI runs unit tests; e2e runs on demand against the deployed stack |
| E17 | HLD, LLD, state machines, API contracts, ADRs | ◐ | Spec, DECISIONS and WALKTHROUGH cover most of it; no single API contract | `docs/ARCHITECTURE.md`: HLD diagram, referral state machine, data model, endpoint table with errors. ADRs stay in DECISIONS | Every route and error code is listed; a teammate can explain each state transition |
| E18 | Free-tier usage and deployment | ◐ | Budget alerts at 10/40/100% of $50; 3-day logs | Monthly usage check script (Lambda, DynamoDB, Location requests, Scheduler). Evaluate Amplify Hosting **on paper only**, keeping Vercel | Usage table in `AWS_CHECKLIST.md`; Amplify note: no deploy, no cost |

## 3. Phase 3 UI implementation plan (after mockup approval only)

Order: E3, E6, E9 and E10 first, because the UI depends on them. Then screens A–E from the mockup.

- **A. City.** Map markers grouped with one status per shelter: reported last night (room / full / over capacity) / earlier reports only / no report in 7 nights. Three separate indicators: occupancy among reporting shelters, reporting coverage, capacity coverage. A searchable list is the accessible alternative and the no-tiles fallback. A stacked-location list handles shelters at the same coordinates.
  *Accept:* a keyboard user can reach every shelter without the map; tiles blocked → list within 15 s (D-38).
- **B. Shelter detail.** 7-night chart with values, axes, a capacity line and distinct "no report" slots. Report dates and filing times, location confidence, "label says" kept separate from "confirmed".
  *Accept:* the chart's data is also in a table for screen readers; the sheet opens and closes with Enter/Escape and returns focus.
- **C. Landmark search.**
  - Curated landmarks ship in the bundle and need no API call.
  - Amazon Location runs via our backend: 250 ms debounce; `AbortController` cancels stale requests and drops stale responses by sequence number; Delhi bounding box and `IN` filter.
  - The curated list includes spelling variants (Kashmere/Kashmiri Gate, Nizamuddin/Nizammudin).
  - Per-session cap (E11). The query text is never logged or stored, and results are not stored.
  - The pick is rounded to about 100 m before it leaves the device, and the user confirms the pin.
  *Accept:* offline → curated list still works; 10 fast keystrokes → at most 2 API calls; logs contain no query text.
- **D. Recommendation and compare.**
  - The first contact carries the reason, suitability evidence, the last count as a meter and travel time marked as road or straight-line.
  - Any two options can be compared.
  - Nearer unverified shelters sit in a separate box with a "check before going" path.
  - Server-enforced confirmation stays.
  *Accept:* no value is shown as "better" unless it decided the order; sticky bar never covers warnings (the warning sits above it in the flow).
- **E. Caretaker (simulated).** Listed capacity, empty, held and unreserved places. Last update, request deadlines, hold expiry, extend / decline / arrived. Conflicts are shown inline at the input, and the version is captured at edit start (E3).
  *Accept:* concurrent edit test shows the inline conflict with the new numbers and the user's draft kept.
- **F. Cross-cutting.** One message table for UI strings (ready for Hindi). Focus management on route change and sheets. 44 px touch targets. `prefers-reduced-motion`. WCAG AA contrast.
  *Accept:* axe scan clean on all screens; keyboard-only run of the main flow.

Exit for phase 3: approved mockups implemented; desktop (1280×800) and mobile (375×812) checks on the deployed stack; keyboard and slow-network (Fast 3G) checks; results recorded.

## 4. Earlier plan (kept for history)

MVP phases 0–5 were completed 17 Dec, phase 6 (Bedrock intake) stays off behind a flag while model access is restricted, and the app works fully without it (D-06). The post-MVP plan (D-29) set phases 1 correctness, 2 evaluation, 3 UI, 4 submission; 1 and 2 are done as above.
