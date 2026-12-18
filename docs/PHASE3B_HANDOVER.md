# Phase 3B cross-device handover

Phase 3B is the final feature expansion. The working branch is **`phase3a-operational-intelligence`**, per the latest instruction. Its history contains both Phase 3A and Phase 3B. Deploy only after the Phase 4 approval gate, from the original device.

## Revision and changed files

| Checkpoint | Revision or path |
|---|---|
| Production baseline and rollback | `36e87805e9c586a5fe4844d58d3f9cbf8bd5e82a` (`phase2-baseline`) |
| Verified Phase 3A base | `ff3962cc53df9e1763e8fa597b7714240a5c85e9` |
| Exact allocation, greedy, permutation sweep, oracle | `4ddbba1cfc3672e33c35677f886de688eee5c90e` · `backend/src/warmhandoff/domain/allocation.py`, `backend/eval/allocation_eval.py` |
| API, quota and regression tests | `ccc93762982c1aecd0b2bd4c7c7fc8d42fb8748c` · `backend/src/warmhandoff/api.py`, `allocation_api.py`, `backend/tests/test_allocation.py` |
| Shared intake choices | `6d0667e51a53e8ae85c1fe470cfcdf3c46b76966` · `frontend/src/intakeFields.ts`, `pages/Intake.tsx` |
| Hearth explorer | `ef5694a45398483b418193d6211baacefefe87df` · `frontend/src/allocation.ts`, `api.ts`, `App.tsx`, `pages/Allocation.tsx`, `pages/Allocation.css`, `pages/Insights.tsx` |
| Confirmation fixture and narrow layout | `402f4b5f22b12cd86686a73ef1fca6d46f0c18ea`, `821459b8547bc730ba16f0b97251c9a0a0fc34c2` |
| Final implementation and test revision | `a398415e0df4b75e0a87f7753626f09f61edcd4b` · `scripts/e2e/allocation.mjs`, `allocation_fixture.py`, `smoke.mjs`, `.github/workflows/ci.yml` |

The final revision is recorded with the handover delivery. After import, compare it with `git rev-parse HEAD` and inspect the full change list with `git diff --name-status ff3962cc53df9e1763e8fa597b7714240a5c85e9..HEAD`. Existing baselines, prior evidence and deployment configuration are retained.

## Transfer to the original device

The private remote was reachable. Use the existing feature branch for transfer and the delivered SHA to identify the exact handover revision.

```sh
git fetch origin phase3a-operational-intelligence:refs/remotes/origin/phase3a-operational-intelligence
git switch phase3a-operational-intelligence
git merge --ff-only origin/phase3a-operational-intelligence
git rev-parse HEAD
git log --oneline phase2-baseline..HEAD
```

For a checkout with no local branch, use `git switch --track origin/phase3a-operational-intelligence`. If GitHub is unavailable on the receiving device, a verified checkout can export all branch objects with `git bundle create warmhandoff-phase3b.bundle phase3a-operational-intelligence`. Transfer it privately and compare its supplied SHA-256 using `Get-FileHash -Algorithm SHA256` or `sha256sum`. Fetch into a temporary remote-tracking ref so the working branch is only advanced after inspection.

```sh
git bundle verify warmhandoff-phase3b.bundle
git fetch ./warmhandoff-phase3b.bundle refs/heads/phase3a-operational-intelligence:refs/remotes/handover/phase3a-operational-intelligence
git switch phase3a-operational-intelligence
git merge --ff-only handover/phase3a-operational-intelligence
git rev-parse HEAD
```

For a new local branch from a bundle, use `git switch -c phase3a-operational-intelligence refs/remotes/handover/phase3a-operational-intelligence`.

## Local setup and verification

```sh
uv sync --locked --project backend
npm ci --prefix frontend
npm ci --prefix scripts/e2e
npx --prefix scripts/e2e playwright install chromium
uv run --locked --project backend ruff check backend
uv run --locked --project backend pytest backend/tests -q
npm test --prefix frontend
npm run check --prefix frontend
npm run build --prefix frontend
uv run --locked --project backend python backend/eval/phase3a_audit.py --verify
uv run --locked --project backend python backend/eval/allocation_eval.py
uv run --locked --project backend python scripts/e2e/allocation_fixture.py --benchmark
gitleaks git --no-banner --redact
git diff --check phase2-baseline..HEAD
```

