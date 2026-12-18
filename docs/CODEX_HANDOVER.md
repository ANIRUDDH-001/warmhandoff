# WarmHandoff: engineering handover (P0 baseline, 18 Dec 2026)

Single entry point for the next engineer. Read this, then `docs/DECISIONS.md` (D-44–D-57 are the P0 changes) and `docs/P0_VERIFICATION.md`.

## 1. Baseline
| Item | Value |
|---|---|
| Branch | `main` (only branch) |
| Verified baseline | tag `p0-baseline` (P0 code and docs; CI green) |
| Rollback | tag `pre-p0` (5d54230): code as deployed before P0. Redeploy it with the deploy command in §13 |
| Deployed backend | SAM stack `warmhandoff`, ap-southeast-2, API `https://gykjpr9j12.execute-api.ap-southeast-2.amazonaws.com` (deployed from the P0 head; `POLICY_VERSION = 2026-12-18.p0`) |
| Deployed frontend | `https://warmhandoff.vercel.app` (Vercel Hobby, project root `frontend/`) |
| CI | GitHub Actions `ci`: backend ruff + pytest, frontend typecheck/test/build, gitleaks |
| Tests | 328 backend (pytest + moto), 5 frontend (vitest) |

## 2. Product in one paragraph
Rescue volunteers in Delhi pick a night shelter for someone outside tonight. DUSIB publishes a public occupancy report: per-shelter counts, each with its own "reported … on … at" timestamp. WarmHandoff ingests it every 3 hours, ranks shelters within 12 km by evidence (did last night's report show room for the whole group?) and by distance, and *abstains* when the evidence is too weak. The volunteer then starts a referral, which a shelter caretaker holds, declines or marks as arrived. **Caretakers are simulated in the demo** but run the real backend workflow. Code decides everything; there is no AI in the decision path (Bedrock is off).

## 3. Architecture
```
DUSIB HTML ──(EventBridge Scheduler, 3 h)──► IngestFunction ──► S3 (sanitised snapshot JSON) + DynamoDB CURRENT pointer
Browser (Vercel) ──► API Gateway HTTP API (throttled 20 rps / burst 40) ──► ApiFunction ──► DynamoDB, S3, Amazon Location
                                                                                   └──► Scheduler one-time schedules ──► ExpiryFunction
EventBridge Scheduler (5 min) ──► ExpiryFunction {"reconcile": true}  (DUE-marker backstop)
```
- Code: `backend/src/warmhandoff/`: `api.py` (routes, validation, error mapping); `referrals.py` (Store: state machine, capacity, idempotency, expiry); `domain/` (`suitability.py`, `ranking.py`, `evidence.py`); `ingest/` (fetch, parse, sanitise, `pipeline.py` publication).
- Infra: `backend/template.yaml`. Logs are kept 3 days. There is no reserved concurrency (the account limit is 10).
- Config names only: `TABLE_NAME`, `BUCKET_NAME`, `SCHEDULER_ROLE_ARN`, `SCHEDULE_GROUP`, `REPLY_SECONDS` (180), `HOLD_MINUTES` (30), SSM parameter `/warmhandoff/session-key` (HMAC for session tokens), stack parameter `AllowedOrigins`, Vercel env `VITE_API_URL`, `VITE_MAP_KEY` (a referrer-restricted Location key; D-26).

## 4. API contract
All bodies are JSON. Unknown fields are rejected (`400 unexpected_field`). Errors use the shape `{"error": {"code", "message", "detail"?}}`.

| Route | Role | Notes |
|---|---|---|
| `GET /health`, `GET /city`, `GET /shelters/{code}` | public | snapshot-derived and read-only |
| `POST /sessions` → volunteer token; `POST /sessions/caretaker` (volunteer token) → caretaker token for the same demo workspace | – | demo workspace model, **not production auth** |
| `POST /options` | volunteer | body `{people:[{category, needs:{wheelchair,deaddiction,unwell}}], pickup:{lat,lng}, after_referral?}` → `decision_id`, outcome `recommend`/`confirm_first`/`abstain`, options, `unverified_nearby`, `policy_version`; stores a receipt |
| `POST /referrals` | volunteer | header `Idempotency-Key`; body `{decision_id, choice, confirm_code?, confirmed_suitability?, confirmed_capacity?}` → 201 new / 200 replay |
| `GET /referrals`, `GET /referrals/{rid}` | volunteer | workspace-scoped (another workspace → 404) |
| `POST /referrals/{rid}/cancel` `/fallback` `/extend` | volunteer | fallback needs the same confirmation fields for the next option |
| `GET /caretaker/referrals` | caretaker | open referrals, pools, `decline_reasons` |
| `PUT /caretaker/places/{code}` | caretaker | `{free, version}`; version required (0 for a new pool) |
| `POST /caretaker/referrals/{rid}/confirm` `/decline` `/arrived` `/extend` | caretaker | confirm `{hold_minutes?}`; decline `{reason ∈ full, cannot_take_group, needs_not_met, closed}` |

Error codes:
- **400:** `invalid_json`, `unexpected_field`, `invalid_people`, `invalid_person`, `invalid_need`, `invalid_pickup`, `outside_delhi`, `invalid_decision`, `invalid_choice`, `invalid_confirmation`, `idempotency_key`, `invalid_places`, `invalid_version`, `invalid_reason`, `invalid_minutes`, `invalid_referral`.
- **401:** `unauthorised`.
- **404:** `not_found`.
- **409** (from the Store as `Conflict`):
  - recommendation and idempotency: `decision_expired`, `decision_unknown`, `decision_used`, `idempotency_conflict`;
  - confirmation: `incompatible`, `confirm_suitability`, `confirm_capacity`, `confirmation_mismatch`;
  - pool: `pool_changed` (detail = current pool), `below_held`, `invalid_places`, `no_pool`, `not_enough_places`;
  - state and fallback: `invalid_state`, `extension_used`, `options_exhausted`, `options_stale`, `no_options`.
- **413:** `too_large`.
- **503:** `busy` (DynamoDB conflict or throttle, retry), `no_data`.

## 5. DynamoDB model (single table, `pk`/`sk`, TTL attribute `ttl` for cleanup only)
| pk | sk | Item |
|---|---|---|
| `CURRENT` | `SNAPSHOT` | pointer to the S3 snapshot: version, `last_night`, frontier, cells, semantic hash |
| `INGEST` | `LAST` | last ingest run outcome |
| `WS#{ws}` | `DEC#{id}` | stored recommendation + receipt (15 min) |
| `WS#{ws}` | `DECREF#{decision}` | one referral per recommendation (D-49) |
| `WS#{ws}` | `IDEM#{key}` | `{rid, hash, retain_until}`, ≥ 24 h (D-46) |
| `WS#{ws}` | `REF#{rid}` | referral: state, version, `attempt_seq`, current option, options, tried, confirmation, `expires_at`, receipt |
| `WS#{ws}#REF#{rid}` | `EV#{ms}#…` | append-only audit events (created only with `attribute_not_exists`) |
| `WS#{ws}` | `POOL#{code}` | place pool `{free, held, version}`; `available = free − held` |
| `DUE` | `{at:010d}#{ws}#{rid}#{seq}` | expiry marker for the reconciler (query `sk ≤ now`) |

## 6. Referral state machine (`referrals.TRANSITIONS`)
- REQUESTED → HELD, DECLINED, EXPIRED, CANCELLED.
- HELD → HELD (extension), ARRIVED, EXPIRED, CANCELLED.
- DECLINED, EXPIRED, CANCELLED → REQUESTED (fallback to the next stored option, new `attempt_seq`).
- ARRIVED is terminal.

Every write is conditioned on `version` and the current state. Writes that need an open referral also require `expires_at > now`; expiry requires `expires_at <= now`. The exact deadline therefore belongs to expiry. Events are appended in the same transaction.

## 7. Capacity invariants
- 0 ≤ held ≤ free ≤ bound, where bound = listed capacity, or 500 when capacity is 0 or unknown.
- A save needs the current version and `free ≥ held`.
- A hold needs `available ≥ n`. Release needs `held ≥ n`. Arrival needs `held ≥ n` and `free ≥ n`.
- Overdue holds are swept before saves and holds.
- Each pool change happens in one transaction with the referral change.

## 8. Expiry and schedules
- Each deadline creates one one-time Scheduler schedule named `wh-{rid}-{seq}-{at}`, with 2 retries. The DUE marker is written in the commit transaction.
- If scheduling fails, `schedule_failed` is logged. The reconciler (every 5 min, ≤ 100 markers) and lazy expiry on every read still expire the referral.
- Events for an old attempt or an already-closed referral are no-ops and log `stale_expiry_event`.
- Ingest runs every 3 hours, as a single polite request to DUSIB.

## 9. Ingestion and publication policy (D-51)
- Fetch, parse, sanitise (caretaker names and phone numbers are stripped), validate, write the snapshot to S3, then move CURRENT conditionally.
- Publish only if the snapshot is newer: by observed night, then by newest per-cell report time (`page_generated_at` is not evidence; D-24). Corrections publish.
- Skip unchanged content. Reject partial pages: more than 5% of previously reported cells missing on shared nights.
- CURRENT moves only if it is still the version read at the start of the run.
- The four times stay distinct: `observed_night`, `reported_at`, `page_generated_at`, `fetched_at`.

## 10. Decision algorithm (D-25, D-40 unchanged)
- Candidates: shelters within 12 km straight line (D-53) that are not incompatible with any person (the group verdict is the conjunction; unknown ≠ incompatible).
- Evidence group:
  - 0 = last night's report showed room for the whole group;
  - 1 = room for some;
  - 2 = full or older reports;
  - 3 = silent.
- Order: evidence group, then road time (Amazon Location, shortlist of 8) or straight-line distance.
- Outcome:
  - `recommend` when the top option is group 0 and its suitability is "yes";
  - `confirm_first` when it is group 0 and suitability is unknown;
  - otherwise `abstain`, with shelters worth a call.
- Confirmation (D-52): unknown suitability needs `confirmed_suitability`; evidence group ≠ 0 needs `confirmed_capacity`; both are bound to `confirm_code` (shelter + attempt) and stored with `simulated: true`.
- Suitability rules: `domain/suitability.py`. The reference evaluator `eval/reference.py` is written independently of the production code.

## 11. P0 changes (root cause → fix → location → test)
| Area | Root cause | Fix | Where | Tests |
|---|---|---|---|---|
| F4 de-addiction | A men's label counted as de-addiction support | Support only from a de-addiction label on a single-purpose building (D-44) | `domain/suitability.py` | `test_domain.py`, `test_reference.py`, golden CSV |
| Wheelchair | A "Handicapped" label was read as step-free access | Never inferred; stays unknown (D-45) | same | same |
| Idempotency | Key not bound to the body; looked up after the decision's expiry | Hash-bound, looked up first, kept 24 h; race losers replay (D-46) | `referrals.create`, `api.create_referral` | `test_p0.py` idempotency tests; live 20 → 1 |
| Duplicate referral | A second key could reuse a recommendation | DECREF lock (D-49) | `referrals.create` | `test_second_key_on_same_decision…` |
| Capacity | Version optional; client sent the version at save time; no bound | Version mandatory and captured at edit start; bound; sweep; conditional release (D-47) | `referrals.set_places/confirm/_release`, `Caretaker.tsx` | capacity tests; live pool + hold race |
| State machine | Implicit transitions; fallback kept the old extension and hold time | Explicit table; clean attempt; deadline boundaries (D-48) | `referrals._transition`, `fallback` | transition, boundary and fallback tests |
| Policy | Confirmation trusted from the client in places; capacity never confirmed | Server-enforced, shelter-bound, stored as simulated (D-52) | `referrals.check_confirmation` | parametrised bypass tests |
| Expiry | A failed schedule was silent and left no backstop | DUE markers + reconciler + attempt-aware events (D-50) | `referrals.reconcile/expire_due`, `template.yaml` | scheduler-failure and duplicate-event tests |
| Publication | Could replace newer data with an older or partial page | Monotonic policy (D-51) | `ingest/pipeline.py` | `test_ingest.py` |
| API input | Free-text decline, unknown fields, bool-as-int | Enums, `_only`, `_int` (D-55) | `api.py` | `test_api.py` |
| Receipts | Decision inputs were not recorded | Immutable receipt on decision and referral | `api.options`, `referral_option` | receipt test |

## 12. Design direction (read before any UI work)
- The current interface (navy/amber, government-portal look) and the mockups in `docs/mockups/` are **functional references only**. They show what each screen must contain and every state it must handle: loading, empty, abstain, error, timeout, fallback, conflict and simulated labels. They are **not the final visual design**.
- Target: a premium, modern, independent humanitarian-tech product. It must be mobile-first and work at night outdoors on a phone. Warm and calm, not bureaucratic; WCAG AA; fast on poor networks.
- This is a redesign of hierarchy, typography, spacing, motion and component language, not a colour swap.
- The trust model must stay visible: report age on every shelter, "unverified" never shown as available, simulated actions labelled.
- Any major UI work starts with mockups (desktop + mobile, states) approved by the team (project rule in `CLAUDE.md`).

## 13. Setup, deploy, rollback
```
cd backend; uv sync; uv run pytest -q; uv run ruff check src tests eval
cd frontend; npm ci; npm run check; npm test; npm run build
aws login --profile winterhacks          # browser sign-in only; never handle keys
cd backend; sam build
sam deploy --stack-name warmhandoff --region ap-southeast-2 --profile winterhacks --capabilities CAPABILITY_IAM --resolve-s3 --no-confirm-changeset --no-fail-on-empty-changeset --parameter-overrides "AllowedOrigins=http://localhost:5173,https://warmhandoff.vercel.app"
python scripts/p0_live.py <api-url>      # live P0 checks against a deployed stack
```
- Frontend: a push to `main` deploys via Vercel.
- Rollback: `git checkout pre-p0`, then run the same `sam build` / `sam deploy`. The data model is a superset: the old code ignores DUE, DECREF and receipt items.
- Teardown: `docs/AWS_CHECKLIST.md`.
- Spend: Free plan; budget alerts; nothing paid without explicit approval.

## 14. Evaluation reproduction
- `PYTHONPATH="src;eval" uv run python eval/addendum.py` (from `backend/`) writes `docs/EVALUATION_ADDENDUM_P0.md`. It compares v1, F4 only and current rules on the frozen cases. Result: F4 changes 20 dev / 18 test de-addiction cases (12 / 10 move from recommend to confirm first; the rest change first contact); wheelchair changes no case; other groups are identical.
- `eval/replay.py run` **overwrites the frozen `RESULTS.md`**. Do not run it except to create a new, versioned result.
- Reference agreement: `uv run pytest tests/test_reference.py`, documented in `REFERENCE_EVAL.md`.

## 15. Known limitations
- The demo workspace tokens are not authentication. Caretaker identity and confirmations are simulated.
- Rate limiting is stage-wide only, which is not abuse protection.
- Lists have no cursor yet (E8). Polling has no backoff (E10). Latency is unmeasured (E15).
- Not run live: scheduler-failure injection and the publication policy (local tests only).
- Label-based suitability is not verified by any shelter. Historical estimates never assert current vacancy.
- About 49 shelters have no location and are counted but never ranked by distance (D-23).

## 16. Remaining work and first steps
**First steps:**
1. Clone and check out `p0-baseline`.
2. Run the backend and frontend checks (§13) and confirm 328 + 5 tests pass.
3. Run `scripts/p0_live.py` against the deployed API and compare with `P0_VERIFICATION.md`.
4. Read D-44–D-57.
5. Only then start Phase 1.

**P1:**
- E8 cursor pagination (120 records at page size 50 = 3 pages);
- E10 polling hook with backoff and in-flight guard;
- client-side 429/503 "busy, retrying";
- E11 per-route and per-session limits;
- committed Playwright smoke (desktop + mobile);
- UI redesign through approved mockups (§12), including the `unverified_nearby` box (D-41) and landmark search (D-57).

**P2:**
- E12 public caching;
- E14 correlation ids;
- E15 latency measurement;
- E18 usage table;
- Hindi through one message table.

**Out of scope unless the team decides otherwise:** Bedrock intake, other cities, the Blanket Run merge, hosting changes, paid services.
