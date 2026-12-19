# Roadmap (single source of truth)

Deadline: **Sun 20 Dec 23:59 IST**. This file replaces the earlier phase tables. Decisions live in `docs/DECISIONS.md` and evaluation in `docs/RESULTS.md` (frozen), `docs/REFERENCE_EVAL.md` and `docs/SUITABILITY_REVIEW.md`. Each item ends with tests green, gitleaks clean, commit and push.

Status key: ✅ done · ◐ partial · ☐ pending · ⏸ deferred (intentionally, with reason).
"Code" points at the evidence checked on 18 Dec, so nothing below re-builds what already exists.

## 1. Where things stand

Naming (D-56): "MVP" and "post-MVP phases 1–4" are historical. The next real **Phase 1 starts after Codex verifies the P0 baseline** (`docs/CODEX_HANDOVER.md`). Baseline: tag `p0-baseline`; rollback: tag `pre-p0`.

| Area | Status | Evidence |
|---|---|---|
| MVP (ingest, decision engine, referral workflow, frontend, deploy) | ✅ | Deployed: API Gateway + Lambda + DynamoDB + S3 + Scheduler; Vercel frontend |
| Historical correctness pass (D-35–D-38) | ✅ | Superseded in part by P0 below |
| Historical evaluation (D-39–D-43) | ✅ | `RESULTS.md` frozen; `REFERENCE_EVAL.md` |
| **P0 hardening (18 Dec)** | ✅ | D-44–D-55; `tests/test_p0.py`; `docs/P0_VERIFICATION.md` (local + live) |
| Suitability F4 + wheelchair inference | ✅ | D-44, D-45; `domain/suitability.py`; addendum `EVALUATION_ADDENDUM_P0.md` |
| Spec reconciliation (§5.2 de-addiction, §5.4 confirmation, 12 km reach) | ✅ | D-44, D-52, D-53 (spec amendments recorded in the decision log; the spec file keeps its original text) |
| UI redesign (Phase 2) | ✅ | Hearth implementation and browser verification; see [Phase 2 verification](PHASE2_VERIFICATION.md) |
| Phase 3A + 3B and the red-team remediation (Phase 4) | ✅ | Released 19 Dec, merge `580f85f`; [final verification](FINAL_VERIFICATION.md), [remediation report](FINAL_REMEDIATION_REPORT.md) |
| Submission (video, writeup, public repo, teardown) | ☐ | Waiting for the team's publication and demo approval; see [submission checklist](SUBMISSION_CHECKLIST.md) |
| Hindi text | ⏸ | Deferred; strings should move to one message table first |

## 2. Engineering items: status against the code (18 Dec, after P0)

