# Final remediation report

What happened to each finding of the red-team audit (19 Dec 2026, run against `phase3a-operational-intelligence` at `5f2d6a4`).

All fixes are on branch `phase4-remediation`. Each fix has a test that fails on the code before the fix: we ran the new tests against the old source to check. Release status and live results are in `docs/FINAL_VERIFICATION.md`.

| Finding | Severity | Outcome | Where |
|---|---|---|---|
| F-01 Fallback freshness judged on DUSIB's empty midnight column | High | **Fixed.** Freshness uses the newest night with a filed report. A fallback is allowed only if the stored option's facts still match the current snapshot (D-75). | `e6412b1` |
| F-02 Vercel blocks deployments of teammate-authored commits | High | **Explained.** Commits authored by the project owner deploy and teammate-authored commits are blocked. This is consistent with Vercel Hobby only building private-repository commits by the account owner. The release merge is an owner-authored `--no-ff` merge commit. Vercel builds the merge commit, so no history is rewritten or re-authored. | release merge |
| F-03 One withdrawn cell made a whole page rejected | Medium | **Fixed.** Withdrawn and untimed cells count towards a more-than-5% partial-page limit. Within that limit the page publishes, and withdrawn cells are shown as unknown (D-76). | `bb4d7eb` |
| F-04 Global rate limits let one client lock everyone out | Medium | **Fixed.** Limits now apply per source (gateway source IP, stored only as an HMAC per window), then per workspace, then globally. When the route-matrix budget runs out, the app uses labelled straight-line estimates (D-77). | `6085610` |
| F-05 Malformed bodies returned 500 | Low | **Fixed.** Deep nesting and invalid base64 now return a structured 400. | `7023bf8` |
| F-06 Lifecycle rule could delete the snapshot being served | Low | **Fixed.** Only objects tagged `state=superseded` expire, and ingest tags a snapshot only after a newer one is published (D-78). | `d747f1e` |
| F-07 `localhost` in the production CORS allow-list | Low | **Fixed.** Production allows only `https://warmhandoff.vercel.app`. Local development uses a Vite proxy, and `samconfig.toml` pins the parameter. | `27e9c48` |
| F-08 No residue check for emails or reporter names | Low | **Fixed.** Ingest fails closed if any phone number, email address or "Reported by" text survives sanitising. | `0f31cff` |
| F-09 `RESULTS.md` no longer regenerates from the current replay | Low | **Documented.** `RESULTS.md` is a frozen v1 record, reproduced byte for byte from tag `pre-p0`. The addendum reproduces from `eval/addendum.py`. | `2fbe4e7` |
| F-10 Ranking trusted coordinates without a Delhi bounds check | Low | **Fixed.** Shelters with non-finite or out-of-Delhi coordinates are listed as having no location and are never ranked on distance. | `d3a40d9` |
| F-11 No Content-Security-Policy | Low | **Fixed.** A strict CSP (`script-src 'self'`, API and map hosts only, `frame-ancestors 'none'`) was checked against the built app: no violations, map and data load. | `75a9cc4` |
| F-12 Any volunteer can mint a caretaker token for its own workspace | Info | **By design.** Caretaker replies are simulated and labelled as such in the app, video and writeup. Real caretaker authentication needs DUSIB authorisation and is out of scope. | — |
| F-13 Tokens last 12 h and cannot be revoked one by one | Info | **Documented.** Tokens are stateless HMAC tokens scoped to one anonymous workspace. Rotating the SSM key revokes all of them. | WALKTHROUGH §5 |
| F-14 `ruff format` would reformat 32 files | Info | **Not changed.** It is cosmetic only, and reformatting both contributors' files is unrelated large-scale churn. `ruff check` passes in CI. | — |
| F-15 Labels naming both women and men wrongly excluded people | Info | **Fixed.** Conflicting gender words, or a mixed-floors label that would exclude someone, now give "unknown, ask when you call". No current shelter is affected. | `697ef39` |
| F-16 "Verified optimal" overstated the oracle's scope | Info | **Fixed wording.** The oracle covers the solver, not `feasible_matrix`. Probes and presets cover the filter. | `2fbe4e7` |
| F-17 Stored legacy summary says 20 over capacity; read paths compute 19 | Info | **Left as is.** It is a Phase 2 field that the new read paths recompute (shelter 831 has capacity 0). It is not shown in the UI. | — |
| F-18 Map chunk is 1,032 kB | Info | **Not changed.** It is already lazy-loaded behind the map, and splitting MapLibre is not worth the risk this close to release. | — |
| F-19 No PITR, no API access logs, no deletion protection, no ingest decision log | Info | **Partly fixed.** DynamoDB deletion protection is on, and ingest logs each publish, skip or reject decision. PITR and API access logs cost money, so they are left off pending approval. | `2fbe4e7`, `bb4d7eb` |
| F-20 Internal working documents are tracked | Info | **Resolved 19 Dec.** Agent configuration, handovers, the superseded design spec and mockups were removed from the tree and archived privately; the engineering handover became `docs/ARCHITECTURE.md`. Earlier commits still contain them. No secrets or personal paths were found. | release cleanup |

## Review of test quality

Mutation review: we made 16 deliberate code mutations to the fixed areas and ran the full suite against each.
- 15 were killed: solver capacity, radius edge, hold capacity, stale confirmation, new night, empty-column lift, regression guard, partial threshold, token signature, per-source quota, retire target, Delhi bounds, email residue, conflicting labels and expire-on-read.
- One survived, and it is equivalent: the `expires_at > :now` write condition compares against the caller's own clock, so removing it cannot change the outcome. The guard that actually stops a late write is the version condition. The new test `test_an_action_prepared_before_expiry_cannot_commit_after_it` kills its removal.

No tests were deleted, no assertions weakened and no expected evaluation output was written into production code. The frozen evaluation data is unchanged.
