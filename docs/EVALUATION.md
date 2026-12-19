# Evaluation plan

Every result below is reported with the actual number measured, the date of the data, and known limitations. No metric is reported that was not run.

## 1. Data accuracy
| Check | Method | Pass |
|---|---|---|
| Row parsing | Saved fixtures (17 Dec + each new fetch): parsed rows vs page "Total" row per type (locations, capacity, last-night occupancy, reporting count) | exact match |
| Timestamps | 30 random cells: parsed `reported_at` vs tooltip text | 30/30 |
| Sanitisation | Scan stored snapshots, logs and repo for phone-number / contact-name patterns | 0 hits |
| Coordinates | Every routed shelter inside Delhi bounds; 20 hand-checked against address text | report error distances |
| Statistics | Coverage and occupancy-among-reporting recomputed independently in a notebook | match API |

## 2. Recommendation suitability
Labelled test cases (≥ 30) across needs × locations: assert no ineligible shelter is ever recommended, unknown-suitability shelters only appear as "confirm suitability", accessibility never inferred from floor text. Target: 0 violations.

## 3. Stale-data handling
Inject snapshots with missing nights, all-missing shelters, very old reports, and a failed fetch: assert tier assignment, abstention, and last-known-good fallback.

## 4. Baseline comparison — historical replay (no leakage)
- Decision time T = 23:00 on night N. Information set = only observations with `reported_at < T` (in practice nights ≤ N−1). Ground truth = night N's count, filed the next day.
- Synthetic requests: pickup points sampled near shelters and known hotspots, with need profiles in realistic proportions; fixed seed; published with results.
- Baselines (as run): nearest suitable; nearest with spare beds (any age); freshest with spare beds. All by **straight line**, not drive time: no paid routing in a bulk replay.
- Metrics per policy and per group type: abstention; first contact's report for the previous night showed spare beds; that night's report showed spare beds / full / no report; suitability unknown (call first); spare beds within the first 5 contacts; median and P90 added km vs the nearest suitable shelter; nearer unverified alternatives listed.
- **Reports are not admissions.** A report showing spare beds says beds were unused at the end of that night, not that the shelter would have accepted this group at 23:00.
- **Dev/test split (17 Dec):** nights 11–13 with seed 2026 are dev; nights 14–16 with seed 2027 (new pickups and groups) are test. Thresholds of 0.5, 1 and 2 km for the group-aware hybrid were compared on dev only; the selected one was run once on test. The selection and adoption rules are written in `backend/eval/replay.py` (`select_threshold`, `adopt`) and repeated in `docs/RESULTS.md`.
- Data: two fetches of the 17 Dec page, frozen in `backend/eval/data/` (7 nights). Small sample, reported as such.
- Results: `docs/RESULTS.md` is a **frozen record** of the 17 December run under the v1 suitability rules. Do not regenerate it in place (red-team F-09): `uv run python eval/replay.py run` (from `backend/`) now uses the current rules and rewrites it with the "current" figures (22 lines differ), which are the ones reported in `docs/EVALUATION_ADDENDUM_P0.md`. To reproduce the frozen numbers, check out the tag `pre-p0` and run the same command there (verified 19 Dec: byte-identical). To reproduce the addendum byte for byte, run `uv run python eval/addendum.py` on the current tree.

## 4b. Reference evaluation (replaces manual labelling, D-42)
- Independent reference implementation of suitability, room and outcome rules from the spec (`backend/eval/reference.py`); no production suitability code imported.
- Hand-written golden table of real and adversarial names (`backend/eval/golden_suitability.csv`); boundary tests (`backend/tests/test_boundaries.py`).
- Differential run over all shelters × group types and all replay cases, plus invariants on every production decision. Results and limitations: `docs/REFERENCE_EVAL.md`.

## 5. Concurrent claims
Parallel test: 50 concurrent hold requests on a shelter with capacity for 3 → exactly 3 succeed; idempotent replays return the same result; expired holds are not counted (explicit `expires_at` check).

## 6. Referral failure recovery
Decline, no-answer timeout, caretaker double-tap, volunteer cancel during pending, scheduler firing after confirmation (must no-op). Assert final states and audit trail.

## 7. API failure modes
DUSIB down / changed HTML (validation fails → last-known-good); Amazon Location error (straight-line fallback, labelled); Bedrock unavailable (manual intake); DynamoDB conditional failures (structured 409). Assert structured errors and no crash.

## 8. End-to-end in a real browser
Playwright against the **deployed** Vercel frontend + AWS backend, desktop (1440×900) and mobile (390×844): public city view → volunteer intake → recommendations → referral → caretaker confirm in a second session → arrival; and a decline → fallback path. Screenshots stored as CI artifacts. Manual run on a real phone before submission.
