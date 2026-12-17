# Phase-wise implementation plan

Deadline: **Sun 20 Dec 23:59 IST** (target submission Sun 20:00). Each phase ends with tests green, commit, push.

| Phase | When | Deliverable | Exit check |
|---|---|---|---|
| 0. Foundations | Thu PM | Repo layout, CI (tests + gitleaks), pre-commit, SAM skeleton, budgets, log retention, teardown script | CI green on GitHub |
| 1. Data pipeline | Thu PM–Fri AM | Parser + sanitiser + validator on saved fixtures; ingest Lambda; S3 snapshots; DynamoDB tables; Scheduler; coordinates (DUSIB + fix + Stored geocode) | Live ingest run in AWS matches page totals exactly |
| 2. Decision engine | Fri AM | Suitability rules, evidence tiers, ranking, abstention, route-matrix shortlist; public read API | Suitability test suite 0 violations |
| 3. Referral workflow | Fri PM | Sessions/auth (per D-07), holds with transactions, idempotency, state machine, Scheduler timeouts, fallback, audit | Concurrency + failure-recovery tests pass |
| 4. Frontend (after mockup approval) | Fri PM–Sat | City view, intake, results, referral timeline, caretaker view; Vercel deploy | Manual desktop + mobile run on deployed stack (done 17 Dec) |
| 5. Evaluation | Sat | Historical replay vs baseline; data-accuracy report | `docs/RESULTS.md` with real numbers |
| 6. Optional | Sat (if time) | Bedrock intake (if unblocked) | Feature flag on, tests pass |
| 7. Submission | Sun | Video (< 3 min), writeup with AI disclosure, Builder Center blog, repo public, final verification | Submitted by 20:00 IST |

Backend phases 0–3 proceed while UI mockups await approval.

## Post-MVP plan (approved 17 Dec, D-29)

| Phase | When | Deliverable | Acceptance |
|---|---|---|---|
| 1. Correctness ✅ done 17 Dec | Thu–Fri AM | Server-stored decisions (15 min, workspace-scoped); referral + idempotency key in one transaction; one place pool per shelter with optimistic version, holds never write it; group confirmation required when suitability unknown (server-enforced); intake note removed; tile-failure detection + list fallback; Chromium/Firefox/WebKit check | Forged/expired decisions rejected; 20 same-key parallel creates → 1 referral; no oversell under concurrent holds + edits; hold without confirmation → 409; no blank map; regression tests for every defect |

**Phase 2 result (17 Dec):** replay harness with a leakage guard, three baselines, a dev/test evaluation of a group-aware hybrid ranking, and an automated reference evaluation that replaces manual labelling (`backend/eval/`, `docs/REFERENCE_EVAL.md`). The hybrid cut extra distance for general referrals (median 2.2 → 0.15 km on test) but sent 3 of 360 test cases to a shelter whose report showed it full, against 1 for the current ranking, and failed the pre-registered rule; the current ranking is retained (D-40). Manual labelling was replaced by an independent reference evaluator, a hand-written golden table, adversarial names and boundary tests (D-42). It found and fixed two parser bugs and a crash (D-43), and reports three open spec divergences (F1, F4, F5) for the team to decide. **Phase 2 done.**

**Phase 1 result (17 Dec):** all acceptance checks pass on the deployed stack (see `docs/AWS_CHECKLIST.md`). One exception: Firefox could not be launched by Playwright on this machine (`spawn UNKNOWN`), so the map fallback is verified in Chromium and WebKit only.
| 2. Evaluation | Fri | Replay harness (23:00 cut-off, reported_at leakage guard), 4 baselines, fixed seed, labelled cases, `docs/RESULTS.md`; ranking change only if it measurably helps | 0 suitability violations; fewer full/unverified sends without exceeding the stated travel cost |
| 3. UI | Fri–Sat | Mockups first: clustering, compact legend, shelter drawer, #1 vs #2 comparison, landmark search, sticky actions, caretaker pool panel; then build; Hindi/English text | Approved mockups; keyboard + slow-network checks |
| 4. Submission | Sun | Video, writeup, teardown, repo public | Submitted before 20:00 IST |