Set `PHASE2_AXE=1` and run `npm run smoke --prefix scripts/e2e` for referrals, intelligence and allocation. Optional local test variables are `PHASE3A_PYTHON`, `CHROME_CHANNEL`, `PLAYWRIGHT_BROWSERS_PATH`, and screenshot directories `PHASE2_SCREENSHOTS`, `PHASE3A_SCREENSHOTS` and `PHASE3B_SCREENSHOTS`. The lockfiles cover Python 3.12 and Node dependencies. The browser runner overrides the local API URL and leaves the tile key blank.

Frontend production variables are `VITE_API_URL`, `VITE_MAP_REGION` and `VITE_MAP_KEY`. The existing Lambda configuration supplies `TABLE`, `BUCKET`, `SESSION_KEY_PARAM`, `EXPIRY_ARN`, `SCHEDULER_ROLE_ARN`, `SCHEDULE_GROUP`, `REPLY_SECONDS`, `HOLD_MINUTES` and `ROUTING`. `SESSION_KEY` is a local test override. Continue to use the original device's configuration and browser-auth profile. Neither Phase 3A nor Phase 3B needs a new production variable.

## Phase 4 deployment and live smoke

1. Confirm approval, exact branch head, repository privacy, the existing `warmhandoff` SAM stack in `ap-southeast-2` and the existing Vercel project's production branch. Verify current Phase 2 backend and frontend revisions for rollback. Preserve the Free plan.
2. From `backend/`, run `sam validate --lint` and `sam build`. Use the original device's existing SAM parameters and `winterhacks` profile. Review the change set before applying it to the existing stack. Both additions use the existing API proxy. The snapshot retains its existing shape and requires no migration. Check that the template proposes no unexpected resources, replacements, IAM or cost changes.
3. Deploy the backend first. Verify `GET /health`, `GET /city`, `GET /insights` and `GET /shelters/{code}`. Confirm matching publication IDs within the same refresh window, allowed-origin CORS and response correlation IDs. Confirm a public 304 using the returned ETag and verify numerical reporting and stale messages. Check the next normal publication for refreshed metadata when it is available.
4. Open a fresh volunteer session and call `POST /allocation/explore` using the [contract](ALLOCATION_API.md). Verify an authenticated assessment and calculation, one unknown acknowledgement and one explicit exclusion. Test one invalid input and verify 400, check `private, no-store` and CORS preflight for the POST, and confirm the workspace's referrals and caretaker pool did not change. Compare live timing separately from the local benchmark.
5. After cloud checks, promote the frontend from the same verified revision using the existing Vercel project. Keep the production backend and map configuration. The frontend keeps City, intelligence and referrals available if allocation is missing. Deploying the backend first permits route verification while the old frontend remains live.
6. Smoke the combined UI at desktop and mobile widths. Open City, inspect a report and test map fallback. Open intelligence, filter and check historical evidence. Open allocation, run the competition and fairness presets, then test a confirmation and edit invalidation. Live DUSIB labels or coordinates can change, so re-validate demo outcomes on the published data before recording. Start an isolated fictional referral, check pickup and suitability gates, caretaker hold and cancellation or arrival. Use a fresh workspace and close the demo cases.

For rollback, restore the last approved Vercel production deployment first. Use a clean `phase2-baseline` checkout to rebuild and redeploy backend code to the same stack with the same existing parameters. Keep the data, stack and historical tags. Verify City, shelter detail, and an isolated referral journey after rollback.

## Submission

After live verification, record the under-three-minute demo on the verified deployment. Show the problem, historical evidence, an isolated referral, then the known capacity conflict, exact allocation and the fairness trade-off. Use fictional inputs and label simulated places on screen. Include the AWS architecture and simulation limits in the short writeup, update the README with the verified status, capture production screenshots, and confirm submission visibility and links with the team before changing repository visibility.