| # | Item | Status | Where / what | Acceptance criteria | Verification |
|---|---|---|---|---|---|
| E1 | Idempotency bound to the request | ✅ | `referrals.py` `idem_lookup`, `create`; hash of decision, choice and confirmation | Same key + other body → 409 `idempotency_conflict`, no write; 20 parallel same-key → 1 referral | `test_p0.py`; live: 20 → 1 referral, 1 `requested` event |
| E2 | Retry after the recommendation expires | ✅ | `api.create_referral` looks the key up before `load_decision` | Retry at +16 min (and up to 24 h) returns the original | `test_same_key_same_request_returns_original_even_after_recommendation_expired` |
| E3 | Mandatory version on capacity edits | ✅ | API requires `version`; `Caretaker.tsx` captures it when editing begins | No version → 400; stale → 409 `pool_changed` with the new pool | API tests; live probe |
| E4 | Durable expiry | ✅ | DUE markers + 5-min reconciler (D-50); one-time schedules with `attempt_seq`; `schedule_failed` log | Scheduler down → hold still expires and releases. Reconciliation is a backstop only: every read and every hold/save already refuses or expires overdue holds, so a stale hold is never actionable | `test_reconciler_expires_holds_when_the_schedule_was_never_created`; live reconciler log |
| E5 | Monotonic snapshot publication | ✅ | `ingest/pipeline.py` `publication_decision` (D-51). Monotonic on observed night and newest per-cell report time, **not** on `page_generated_at` (D-24) | Older night or frontier → rejected; partial → rejected; unchanged → skipped; lost race → no overwrite | `test_ingest.py` P0-G tests (local only; no forced live ingest) |
| E6 | Structured decline reasons | ✅ | `DECLINE_REASONS` enum (D-55) | Free text → 400; event stores the code | API test; live probe |
| E7 | Decision receipts | ✅ | `receipt` on the decision and the referral: policy version, snapshot id, all four times, routing, candidate order, exclusions, notes; confirmation record per attempt | Fields present and immutable (no update path) | `test_decision_receipt_is_stored_with_the_referral` |
| E8 | Pagination and bounded queries | ◐ | Reads are capped (`SWEEP_LIMIT` 200 referrals per workspace; reconciler 100 markers); no cursor yet | `Limit` 50 + cursor: 120 referrals → **3 pages** (50, 50, 20), no duplicates | Pending (P1) |
| E9 | Fallback resets attempt fields | ✅ | `fallback` REMOVEs `held_at`, `extension`; new `attempt_seq` and confirmation | Extension can be requested again on the new attempt | `test_fallback_starts_a_clean_attempt` |
| E10 | Adaptive polling without overlap | ☐ | `setInterval` polling | One hook: no overlap, backoff, pause when hidden | Pending (P1, with UI work) |
| E11 | Rate limits | ◐ | Stage-wide 20 rps / burst 40. Rate limiting reduces cost and accidents; it is **not** complete abuse protection (no per-session quotas, no bot defence) | Per-route throttles and per-session counters → 429 with `Retry-After` | Pending (P1) |
| E12 | Cache public data only | ◐ | All `no-store` | Public routes cacheable by snapshot id; workspace routes `no-store` | Pending (P2) |
| E13 | Throttling vs failures vs latency | ◐ | Server maps DynamoDB throttling and transaction conflicts to 503 `busy`; API Gateway gives 429. These are back-pressure, counted separately from 5xx failures and from latency | Client retries 429/503 with backoff and says "busy, retrying" | Live: 6 × 503 retried to success in run 1, 0 in run 2 (`P0_VERIFICATION.md`); client backoff pending |
| E14 | Correlation ids | ☐ | JSON log per request | Request id in errors and logs; no bodies logged | Pending (P2) |
| E15 | Latency targets | ☐ | Not measured (distinct from throttling and failures) | p95 targets in the old plan | Pending (P2) |
| E16 | E2E and fault tests | ◐ | 328 backend tests incl. P0 concurrency, boundaries and scheduler-failure injection (local); live P0 script | Committed Playwright smoke | Pending (P1) |
| E17 | Architecture and API contract | ✅ | `docs/CODEX_HANDOVER.md` §3–§9 | Every route and error code listed | Handover |
| E18 | Free-tier usage | ◐ | Budgets, 3-day logs; reconciler adds ≈ 8,640 Lambda + Scheduler invocations / month (free tier) | Monthly usage table | Pending (P2) |

## 2A. Phase 1 engineering (18 Dec)

