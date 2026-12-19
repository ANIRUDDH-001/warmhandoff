# Phase 3A cross-device handover

**Phase 3A implemented and locally verified; production deployment pending**. The implementation branch is `phase3a-operational-intelligence`. Production deployment and live verification are pending on the original device. Phase 3B awaits explicit approval.

## Revision and scope

| Checkpoint | Revision |
|---|---|
| Phase 2 approved baseline and rollback | `36e87805e9c586a5fe4844d58d3f9cbf8bd5e82a` and tag `phase2-baseline` |
| Phase 1 final | `78b7fe19af2422eceb4f9d687c88275ec09ee398` |
| P0 baseline | tag `p0-baseline` |
| City, detail and filing corrections | `864c165c02ad3f3019386f5a2c793650487d2c51` |
| Analytical domain engine and edge tests | `f63c079437c72752bbf3cb9c932eaf44130cf505` |
| Snapshot-backed read API and integration checks | `7d0e0d5c6cd262fcfa664cc1e42de22d050d618a` |
| Independent archive verifier | `b0d1f676883fa7c5cba50df4f1ae843361e0f86d` |
| Hearth intelligence workspace | `fed30148fbbd3866be8dbc22dc944ff2b22525e8` |
| Local Playwright and axe coverage | `26466496c8394a4bacf310a01cb48420e6173dea` |
| Exact verified implementation and evidence head | `d34ae5e272c82f0c157fff260a7ddf041bcd6ad8` |

The API and projection changes live under `backend/src/warmhandoff`. `domain/history.py` and `domain/insights.py` supply pure facts and metrics. The read route, cache and public metadata are in `api.py`. The projection also applies to new ingested summary objects. Existing snapshots are usable and require no migration. See [the API contract](INSIGHTS_API.md).

The frontend adds the lazy `/insights` route, a City entry, filters and accessible charts, and the scenario comparison. Shelter details reuse the existing endpoint. The intake link uses the normal pickup confirmation. The backend can ship before the frontend; if the frontend ships first, it handles the absent intelligence endpoint within that view and uses the existing city data shape for normal browsing.

The handover adds documentation after the verified implementation revision above. `git rev-parse HEAD` identifies this handover checkout. Main and all historical tags stay at their existing revisions.

The verified feature branch was pushed to private GitHub. The normal handover uses that branch and requires no bundle. Production promotion and all AWS operations remain pending.

## Resume on the original device

```sh
git fetch origin phase3a-operational-intelligence:refs/remotes/origin/phase3a-operational-intelligence
git switch --track origin/phase3a-operational-intelligence
git rev-parse HEAD
git log --oneline phase2-baseline..HEAD
```

If a local branch already exists, switch to it and fast-forward with `git merge --ff-only origin/phase3a-operational-intelligence`. Compare the revision to the verified branch head in the final handover report.

If GitHub is unavailable on the receiving device, a Git bundle created from this feature branch on a device with the complete checkout can be imported into the existing repository:

```sh
git bundle verify warmhandoff-phase3a.bundle
git fetch ./warmhandoff-phase3a.bundle refs/heads/phase3a-operational-intelligence:refs/heads/phase3a-operational-intelligence
git switch phase3a-operational-intelligence
git log --oneline phase2-baseline..HEAD
```

Verify the supplied SHA-256 before import, using `Get-FileHash -Algorithm SHA256` in PowerShell or `sha256sum` where available. The bundle transports committed Git objects. Dependencies and local credentials are installed or accessed on the original device.

## Local checks and configuration

Run these commands from the repository root.

```sh
uv sync --locked --project backend
npm ci --prefix frontend
npm ci --prefix scripts/e2e
npx --prefix scripts/e2e playwright install chromium
npm run check --prefix frontend
npm test --prefix frontend
npm run build --prefix frontend
uv run --project backend python backend/eval/phase3a_audit.py --verify --benchmark
gitleaks git --redact --no-banner
git diff --check phase2-baseline..HEAD
```

Run `uv run pytest -q` and `uv run ruff check .` from `backend/`. Use Python 3.12 as pinned by `backend/.python-version` and a supported Node release (CI uses Node 22). Set `PHASE2_AXE=1` and run `npm run smoke --prefix scripts/e2e`. The smoke starts loopback Vite, replays the Phase 2 referral fixture, generates intelligence through the real API handler in the locked uv environment and serves controlled failure states. `PHASE3A_PYTHON` can select a different Python executable with the locked backend dependencies installed. Optionally set `PHASE3A_SCREENSHOTS` to a directory to save the images. `CHROME_CHANNEL=chromium` can select Playwright's full bundled Chromium.

All requested local regression checks passed. The local deployment toolchain and service credentials were outside the temporary-device work. SAM change-set and deployment verification remain on the original device.

The Vite settings are `VITE_API_URL`, `VITE_MAP_REGION` and `VITE_MAP_KEY`. The local smoke overrides the API to loopback and blanks the map key. Lambda deployment continues to use `TABLE`, `BUCKET`, `SESSION_KEY_PARAM`, `EXPIRY_ARN`, `SCHEDULER_ROLE_ARN`, `SCHEDULE_GROUP`, `REPLY_SECONDS`, `HOLD_MINUTES` and `ROUTING`. Existing SAM stack parameters stay in the original device configuration. Phase 3A adds no credential or environment variable requirement for production.

## Deferred deployment and live verification

1. On the original device, confirm the approved revision, the `winterhacks` browser-auth profile, region `ap-southeast-2`, existing stack `warmhandoff`, existing Vercel project and its production branch. Keep the repo private pending the submission decision.
2. From `backend/`, use the existing stack parameters and original device configuration. Run `sam validate --lint` and `sam build`. Review the change set with the existing SAM deploy procedure. The HTTP API already sends `/{proxy+}` to the API Lambda. The code update makes `GET /insights` available with the current policy and datastore. No new stack or manual route is required.
3. Verify the deployed backend before promoting the frontend. Check `GET /health`, `GET /city`, `GET /insights` and one `GET /shelters/{code}`. Compare their snapshot identities within the same publication window, check allowed-origin CORS, response size and `X-Request-Id`. Send one matching `If-None-Match` for a 304. Check the observed dates, ingest status, positive-capacity denominators and stale notices. Observe the next normal publication for invalidation if available. Use the existing published data and ingest schedule.
4. Promote the same verified frontend revision to the existing Vercel project. A push to its production branch triggers the documented Git deployment. Keep `VITE_API_URL` on the verified stack and preserve the existing map variables.
5. Check desktop and 390px mobile in production. Open City, then Shelter intelligence. Check reporting and pressure, inspect one shelter, change scenario and landmark, and start a fictional referral. Verify that pickup and shelter confirmation still gate the workflow. If exercising a simulated hold, close or cancel it in the isolated workspace. Check the map when the existing key is available and the list fallback when tiles are blocked.

For rollback, restore the previous verified Phase 2 deployment in Vercel first, then rebuild and redeploy backend code from a clean `phase2-baseline` checkout to the same SAM stack with the same parameters. No data migration or deletion is required. Keep rollback changes separate from historical tags and the approved source branch. Recheck the Phase 2 city and referral smoke after rollback.

Phase 3B can reuse the snapshot facts, evidence cutoff, `assess` and `haversine_m`. Any future allocation input needs to keep simulated capacity distinct from the numerical historical record. The remaining submission work is estimated at 1–2 h for Phase 3A deploy and live checks, then 3–5 h for submission preparation and recording. The optional, approval-gated Phase 3B estimate remains 7–12 h if included.
