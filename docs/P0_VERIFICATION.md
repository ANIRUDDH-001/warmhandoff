# P0 verification record (18 Dec 2026)

## Environment
- AWS project, Region ap-southeast-2, SAM stack `warmhandoff` (Free plan). API `https://gykjpr9j12.execute-api.ap-southeast-2.amazonaws.com`.
- Frontend `https://warmhandoff.vercel.app` (Vercel, git-push deploy of `frontend/`).
- Backend: Python 3.12, uv-locked; tests use moto (DynamoDB, S3) with calls serialised per call (moto is not thread-safe; DynamoDB calls are atomic).
- Rollback: tag `pre-p0` (5d54230, the stack as deployed before P0). Verified baseline: tag `p0-baseline`.

## Local (commands run from `backend/` unless noted)
| Check | Command | Result |
|---|---|---|
| Lint | `uv run ruff check src tests eval` | clean |
| Unit / integration / concurrency / fault tests | `uv run pytest -q` | **328 passed, 0 failed, 0 skipped** |
| P0 regressions only | `uv run pytest -q tests/test_p0.py` | 31 passed |
| Frontend typecheck, tests, build (`frontend/`) | `npm run check; npm test; npm run build` | clean; 5 passed; built |
| Secrets | gitleaks (pre-commit and CI) | no leaks |
| Evaluation addendum | `PYTHONPATH="src;eval" uv run python eval/addendum.py` | `docs/EVALUATION_ADDENDUM_P0.md`; `RESULTS.md` unchanged |

Fault injection, local only: scheduler raising on every call (`test_reconciler_expires_holds_when_the_schedule_was_never_created`, `test_schedule_failure_does_not_break_requests`); duplicate, delayed and previous-attempt expiry events; hold racing expiry at the exact deadline; lost publish race. Scheduler failure was **not** injected against AWS.

## Live, against the deployed stack (`python scripts/p0_live.py <api>`)
Fresh demo workspaces (TTL 3 days), 6 `/options` calls in total, no forced ingestion. Two full runs plus one run after the race fix; numbers below are the final run (commit bfd6632).

| Check | Expected | Observed |
|---|---|---|
| 20 concurrent creates, one key | 1 referral, 1 `requested` event | 1 × 201 + 19 × 200 (replays), 1 referral, 1 event |
| Same key, changed body | 409 `idempotency_conflict` | 409 `idempotency_conflict` |
| Same key, same body again | 200, original id | 200, same id |
| New key, same recommendation | 409 `decision_used` | 409 `decision_used` |
| Hold race: 5 referrals, 2 places | 2 held, 3 refused, pool 2/2/0 | 2 held, 3 `not_enough_places`, free 2 held 2 available 0 |
| Stale pool edit (version 0 after save) | 409 `pool_changed` | 409 `pool_changed` |
| Second hold on the same referral | 409 | 409 `invalid_state` |
| Bool as `choice`; forged `options` field | 400 | 400 `invalid_choice`; 400 `unexpected_field` |
| Places without version; unknown shelter; over capacity | 400; 404; 409 | 400 `invalid_version`; 404; 409 `invalid_places` |
| Free-text decline reason | 400 | 400 `invalid_reason` |
| Another workspace reads the referral | 404 | 404 |
| Reconciler on schedule | runs every 5 min | log lines `{"event": "reconcile", "markers": 2, "expired": 0, ...}` |

Throttling, failures and latency are counted apart. HTTP attempts in the final run were: 201 × 11, 200 × 35, 409 × 8, 400 × 4, 404 × 2, with no 429, 503 or 5xx. The first run had 6 × 503 `busy` on the 20-way race, and every one succeeded after a client retry. Those were back-pressure, not failures. Latency was not measured (PLAN E15).

## Limitations
- The demo workspace token model is not production authentication. Caretaker actions and confirmations are simulated and are labelled as simulated.
- Not run live: the publication policy (it would need a forced ingest), scheduler-failure injection, and expiry events delivered after a fallback. Those are covered by local tests only.
- Reference agreement is not real-world admission suitability. No shelter has verified the labels.