Implementation checkpoint `b795c3c` (on `main`; baseline `p0-baseline` preserved). See [independent verification and measurements](PHASE1_VERIFICATION.md), [architecture walkthrough §10](WALKTHROUGH.md#10-phase-1-engineering-18-dec), and [product decision gate](PHASE1_PRODUCT_OPTIONS.md).

| Item | Current status | Evidence / remaining work |
|---|---|---|
| Baseline | ✅ | 328 backend and 5 frontend tests reproduced; locked installs, gitleaks, live isolated P0 run, exact reproduction of the historical addendum |
| B1–B6 residual audit | ✅ | Recovery markers and attempts, bounded hold index plus legacy fallback, semantic snapshot validation, search lineage, partial routing, persisted operation identity. See audit limitations in the verification record. |
| E8 list/audit pagination | ✅ | Signed workspace/collection cursors; 120 records in 50/50/20; frontend next/first page controls; audit endpoint |
| E10 adaptive polling | ✅ | Shared hook, no overlap under blocked reads, hidden/offline recovery and visibility checks. Measured fixture counts: 14 active and 1 terminal subsequent reads in 60 seconds. |
| E11 usage controls | ✅ | Atomic quota windows and global ceilings; stage throttles preserved. Explicit boundary burst and anonymous abuse limitations. |
| E12 public data caching | ✅ | 60 s freshness, ETag and 304; private no-store. |
| E13 safe retry | ✅ | Bounded retries and deadline for reads/keyed creations, uncertain action refresh, authentication expiration handling. |
| E14 diagnostics | ✅ | Correlation IDs, structured endpoint/outcome/category/duration logging and routing/reconciliation diagnostics. |
| E15 measurement | ✅ | Comparable live medians/ranges, handler and provider log timings, descriptive cold/warm samples, local production-build browser readiness and measured polling. Small samples limit tail and general latency claims. |
| E16 E2E | ✅ | Local fixture-controlled smoke desktop/mobile integrated into CI; real AWS isolated workflow and live browser request/hold/cancel on both viewports. No forced provider outage. |
| E17 architecture | ✅ | HLD/LLD, indexed reads, transaction boundaries, pagination, retry, failure modes and privacy in walkthrough §10. |
| E18 AWS efficiency | ✅ | Actual infrastructure, Free plan, service limits and bounded execution logs verified. 24h invocation metric query returned no datapoints; documented workload estimates and cost drivers. |
| Design directions | ✅ | [Clickable gallery](mockups/phase1-directions.html) with desktop/mobile City, Intake, Compare, Journey and Caretaker in two directions. Hearth was approved and implemented in Phase 2. |
| Broader product options | ✅ | [Decision gate](PHASE1_PRODUCT_OPTIONS.md): Hearth approved and implemented. Operational intelligence and the bounded multi-group explorer remain approval-gated. |

## 3. Phase 2 product experience (approved Hearth, 18 Dec)

The approved concept is [Hearth](mockups/phase1-directions.html). Implementation follows the existing API and D-40/D-44–D-64. See [Phase 2 verification](PHASE2_VERIFICATION.md) for screenshots, regression checks, live smoke and limitations.

| Product area | Status | Implementation |
|---|---|---|
| Shell and design system | ✅ | Forest, linen and warm amber; editorial titles; shared controls and status styling; desktop and mobile navigation including the simulated shelter view |
| City and shelter details | ✅ | Actual Amazon Location map with evidence-composition clusters, co-located selection, searchable status-filtered directory, historical occupancy and coverage, accessible report table and source/location labels |
| Intake | ✅ | Group and suitability controls, searchable curated landmarks, map and location pickup, explicit approximate-area confirmation; draft retained |
| Recommendations | ✅ | First contact and alternative options, evidence/filing dates, comparison of arbitrary displayed options, nearby unverified evidence, server-bound confirmation, expiry and retry |
| Referrals and caretaker | ✅ | Simulated role context, timeline, held/reply states, active and completed requests, explicit capacity saves and visible pool counts, version-conflict recovery and release through referral cancellation |
| Accessibility and deployment | ✅ | Six city/intake widths; desktop and mobile fixture workflows and automated checks; live isolated simulated workflows; frontend-only deployment |

External Amazon Location autocomplete is deferred (D-57). Curated landmark search uses the existing bundled records, so no additional geocoding infrastructure or privacy surface is needed. Full localization, real caretaker authentication and provider changes remain deferred.

## 4. Phase 3 operational intelligence and approval gate

Phase 3A was approved on 18 December. The feature branch adds reporting gaps, historical pressure and documented access analysis to Hearth. See [local verification](PHASE3A_VERIFICATION.md) and [cross-device handover](PHASE3A_HANDOVER.md) for the deployment gate and remaining checks.

1. Phase 3A operational intelligence over published historical data. Deployed to production on 19 December.
2. Phase 3B bounded multi-group allocation explorer, approved on 18 December. See the [API](ALLOCATION_API.md), [simulated evaluation](ALLOCATION_EVALUATION.md), [local verification](PHASE3B_VERIFICATION.md) and [cross-device handover](PHASE3B_HANDOVER.md).
3. Phase 4 (approved 19 December): red-team remediation, backend deploy, release merge and production verification are done (`docs/FINAL_VERIFICATION.md`). Left for the team: demo video, making the repository public, and submitting. Feature scope stays frozen.

Preserve private repository visibility, the AWS Free plan, historical evaluation artifacts and baseline tags.

## 5. Earlier plan (kept for history)

MVP phases 0–5 were completed 17 Dec, phase 6 (Bedrock intake) stays off behind a flag while model access is restricted, and the app works fully without it (D-06). The post-MVP plan (D-29) set phases 1 correctness, 2 evaluation, 3 UI, 4 submission; 1 and 2 are done as above.
