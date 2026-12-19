# WarmHandoff: architecture and contracts

A compact engineering reference. [WALKTHROUGH.md](WALKTHROUGH.md) explains the reasoning, [DECISIONS.md](DECISIONS.md) records why each rule exists, and [INSIGHTS_API.md](INSIGHTS_API.md) and [ALLOCATION_API.md](ALLOCATION_API.md) document the Phase 3 routes in full.

## Product in one paragraph
Rescue volunteers in Delhi pick a night shelter for someone outside tonight. DUSIB publishes a public occupancy report with per-shelter counts, each carrying its own "reported … on … at" timestamp. WarmHandoff ingests the report every 3 hours. It ranks shelters within 12 km first by evidence (did last night's report show room for the whole group?) and then by travel time, and it *abstains* when the evidence is too weak. The volunteer then starts a referral, which a shelter caretaker holds, declines or marks as arrived. **Caretakers are simulated in the demo**, but they run the real backend workflow. Deterministic code makes every decision; the running application uses no generative AI.

## Architecture
```
DUSIB HTML ──(EventBridge Scheduler, 3 h)──► IngestFunction ──► S3 (sanitised snapshot JSON) + DynamoDB CURRENT pointer
Browser (Vercel) ──► API Gateway HTTP API (stage throttle 20 rps / burst 40) ──► ApiFunction ──► DynamoDB, S3, Amazon Location
                                                                                   └──► Scheduler one-time schedules ──► ExpiryFunction
EventBridge Scheduler (5 min) ──► ExpiryFunction {"reconcile": true}  (DUE-marker backstop)
```
- **Code** lives in `backend/src/warmhandoff/`:
  - `api.py`: routes, validation, rate limits, error mapping;
  - `referrals.py`: the Store (state machine, capacity, idempotency, expiry);
  - `domain/`: `suitability.py` and `ranking.py` (referral decisions), `history.py` and `insights.py` (Shelter intelligence), `allocation.py` (exact and greedy plans);
  - `allocation_api.py`: validation for the allocation explorer;
  - `ingest/`: fetch, parse, sanitise and publish (`pipeline.py`).
- **Infrastructure** is `backend/template.yaml`. Logs are kept for 3 days. There is no reserved concurrency, because the account limit is 10. Application-level limits apply per source, then per workspace, then globally (D-77).
- **Configuration (names only):**
  - Lambda environment: `TABLE_NAME`, `BUCKET_NAME`, `SCHEDULER_ROLE_ARN`, `SCHEDULE_GROUP`, `REPLY_SECONDS` (180), `HOLD_MINUTES` (30).
  - SSM SecureString `/warmhandoff/session-key`: the HMAC key for session tokens, created outside the template.
  - Stack parameter `AllowedOrigins`.
  - Frontend: `VITE_API_URL`, `VITE_MAP_REGION` and `VITE_MAP_KEY` (an Amazon Location key restricted to map tiles and to the app's origins; D-26).

## API contract
All bodies are JSON. Unknown fields are rejected (`400 unexpected_field`). Errors have the shape `{"error": {"code", "message", "detail"?}}`.

| Route | Role | Notes |
|---|---|---|
| `GET /health`, `GET /city`, `GET /insights`, `GET /shelters/{code}` | public | derived from the snapshot; read-only and cacheable (may return 304) |
| `POST /sessions` → volunteer token; `POST /sessions/caretaker` (volunteer token) → caretaker token for the same demo workspace | – | demo workspace model, **not production authentication** |
| `POST /options` | volunteer | body `{people:[{category, needs:{wheelchair,deaddiction,unwell}}], pickup:{lat,lng}, after_referral?}` → `decision_id`, outcome `recommend`/`confirm_first`/`abstain`, options, `unverified_nearby`, `policy_version`; stores a receipt |
| `POST /allocation/explore` | volunteer | simulation only; compares the greedy and exact plans and writes nothing to referrals ([ALLOCATION_API.md](ALLOCATION_API.md)) |
| `POST /referrals` | volunteer | `Idempotency-Key` header; body `{decision_id, choice, confirm_code?, confirmed_suitability?, confirmed_capacity?}` → 201 for a new referral, 200 for a replay |
| `GET /referrals`, `GET /referrals/{rid}`, `GET /referrals/{rid}/events` | volunteer | scoped to the workspace (another workspace gets 404); cursor-paginated, `limit` 1–100 |
| `POST /referrals/{rid}/cancel` `/fallback` `/extend` | volunteer | fallback needs the same confirmation fields for the next option |
| `GET /caretaker/referrals` | caretaker | open referrals, pools and `decline_reasons`; cursor-paginated |
| `PUT /caretaker/places/{code}` | caretaker | `{free, version}`; version required (0 for a new pool) |
| `POST /caretaker/referrals/{rid}/confirm` `/decline` `/arrived` `/extend` | caretaker | confirm takes `{hold_minutes?}`; decline takes `{reason ∈ full, cannot_take_group, needs_not_met, closed}` |

Status codes:
- **400:** invalid input or cursor. Codes include `invalid_json`, `unexpected_field`, `invalid_people`, `invalid_pickup`, `outside_delhi`, `invalid_decision`, `invalid_confirmation`, `idempotency_key`, `invalid_places`, `invalid_version`, `invalid_reason` and `invalid_minutes`.
- **401:** `unauthorised`.
- **404:** `not_found`.
- **409:** stale or conflicting state, by area:
  - decision: `decision_expired`, `decision_unknown`, `decision_used`, `idempotency_conflict`;
  - confirmation: `incompatible`, `confirm_suitability`, `confirm_capacity`, `confirmation_mismatch`;
  - pool: `pool_changed` (`detail` holds the current pool), `below_held`, `no_pool`, `not_enough_places`;
  - lifecycle: `invalid_state`, `extension_used`, `options_exhausted`, `options_stale`, `no_options`.
- **413:** `too_large`.
- **429:** `rate_limit`, sent with `Retry-After`.
- **503:** `busy` (DynamoDB conflict or throttle; retry), `no_data`.

## DynamoDB model
One table with keys `pk`/`sk`. The TTL attribute `ttl` is used for cleanup only; correctness relies on explicit `expires_at` checks.

| pk | sk | Item |
|---|---|---|
| `CURRENT` | `SNAPSHOT` | pointer to the S3 snapshot: version, `last_night`, frontier, cells, semantic hash |
| `INGEST` | `LAST` | outcome of the last ingest run |
| `WS#{ws}` | `DEC#{id}` | stored recommendation and receipt (15 min) |
| `WS#{ws}` | `DECREF#{decision}` | one referral per recommendation (D-49) |
| `WS#{ws}` | `IDEM#{key}` | `{rid, hash, retain_until}`, kept at least 24 h (D-46) |
| `WS#{ws}` | `REF#{rid}` | referral: state, version, `attempt_seq`, current option, options, tried, confirmation, `expires_at`, receipt |
| `WS#{ws}#REF#{rid}` | `EV#{ms}#…` | append-only audit events (written only with `attribute_not_exists`) |
| `WS#{ws}` | `POOL#{code}` | simulated place pool `{free, held, version}`; `available = free − held` |
| `DUE` | `{at:010d}#{ws}#{rid}#{seq}` | expiry marker for the reconciler (queried with `sk ≤ now`) |

## Referral state machine (`referrals.TRANSITIONS`)
- REQUESTED → HELD, DECLINED, EXPIRED or CANCELLED.
- HELD → HELD (extension), ARRIVED, EXPIRED or CANCELLED.
- DECLINED, EXPIRED or CANCELLED → REQUESTED: a fallback to the next stored option, with a new `attempt_seq`.
- ARRIVED is terminal.

Every write is conditional on `version` and the current state. A write that needs an open referral also requires `expires_at > now`; expiry requires `expires_at <= now`, so the exact deadline belongs to expiry. Events are appended in the same transaction.

## Capacity invariants
- 0 ≤ held ≤ free ≤ bound. The bound is the listed capacity, or 500 when capacity is 0 or unknown.
- A save needs the current version and `free ≥ held`.
- A hold needs `available ≥ n`. A release needs `held ≥ n`. An arrival needs `held ≥ n` and `free ≥ n`.
- Overdue holds are swept before saves and holds.
- Each pool change happens in one transaction with the referral change.

## Expiry and schedules
- Each deadline creates one one-time Scheduler schedule named `wh-{rid}-{seq}-{at}`, with 2 retries. The DUE marker is written in the same commit transaction.
- If scheduling fails, `schedule_failed` is logged. The referral still expires through the reconciler (every 5 minutes, at most 100 markers per run) and through lazy expiry on every read.
- Events for an old attempt or an already closed referral do nothing and log `stale_expiry_event`.

## Ingestion and publication policy (D-51)
- Each run fetches, parses, sanitises (caretaker names and phone numbers are stripped), validates, writes the snapshot to S3, then moves CURRENT conditionally.
- A snapshot publishes only if it is newer: by observed night first, then by the newest per-cell report time. `page_generated_at` is not evidence (D-24). Corrections publish.
- Unchanged content is skipped.
- Partial pages are rejected: a page is partial when more than 5% of previously reported cells on shared nights are missing.
- CURRENT moves only if it still points at the version read at the start of the run. The previous snapshot is then tagged `state=superseded`, and an S3 lifecycle rule removes superseded snapshots after 30 days.
- The four times stay distinct: `observed_night`, `reported_at`, `page_generated_at`, `fetched_at`.

## Decision algorithm (D-25, D-40)
- **Candidates:** shelters within 12 km straight-line distance (D-53) that are not incompatible with any person in the group. The group's verdict is the conjunction of the individual verdicts, and unknown is not the same as incompatible.
- **Evidence group:**
  - 0: last night's report showed room for the whole group;
  - 1: room for some of the group;
  - 2: full, or only older reports;
  - 3: silent.
- **Order:** evidence group, then suitability (confirmed by label before unknown), then road time from Amazon Location for a shortlist of 8, or straight-line distance where road time is unavailable.
- **Outcome:**
  - `recommend` when the top option is in group 0 and its label fits;
  - `confirm_first` when it is in group 0 and suitability is unknown;
  - otherwise `abstain`, listing shelters worth a call.
- **Confirmation (D-52):** unknown suitability needs `confirmed_suitability`, and an evidence group other than 0 needs `confirmed_capacity`. Both are bound to `confirm_code` (shelter and attempt) and stored with `simulated: true`.
- **Suitability rules** are in `domain/suitability.py`. The reference evaluator `backend/eval/reference.py` was written independently of the production code.

## Setup, deploy, rollback
See the [README](../README.md#run-it) for prerequisites, local setup and the deploy command.
- A push to `main` deploys the frontend through Vercel.
- Backend changes go through `sam deploy`, which shows each change set for review first (`backend/samconfig.example.toml`).
- Rollback: check out the previous release tag, then run the same `sam build` / `sam deploy` (D-80). The data model only ever adds item types, so older code ignores items it does not know.
- Teardown: [SUBMISSION_CHECKLIST.md](SUBMISSION_CHECKLIST.md).

## Evaluation reproduction
- From `backend/`, `PYTHONPATH="src;eval" uv run python eval/addendum.py` writes `docs/EVALUATION_ADDENDUM_P0.md`. It compares the frozen v1 rules, F4 only, and the current rules on the frozen cases.
- `eval/replay.py run` **overwrites the frozen `RESULTS.md`**. Run it only to create a new, versioned result.
- Reference agreement: `uv run pytest tests/test_reference.py`, documented in [REFERENCE_EVAL.md](REFERENCE_EVAL.md).
