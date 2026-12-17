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
