# Final verification (release, 19 Dec 2026)

What was checked before and after the production release, with the results we actually got. Each finding's remediation is in `docs/FINAL_REMEDIATION_REPORT.md`.

- Release merge: `580f85f`, a `--no-ff` merge of `phase4-remediation` into `main`. All 88 earlier commits and both contributors' authorship are preserved (69 by ANIRUDDH-001, 19 by prachi7104). The baseline tags `pre-p0`, `p0-baseline` and `phase2-baseline` are unchanged.
- Backend: stack `warmhandoff`, ap-southeast-2, `UPDATE_COMPLETE` at 07:04 UTC, deployed before the merge.
- Frontend: Vercel production build of `580f85f`, served at https://warmhandoff.vercel.app.

## 1. Local release gate

| Check | Result |
|---|---|
| Backend tests (`uv run pytest`) | 504 passed |
| Frontend unit tests (Vitest) | 9 passed |
| Fixture-backed browser smoke with axe (`scripts/e2e/smoke.mjs`), 1280, 390 and 320 px, including intelligence and allocation | passed |
| `pip-audit` | no known vulnerabilities |
| `npm audit` (production and all dependencies) | 0 vulnerabilities |
| gitleaks, full history (85 commits at the time) | no leaks |
| `git diff --check origin/main...HEAD` | clean |
| `sam validate --lint` | valid |
| CI on the branch head and on `main` after the merge | success |

## 2. Re-verifying Phase 3A and 3B

