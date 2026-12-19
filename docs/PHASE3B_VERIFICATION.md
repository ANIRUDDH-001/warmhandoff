# Phase 3B verification

18 December 2026 · Local checks on the temporary device. The base was Phase 3A `ff3962cc53df9e1763e8fa597b7714240a5c85e9` (355 backend and nine frontend tests). The production rollback remains `phase2-baseline`, `36e87805e9c586a5fe4844d58d3f9cbf8bd5e82a`.

| Check | Result |
|---|---|
| Backend | 406 pytest cases passed with Python 3.12.15. Ruff passed. Allocation tests include strict boundaries, confirmation invalidation, explicit exclusions, exact capacity, ID ties, quota separation and absence of operational writes. |
| Frontend | Nine Vitest tests passed with Node 24.11.0. TypeScript and production Vite build passed. Allocation is a lazy-loaded route. |
| Independent evaluation | 755 frozen simulated problems matched the oracle in each mode. Zero observed capacity, incompatibility or split-group violations. |
| Historical intelligence | The Phase 3A archive audit reproduced both publication results. Historical data, baselines and frozen evaluation artifacts were preserved. |
| Browser | Original local referral and caretaker smoke passed at 1280 and 390 px. Intelligence and the allocation journey passed at 1280, 390 and 320 px in Chromium. |
| Accessibility | Zero axe WCAG 2 A, AA and 2.1 AA violations in the checked views. Checked keyboard controls, focus, side-by-side desktop results, stacked mobile results and page overflow. |
| Repository | Gitleaks and Git whitespace checks passed. |

The browser tests use the sanitized 17 December 18:09 IST publication. Assessment and calculation use the live code path in the local Python handler. Mocked browser failures cover endpoint absence, stale publication and edits during an in-flight request. The browser checks pair-specific simulated confirmation, a blocked assignment, result invalidation, baseline reorder, different objectives and a fully infeasible outcome. The original referral smoke also exercises confirmation gates, duplicate retry, holds, fallback, arrival, polling recovery and offline state.

## Screen captures

The screenshots are section captures from the actual local browser. Fixed navigation is hidden during the capture so it does not cover the results.

| View | Desktop | Mobile | Narrow mobile |
|---|---|---|---|
| Scenario editor | [1280 px](phase3b-screenshots/scenario-1280.png) | [390 px](phase3b-screenshots/scenario-390.png) | [320 px](phase3b-screenshots/scenario-320.png) |
| Feasibility and simulation confirmation | [1280 px](phase3b-screenshots/confirmation-1280.png) | [390 px](phase3b-screenshots/confirmation-390.png) | [320 px](phase3b-screenshots/confirmation-320.png) |
| Greedy and exact results | [1280 px](phase3b-screenshots/results-1280.png) | [390 px](phase3b-screenshots/results-390.png) | [320 px](phase3b-screenshots/results-320.png) |

## Deferred checks

SAM validation and change-set review, production API Gateway/CORS and service timing, live S3 publication, Vercel promotion, map tiles, and a live isolated referral journey are Phase 4 tasks. This phase used archived inputs and local mocks. Axe is an automated check. Production keyboard, screen-reader and device testing remain part of final field verification. See the [quantitative evaluation](ALLOCATION_EVALUATION.md) and [release verification](FINAL_VERIFICATION.md), where the Phase 4 checks were completed.
