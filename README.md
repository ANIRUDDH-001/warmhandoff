# WarmHandoff

**Where to take someone tonight, and how much to trust that answer.**

WarmHandoff helps a rescue volunteer in Delhi choose a night shelter for the people in front of them. It reads the public occupancy report of the Delhi Urban Shelter Improvement Board (DUSIB), ranks the shelters that suit the group, says how old each shelter's last report is, and runs the handoff (request, hold, timeout, fallback, arrival) with a full audit trail.

- Live app: https://warmhandoff.vercel.app
- API: https://gykjpr9j12.execute-api.ap-southeast-2.amazonaws.com (`GET /health`, `GET /city`)
- Built for Winter Hacks 2026 (WeMakeDevs × AWS)

## What is real and what is simulated

| Real | Simulated (labelled in the app) |
|---|---|
| DUSIB occupancy data, fetched every 3 hours, sanitised and published to S3/DynamoDB | Caretaker replies (hold, decline, place counts, arrival) |
| Ranking, suitability checks, evidence tiers, abstention | Physical dispatch of the group |
| Road travel times from Amazon Location route matrix | |
| Referral state machine, holds, timeouts, fallback, audit log | |
| Workspace-isolated sessions, idempotency, conditional writes | |

DUSIB has no API for caretakers, so the "shelter view" lets you play the caretaker. Every action there goes through the same backend as a real reply would and is stored with `simulated: true`.

## Rules the app follows

- **Missing reports are unknown, never zero.** Occupancy is reported among shelters that reported; coverage is shown separately.
- **Old counts are not tonight's counts.** Every shelter shows the night its numbers describe and when they were reported.
- **Suitability is separate from rank.** A shelter's label (Women, Men, Family…) decides who it suits; anything the label doesn't say stays "ask when you call".
- **Abstain when the evidence is thin.** If no suitable shelter reported room for the whole group, the app says so and lists shelters worth calling.
- **No personal data.** No names or phone numbers of anyone; pickup points rounded to ~100 m; caretaker contacts stripped before storage.

## Layout

```
backend/   Python 3.12 Lambdas (SAM): ingest, API, expiry; tests in backend/tests
frontend/  React + Vite + TypeScript, deployed on Vercel
scripts/   coordinate tools, live race test, pre-commit hook
docs/      design, decisions, plan, AWS checklist, walkthrough, writeup
```

## Run it

Backend tests: `cd backend && uv sync && uv run pytest -q`

Frontend: `cd frontend && npm ci && npm run dev` with `frontend/.env.local`:

```
VITE_API_URL=https://<api-id>.execute-api.ap-southeast-2.amazonaws.com
VITE_MAP_REGION=ap-southeast-2
VITE_MAP_KEY=<Amazon Location API key restricted to map tiles and your origins>
```

Deploy the backend: `cd backend && sam build && sam deploy --stack-name warmhandoff --region ap-southeast-2 --capabilities CAPABILITY_IAM --resolve-s3 --parameter-overrides AllowedOrigins="http://localhost:5173,https://<your-domain>"`

Live concurrency check: `python scripts/p0_live.py <api-url>` (five competing holds for two places must give exactly two holds; maximum five in-flight requests).

Bounded performance benchmark: `python scripts/benchmark.py <api-url> <frontend-url> 5`.

For the local fixture-backed browser smoke, sync the backend lock with uv and run `npm ci` in `frontend` and `scripts/e2e`. From `scripts/e2e`, run `npx playwright install chromium` followed by `npm run smoke`.

The Hearth interface includes actual shelter map clusters, a searchable accessible directory, seven-night reporting evidence, pickup confirmation, ranked comparison and simulated referral tracking. For accessibility checks, set the PHASE2_AXE environment variable to 1 before running the local smoke. The bounded read-only live map check is scripts/e2e/phase2-city.mjs and the isolated live handoff check is scripts/e2e/live-smoke.mjs.

See [Phase 2 verification](docs/PHASE2_VERIFICATION.md), [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) for how every part works and [docs/PLAN.md](docs/PLAN.md) for the current roadmap.

The Phase 3A branch adds Shelter intelligence to Tonight in Delhi. It uses `GET /insights` for reporting gaps, historical pressure and proximity compared with documented suitability. For the endpoint, local archive-backed browser checks and deferred production deployment, see the [API contract](docs/INSIGHTS_API.md) and [Phase 3A handover](docs/PHASE3A_HANDOVER.md).