- **Phase 3A analytics** (`phase3a_audit.py --verify` and the audit's independent recomputation):
  - "agreement: exact on checked fields", 0 mismatches.
  - Shelter 831, which has capacity 0, is left out of capacity comparisons.
  - Type sums equal the city totals.
  - The analytics payload is 238,188 bytes (16,419 gzip).
  - Live `/insights` returns 238,215 bytes for the current snapshot.
- **Phase 3B allocation:**
  - Frozen evaluation: 755 scenarios, 755/755 oracle matches in both groups-first and people-first modes.
  - Generated oracle: 3,600/3,600 per mode.
  - Permutation checks: 14,400, with 0 changes to the exact answer and 0 constraint violations.
  - The greedy plan depended on input order in 661 scenarios, and the two objectives disagreed in 37.
  - The Kashmere Gate example is asserted in `test_allocation`: greedy places 1 group, exact places 2 (shelters 202 and 191).
- **F-03 on real history:** we replayed every consecutive pair of the archived live snapshots, removing one filed cell (the earliest, the newest or a middle one).
  - Before the fix, every case was rejected.
  - After the fix, every case publishes.
  - Pairs that originally published or were skipped keep the same result.

## 3. Mutation review

16 mutants were each run against the full suite in a fresh worktree. 15 were killed; the one survivor is equivalent. The list is in `FINAL_REMEDIATION_REPORT.md`.

## 4. Backend deployment

- **Change set:** 13 in-place modifications, with no replacements and nothing deleted:
  - new Lambda code
  - S3 lifecycle scoped to `state=superseded`
  - `s3:PutObjectTagging` for ingest
  - DynamoDB deletion protection
  - CORS limited to `https://warmhandoff.vercel.app`
  - dependent IAM and schedule updates.
- **Deployment blocker:** the first attempt failed because CloudFormation's own read of the SAM bucket returned "Access Denied". It started working after the project owner ran `aws login` again (D-80).
- **Rollback plan:**
  - Redeploy the saved Phase 2 template, as SAM source or as the processed template from `get-template`, with `--template-body`. Kept outside the repo.
  - Before re-pointing `CURRENT` at an older snapshot, remove its `state=superseded` tag (D-78).
  - It was not needed.

Live checks after the deploy:

| Check | Result |
|---|---|
| `/health`, `/city`, `/insights` | 200; 32 B, 128 KB and 238 KB |
| CORS preflight from `https://warmhandoff.vercel.app` | allowed |
| CORS preflight from `http://localhost:5173` and `https://evil.example` | no allow-origin header |
| Malformed body on `/options` | 400 |
| Bucket lifecycle | one rule, expires only objects tagged `state=superseded` after 30 days; the snapshot being served is untagged |
| DynamoDB deletion protection | on |
| Live Phase 2 frontend against the new backend, before the merge | loads, no console errors |
| `scripts/p0_live.py`, fresh fictional workspaces, at most 5 in-flight requests | same key ×20 gives 1 referral; changed payload gives 409; a second key on the same decision gives 409; all 7 validation cases rejected with structured codes; a stale capacity save gives 409; hold race of 5 referrals for 2 places gives exactly 2 held and 3 refused |

## 5. Production frontend

- **Vercel deployment:**
  - The merge commit is owner-authored, and Vercel built and deployed it ("Deployment has completed").
  - This resolves F-02 without changing any commit's author.
- **Security headers:** the CSP is served together with HSTS, `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy` and `Permissions-Policy`.
- **Map fix in production:** the production MapView chunk contains `setProjection({type:"mercator"})`.
- **Live browser checks:**
  - `scripts/e2e/live-smoke.mjs`: full handoff at 1280×800 (request, simulated hold, arrival, final pool) and at 390×844 (request, simulated hold, cancellation releases the pool). Passed.
  - `scripts/e2e/phase2-city.mjs`: map clustering, co-located selection, over-capacity and no-coordinate filters, and axe. Passed.
- **`scripts/e2e/release-live.mjs` (new, read-only apart from one simulated allocation call per width):**
  - Covers Tonight in Delhi, Shelter intelligence, the allocation explorer, New referral and About, at 320, 375, 390, 768, 1024, 1280 and 1440 px.
  - All 35 page loads passed: no horizontal overflow, no console errors, no CSP violations, and axe WCAG 2.1 AA clean at 390 and 1280.
  - Time until each page was ready: median 1.5 s, slowest 3.2 s (Tonight in Delhi).
  - The first run after the deploy had one 21.9 s load, which we attribute to a Lambda cold start. The second run was within 3.2 s.
- **Screenshots:** in `docs/release-screenshots/`. The full-page captures repeat the sticky header and bottom bar mid-page; that is how Playwright stitches full-page screenshots.

## 6. Performance and cost

- **API latency** (`scripts/benchmark.py`, 5 requests per endpoint, measured from India to ap-southeast-2):

  | Endpoint | Median |
  |---|---|
  | `/city` (128 KB) | 1,347 ms |
  | `/options` | 942 ms |
  | Referral create | 729 ms |
  | Referral read | 605 ms |
  | Decline | 623 ms |
  | Frontend HTML | 148 ms |

  Most of each figure is network round trip, not server time.
- **AWS cost:** Cost Explorer shows $0.00 net for 1–19 December across all services (free tier and credits). The `warmhandoff-monthly` budget ($50) shows $1.21 of actual spend.
- **Not enabled:** no paid feature (DynamoDB PITR, API access logs) was turned on. Both are listed for approval under F-19.

## 7. Limits of this verification

- The map bug the team reported on their desktop could not be reproduced in the emulated browser. The fix is deployed, and it needs a check on the same desktop.
- First scheduled ingest on the new code: 19 Dec 09:39 UTC (no manual DUSIB fetch). CloudWatch decision line: `action: publish`, candidate `20261219T1509-8eb05b-a1a09341`, previous `20261219T1209-3167b3-8442e130`, 1,827 cells, 1,768 overlapping, 0 regressed, 0 withdrawn, 0 warnings, reason "newer or corrected report"; run took 6.1 s, using 107 MB. Both S3 objects of the previous snapshot (`snapshots/…json`, `sanitised/…html.gz`) now carry the tag `state=superseded`, so the 30-day lifecycle rule applies; the new snapshot is untagged. `GET /city` returns `snapshot_id` `20261219T1509-8eb05b-a1a09341`.
- The race test uses fictional workspaces against the real DynamoDB table. It does not touch real shelter records, and no destructive load test was run.

## 8. Public release (19 Dec)

- Repository made public: https://github.com/ANIRUDDH-001/warmhandoff. Signed-out checks returned 200 for the repo page, the README, WRITEUP, ARCHITECTURE, LICENSE, DATA_NOTICE, the source files and `tree/v1.0.0`; untracked internal files return 404. GitHub detects the MIT licence.
- `gitleaks git --log-opts=--all` over the full reachable history: no leaks. The account ID and the support case number are redacted from the current tree but remain in older commits; we chose not to rewrite history.
- Live release check (`scripts/e2e`, read-only), 7 widths from 320 to 1440 px: 35 of 35 page loads passed, with no overflow, console errors or CSP violations, and axe was clean at 390 and 1280 px. Median ready time was 1.5 s. The slowest load was 20 s, for /about at 1280 px, which was a Lambda cold start.
- Local gate at release: ruff clean, 504 pytest passed, 9 vitest passed, and the frontend build succeeded.


## 9. Submission closure (19 Dec, evening)

**Checked again by us in this pass** (head `9feda82`, then this commit):

| Check | Result |
|---|---|
| Branch and tree | `main`, clean, level with `origin/main` |
| History | 98 commits (79 ANIRUDDH-001, 19 prachi7104); tags `pre-p0`, `p0-baseline`, `phase2-baseline`, `v1.0.0` unchanged; no history rewritten |
| ruff / pytest / vitest | clean / 504 passed / 9 passed |
| Frontend production build | succeeded |
| gitleaks, all reachable history | no leaks |
| GitHub Actions `ci` on `9feda82` | success |
| Vercel status on `9feda82` | "Deployment has completed" |
| Signed out: repository, README, both contributor profiles | 200 |
| Live app and `GET /health` | 200; `{"ok": true}` |
| YouTube https://youtu.be/iXyM6gEZPRQ, signed out | playable, unlisted, 175 s, English captions; description links to the app and repository |
| Credit links in the video description (DUSIB, both Commons photos, CC BY 3.0 and 4.0) | all 200 |
| Placeholders in public docs (`to add`, `TODO`, `TBD`) | none |

**Reported earlier, not re-run in this pass:** the live race tests (8-for-3 on 17 Dec; 5-for-2 on 18 Dec and at release), the 755-scenario allocation oracle, the browser runs at seven widths, the benchmarks, and the Cost Explorer reading. Sections 1–8 above give those results.

**Third-party material, decided for submission:**
- DUSIB fixture, snapshots and DUSIB coordinates: the site states "all rights reserved" and gives no open licence. We keep them, outside MIT, because the tests and evaluations need them, with attribution and a removal-on-request route (`DATA_NOTICE.md`). This is not confirmed permission.
- Amazon Location geocodes: AWS Service Terms §82 allow storage with `IntendedUse="Storage"` and forbid putting Location Data under open terms. The notice excludes them from MIT. Whether public hosting counts as permitted storage is not settled by the terms; the 150 entries can be removed if AWS or the team decides so (the app would then list those shelters without a distance).
- Video assets: NASA photo (public domain), Giuseppini photo (CC BY 3.0), "Lightless Dawn" (CC BY 4.0) and map imagery (© AWS, © HERE), all credited in the video description. Narration: Sarvam AI stock voice, disclosed; whether the credits used were paid is for the team to confirm.
