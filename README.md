# WarmHandoff

**Where to take someone tonight, and how much to trust that answer.**

WarmHandoff helps a rescue volunteer in Delhi choose a night shelter for the people in front of them. It reads the public occupancy report of the Delhi Urban Shelter Improvement Board (DUSIB), ranks the shelters that suit the group, shows how old each shelter's last report is, and runs the handoff (request, hold, timeout, fallback, arrival) with a full audit trail.

- Live app: https://warmhandoff.vercel.app
- API: https://gykjpr9j12.execute-api.ap-southeast-2.amazonaws.com (`GET /health`, `GET /city`, `GET /insights`)
- Built for Winter Hacks 2026 (WeMakeDevs × AWS). Writeup: [docs/WRITEUP.md](docs/WRITEUP.md)

## What it does

| Screen | What you get |
|---|---|
| **Tonight in Delhi** | Map and directory of every shelter, coloured by its latest report; occupancy among reporting shelters with coverage shown separately; reporting gaps, pressure by shelter type and proximity versus documented suitability (`GET /insights`) |
| **New referral** | Who needs a place (no names), their needs (yes / no / don't know) and a pickup point rounded to ~100 m |
| **Options** | Suitable shelters ranked by evidence and road travel time; the app recommends, asks you to confirm first, or abstains |
| **My referrals** | Request, hold, decline, timeout, fallback to the next option and arrival, with every step audited |
| **Shelter demo** | You play the caretaker (labelled as simulated); replies run the real backend workflow |
| **Allocation explorer** | Several groups and a few shelters with simulated places: compares a greedy plan with the exact best plan under groups-first or people-first objectives (simulation only, no operational writes) |

## What is real and what is simulated

| Real | Simulated (labelled in the app) |
|---|---|
| DUSIB occupancy data, fetched every 3 hours, sanitised and published to S3/DynamoDB | Caretaker replies (hold, decline, place counts, arrival) |
| Ranking, suitability checks, evidence tiers, abstention | Physical dispatch of the group |
| Road travel times from the Amazon Location route matrix | Places in the allocation explorer |
| Referral state machine, holds, timeouts, fallback, audit log | |
| Workspace-isolated sessions, idempotency, conditional writes, rate limits | |

DUSIB has no API for caretakers, so the shelter demo lets you play the caretaker. Every action there goes through the same backend as a real reply would and is stored with `simulated: true`.

## Rules the app follows

- **Missing reports are unknown, never zero.** Occupancy is reported among shelters that reported; coverage is shown separately.
- **Old counts are not tonight's counts.** Every shelter shows the night its numbers describe and when they were filed.
- **Suitability is separate from rank.** A shelter's DUSIB label (Women, Men, Family…) decides who it suits; anything the label doesn't say, or says ambiguously, stays "ask when you call". Ground floor never implies wheelchair access.
- **Abstain when the evidence is thin.** If no suitable shelter reported room for the whole group, the app says so and lists shelters worth calling.
- **No personal data.** No names or phone numbers of anyone; caretaker names, phones and emails are stripped before storage, and ingest fails closed if any survive.
- **Code decides.** Ranking, suitability and trust labels are deterministic rules with tests. The running app uses no generative AI.

## Architecture

```mermaid
flowchart LR
  DUSIB[DUSIB occupancy report<br/>public HTML] -->|every 3 h, one request| ING
  subgraph AWS [AWS ap-southeast-2]
    SCH[EventBridge Scheduler] --> ING[Ingest Lambda<br/>sanitise, parse, validate, decide]
    ING -->|sanitised snapshot| S3[(S3 snapshots<br/>last known good)]
    ING -->|conditional CURRENT pointer| DDB[(DynamoDB<br/>pointer, referrals, pools,<br/>audit events, quotas)]
    APIGW[API Gateway HTTP API<br/>throttled, CORS] --> API[API Lambda]
    API --> DDB
    API --> S3
    API -->|shortlist only| LOC[Amazon Location<br/>route matrix]
    API -->|one-time schedule per hold| SCH2[EventBridge Scheduler] --> EXP[Expiry Lambda]
    EXP --> DDB
    SSM[SSM session key] --> API
  end
  WEB[React app on Vercel] --> APIGW
  WEB -->|map tiles| LOC
```

Snapshots publish only after validation, through a conditional write of the `CURRENT` pointer. A page that is older, regressed or partial is rejected and the previous snapshot keeps serving (see `docs/DECISIONS.md`, D-51, D-60 and D-76).

## Layout

```
backend/   Python 3.12 Lambdas (AWS SAM): ingest, API, expiry; tests in backend/tests; evaluations in backend/eval
frontend/  React + Vite + TypeScript, deployed on Vercel
scripts/   coordinate tools, live concurrency test, benchmarks, browser checks (scripts/e2e), pre-commit hook
docs/      design, decisions, evaluations, verification reports, walkthrough, writeup
```

## Run it

Backend tests: `cd backend && uv sync && uv run pytest -q`

Frontend: `cd frontend && npm ci && npm run dev`, with `frontend/.env.local` (see `frontend/.env.example`):

```
VITE_API_URL=/api
API_PROXY_TARGET=https://<api-id>.execute-api.ap-southeast-2.amazonaws.com
VITE_MAP_REGION=ap-southeast-2
VITE_MAP_KEY=<Amazon Location API key restricted to map tiles and your origins>
```

The Vite dev server proxies `/api` to the deployed API, so the production API never needs to allow `localhost`.

Deploy the backend from `backend/`: `sam build && sam deploy`. `samconfig.toml` holds the stack name, region and production origin, and asks you to confirm every change set. If CloudFormation reports `S3 error: Access Denied`, run `aws login` again first (D-80).

Checks:

- Local fixture-backed browser smoke with axe (no AWS calls): `npm ci` in `frontend` and `scripts/e2e`, then from `scripts/e2e` run `npx playwright install chromium` and `npm run smoke`.
- Live concurrency check: `python scripts/p0_live.py <api-url>` (five competing holds for two places must give exactly two holds).
- Read-only release check at seven widths (axe, CSP, overflow): from `scripts/e2e`, `npm run release`.
- Bounded performance benchmark: `python scripts/benchmark.py <api-url> <frontend-url> 5`.
- Evaluations: `docs/EVALUATION.md` (ranking replay), `docs/ALLOCATION_EVALUATION.md` (allocation oracle), `docs/PHASE3A_VERIFICATION.md` (analytics).

## Documentation

- [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md): how every part works
- [docs/DECISIONS.md](docs/DECISIONS.md): every product, data and engineering decision, with reasons
- [docs/FINAL_VERIFICATION.md](docs/FINAL_VERIFICATION.md) and [docs/FINAL_REMEDIATION_REPORT.md](docs/FINAL_REMEDIATION_REPORT.md): release verification and the red-team remediation
- [docs/PLAN.md](docs/PLAN.md): roadmap
