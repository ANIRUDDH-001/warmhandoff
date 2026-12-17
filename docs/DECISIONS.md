# Decision log

| ID | Date | Decision | By | Why |
|---|---|---|---|---|
| D-01 | 17 Dec | Build WarmHandoff (evidence-aware shelter referral + handoff) for Winter Hacks | Team | Real public data; DUSIB's own app already covers rescue reporting, so we build the decision layer |
| D-02 | 17 Dec | Rejected voice rescue agent, Pala frost alerts, Andaaz Se, Blanket Run | Team | Duplication / unverified novelty / crowding / no real data |
| D-03 | 17 Dec | Missing reports are unknown, not zero; occupancy reported among reporting shelters with coverage shown separately | Team | Correct denominators (38.0% among reporting, 73.3% capacity coverage on 16 Dec) |
| D-04 | 17 Dec | Suitability = hard constraints with yes/no/unknown evidence; ranking preferences separate; floor ≠ accessibility | Team | Avoid unsafe referrals from heuristics |
| D-05 | 17 Dec | Frontend on Vercel Hobby; backend Lambda + API Gateway + DynamoDB + S3 + EventBridge via SAM | Team | Team requirement |
| D-06 | 17 Dec | Bedrock off behind a flag until AWS lifts the restriction (support case 179749780900570 open, live chat requested); no plan upgrade | Team | Invocation blocked on the Free-plan project |
| D-07 | 17 Dec | Auth: backend-issued short-lived signed demo sessions, one workspace + one role each; signing key in SSM Parameter Store (standard, free) | Team | No sign-up friction for judges; no extra paid service |
| D-08 | 17 Dec | AWS region ap-southeast-2, profile `winterhacks`; no plan upgrade or paid features without approval | Team | Free plan, $100 credits |
| D-09 | 17 Dec | Stored geocodes only for shelters lacking DUSIB coordinates (`IntendedUse="Storage"` in the geo-places SDK), one-off | Builder (needs cost OK) | Location terms forbid storing `SingleUse` results |
| D-10 | 17 Dec | No Claude/AI attribution in commits; AI-tool disclosure in the writeup | Team | Team rule + hackathon rule |
| D-11 | 17 Dec | Every major UI needs an approved mockup first | Team | Permanent rule |
| D-12 | 17 Dec | Design v2 approved in principle; backend proceeds without waiting for Bedrock or UI approval | Team | Keep momentum; UI still needs mockup approval |
| D-13 | 17 Dec | No reserved Lambda concurrency (account total = unreserved = 10) | Team | AWS rejects reservations below the unreserved minimum |
| D-14 | 17 Dec | Lazy, backend-enforced expiry; Scheduler one-time schedules only as backstop, auto-deleted | Team | Scheduler is minute-precise; TTL is not timely |
| D-15 | 17 Dec | Missing restrictive labels mean "unknown", never eligible | Team | Safety |
| D-16 | 17 Dec | All simulated holds/referrals/caretaker actions isolated by workspace | Team | Concurrent demos and judges must not interfere |
| D-17 | 17 Dec | Snapshots published atomically via a conditional `CURRENT` pointer after validation and persistence | Team | Readers never see half-written data |
| D-18 | 17 Dec | AWS Budgets `warmhandoff-monthly`: $50/month, email alerts at $5/$20/$50 actual, credits excluded so real usage shows | Team | Early warning while credits mask spend |
| D-19 | 17 Dec | AWS guidance level: Medium | Team | Execute, ask at most a couple of questions when something looks off |
| D-20 | 17 Dec | UI direction: light-theme hybrid of A (Lantern) and C (Route); revised mockup to be approved before frontend work | Team | Professional, not neon, not generic |
| D-21 | 17 Dec | v2 feedback: navy #142B4A + amber #F0A830 brand, ice-blue #EDF3FA background, white cards; add intake + desktop city view; one final polished mockup (v3) for approval | Team | Stronger identity without copying any retailer's UI |
| D-22 | 17 Dec | **UI v3 approved and frozen** (palette, type, navigation, layout). Minor fixes during build: "Latest DUSIB report" label, amber confirm-required state for unknown suitability, no overlapping travel labels, identical intake fields on desktop/mobile incl. "not disclosed", arrival-later-than-hold handling, every loading/empty/abstain/error/timeout/fallback state | Team | Prioritise implementation and testing |
| D-23 | 17 Dec | Shelter coordinates: DUSIB detail pages first (lat/lng swaps corrected), Amazon Location geocode (`IntendedUse=Storage`, score ≥ 0.6, inside Delhi) for 150 missing; 49 remain unlocated and are counted, never ranked by distance. Geocoded points labelled approximate | Builder | Completes coverage without guessing; stored geocodes need the Storage intent |
| D-24 | 17 Dec | `page_generated_at` is shown but not trusted as freshness evidence: DUSIB builds the page on request, so it equals fetch time. Freshness comes from per-cell report timestamps | Builder | Observed on every fetch |
| D-25 | 17 Dec | Recommend only when the top option reported room for the whole group on the latest night (tier A); confirm-first when its suitability is unknown; otherwise abstain and list shelters worth a call | Builder | "Abstain when evidence is insufficient" |
| D-26 | 17 Dec | Map tiles via an Amazon Location API key restricted to `geo-maps:GetTile/GetStaticMap` and referrers `localhost:5173` + `*.vercel.app`; it is public by design (Vercel config var) | Builder | Browser maps need a client key; restriction limits abuse |
| D-27 | 17 Dec | Frontend uses plain CSS tokens from the frozen v3 mockup instead of Tailwind/shadcn | Builder | Matches the approved design exactly with no extra dependency |
| D-28 | 17 Dec | Vercel project `warmhandoff` (Hobby): root `frontend`, Vite preset, deployed with the CLI; API CORS allows `https://warmhandoff.vercel.app` + localhost only | Builder | Existing git-imported project had a Python/backend preset and failed to build |
| D-29 | 17 Dec | Post-MVP plan approved: Phase 1 correctness (server-side decisions, atomic idempotency, caretaker place pool, group confirmation, no free text, map fallback), Phase 2 replay + measured ranking change, Phase 3 UI via approved mockups, Phase 4 submission. Map troubleshooting limited to fallback + cross-browser check (maps confirmed on Android) | Team | Independent review, verified against code |
| D-30 | 17 Dec | Intake free-text note removed entirely | Team | Scrubber can't catch names/addresses; categories and needs already cover what shelters need |
| D-31 | 17 Dec | Landmark search: Amazon Location autocomplete via our backend (free tier, throttled, not stored or logged) plus a curated offline landmark list as fallback | Team | Practical search without a single point of failure |
| D-32 | 17 Dec | Replay cases labelled by both teammates (each half, 10-case overlap to report agreement) | Team | Independent review of expected outcomes |
| D-33 | 17 Dec | Voice intake not planned; Hindi/English via static UI text only. No external API without explicit approval | Builder (recommended) | Privacy of recordings, scope |
| D-34 | 17 Dec | Map tiles 403 without a Referer header (key is referrer-restricted); keep the restriction and detect tile failure with a list fallback | Builder | Reproduced with curl; explains the independent-browser failure |
| D-35 | 17 Dec | Referrals are created from a server-saved decision (`decision_id`, 15 min, workspace-scoped), never from client-sent options; idempotency key written in the same transaction as the referral | Builder | Review finding: client-trusted options and a check-then-write race |
| D-36 | 17 Dec | One versioned place pool per shelter (`free` includes held beds, `available = free − held`); stale or below-held saves refused; Hold no longer auto-saves the count | Builder | Review finding: a second request card could re-open held beds |
| D-37 | 17 Dec | Unknown suitability requires an explicit "shelter confirmed" tick, enforced by the server on create, fallback and hold | Builder | Safety: unknown never becomes yes silently |
| D-38 | 17 Dec | Map shows a clear "unavailable" notice after 3 tile errors before any tile loads or 15 s with no tile; verified in Chromium and WebKit with the Referer stripped (Firefox could not launch on this machine) | Builder | Silent blank map was the reviewer's failure mode |
