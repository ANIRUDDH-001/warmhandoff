# Phase-wise implementation plan

Deadline: **Sun 20 Dec 23:59 IST** (target submission Sun 20:00). Each phase ends with tests green, commit, push.

| Phase | When | Deliverable | Exit check |
|---|---|---|---|
| 0. Foundations | Thu PM | Repo layout, CI (tests + gitleaks), pre-commit, SAM skeleton, budgets, log retention, teardown script | CI green on GitHub |
| 1. Data pipeline | Thu PM–Fri AM | Parser + sanitiser + validator on saved fixtures; ingest Lambda; S3 snapshots; DynamoDB tables; Scheduler; coordinates (DUSIB + fix + Stored geocode) | Live ingest run in AWS matches page totals exactly |
| 2. Decision engine | Fri AM | Suitability rules, evidence tiers, ranking, abstention, route-matrix shortlist; public read API | Suitability test suite 0 violations |
| 3. Referral workflow | Fri PM | Sessions/auth (per D-07), holds with transactions, idempotency, state machine, Scheduler timeouts, fallback, audit | Concurrency + failure-recovery tests pass |
| 4. Frontend (after mockup approval) | Fri PM–Sat | City view, intake, results, referral timeline, caretaker view; Vercel deploy | Playwright e2e desktop + mobile on deployed stack |
| 5. Evaluation | Sat | Historical replay vs baseline; data-accuracy report | `docs/RESULTS.md` with real numbers |
| 6. Optional | Sat (if time) | Bedrock intake (if unblocked) | Feature flag on, tests pass |
| 7. Submission | Sun | Video (< 3 min), writeup with AI disclosure, Builder Center blog, repo public, final verification | Submitted by 20:00 IST |

Backend phases 0–3 proceed while UI mockups await approval.
