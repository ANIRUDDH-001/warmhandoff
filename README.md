# WarmHandoff

**Where to take someone tonight, and how much to trust that answer.**

[![WarmHandoff demo video (2 min 55 s)](https://img.youtube.com/vi/iXyM6gEZPRQ/maxresdefault.jpg)](https://youtu.be/iXyM6gEZPRQ)

**Demo video (2:55):** https://youtu.be/iXyM6gEZPRQ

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
docs/      architecture, decisions, evaluations, verification reports, walkthrough, writeup
```

## Run it

### Prerequisites

- Python 3.12 and [uv](https://docs.astral.sh/uv/) (backend)
- Node.js 22 (as in CI) with npm (frontend and browser checks)
- For your own deployment:
  - AWS SAM CLI, and the AWS CLI signed in to an account that can use Lambda, API Gateway, DynamoDB, S3, EventBridge Scheduler, SSM Parameter Store and Amazon Location;
  - a Vercel project, or any static host.

### Local

Backend tests (no AWS calls): `cd backend && uv sync && uv run pytest -q`

Frontend: `cd frontend && npm ci && npm run dev`. Put these settings in `frontend/.env.local` (see `frontend/.env.example`):

```
VITE_API_URL=/api
API_PROXY_TARGET=https://<api-id>.execute-api.ap-southeast-2.amazonaws.com
VITE_MAP_REGION=ap-southeast-2
VITE_MAP_KEY=<Amazon Location API key restricted to map tiles and your origins>
```

The Vite dev server proxies `/api` to a deployed API, so the production API never needs to allow `localhost`. Without `VITE_MAP_KEY` the app shows a "Map unavailable" notice, and the list views still work.

### Deploy your own backend

1. Create the session-signing key, a random secret that never leaves AWS:
   `aws ssm put-parameter --name /warmhandoff/session-key --type SecureString --value "$(openssl rand -base64 48)"`
2. `cp backend/samconfig.example.toml backend/samconfig.toml`, then set `AllowedOrigins` to your frontend's origin.
3. From `backend/`: `sam build && sam deploy`. Review the change set before you confirm it. If CloudFormation reports `S3 error: Access Denied`, sign in again (`aws login`) and retry (D-80).
4. The ingest runs every 3 hours. Until the first snapshot is published the API answers `503 no_data`; to publish one sooner, invoke the ingest function once by hand.
5. For the map, create an Amazon Location API key that allows only `geo-maps:GetTile` and `geo-maps:GetStaticMap` for your origins, and set it as `VITE_MAP_KEY` in your frontend's environment.

The stack uses Lambda, API Gateway, DynamoDB on-demand, S3, EventBridge Scheduler and Amazon Location. It sets no reserved concurrency, keeps logs for 3 days and is throttled at the stage. Teardown steps are in [docs/SUBMISSION_CHECKLIST.md](docs/SUBMISSION_CHECKLIST.md).

Checks:

- Local fixture-backed browser smoke with axe (no AWS calls): `npm ci` in `frontend` and `scripts/e2e`, then from `scripts/e2e` run `npx playwright install chromium` and `npm run smoke`.
- Live concurrency check: `python scripts/p0_live.py <api-url>` (five competing holds for two places must give exactly two holds).
- Read-only release check at seven widths (axe, CSP, overflow): from `scripts/e2e`, `npm run release`.
- Bounded performance benchmark: `python scripts/benchmark.py <api-url> <frontend-url> 5`.
- Evaluations: `docs/EVALUATION.md` (ranking replay), `docs/ALLOCATION_EVALUATION.md` (allocation oracle), `docs/PHASE3A_VERIFICATION.md` (analytics).

## Documentation

- [docs/WRITEUP.md](docs/WRITEUP.md): the submission writeup (problem, what we built, where AWS fits, results, limits)
- [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md): how every part works
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): API contract, data model, state machine and publication rules
- [docs/DECISIONS.md](docs/DECISIONS.md): every product, data and engineering decision, with reasons
- [docs/FINAL_VERIFICATION.md](docs/FINAL_VERIFICATION.md) and [docs/FINAL_REMEDIATION_REPORT.md](docs/FINAL_REMEDIATION_REPORT.md): release verification and the red-team remediation
- [docs/EVALUATION.md](docs/EVALUATION.md), [docs/RESULTS.md](docs/RESULTS.md) (frozen v1) and [docs/EVALUATION_ADDENDUM_P0.md](docs/EVALUATION_ADDENDUM_P0.md) (corrected suitability): ranking replay
- [docs/PLAN.md](docs/PLAN.md): roadmap and phase history

## Licence and data

Code and the team's documentation are under the [MIT licence](LICENSE). DUSIB data, the archived snapshots, the stored shelter coordinates and map imagery are **not** covered by it; see [DATA_NOTICE.md](DATA_NOTICE.md) for sources, attribution and terms.
