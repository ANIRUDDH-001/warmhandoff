# WarmHandoff: writeup (draft)

## The problem

On a cold Delhi night, a rescue team or volunteer finds someone on the street and has to decide where to take them. Delhi runs about 380 night shelters. DUSIB publishes how full each one was, but that page:

- lists shelters, not answers;
- mixes nights;
- leaves many shelters blank;
- does not say which shelters suit a woman with a child, a transgender person, or someone in a wheelchair.

A volunteer ends up calling shelters one by one. Often they drive to a shelter that is full or doesn't take this group.

DUSIB already runs the rescue side (the Rain Basera app and helpline). What's missing is the step between "we found someone" and "they're inside": **choosing where to go, and knowing how far to trust that choice.**

## What we built

WarmHandoff is a decision layer on top of DUSIB's public occupancy report.

1. **Tonight in Delhi.**
   - Occupancy among shelters that reported (38% on the night of 16 Dec, across 240 of 382 shelters).
   - Coverage shown separately: the 142 shelters that didn't report are unknown, not empty.
   - 20 shelters reported more people than places; 99 sent no report all week.
2. **Intake.**
   - Who needs a place, with no names: up to 8 people, plus their needs (yes, no or don't know).
   - A pickup point rounded to about 100 m.
3. **Where to take them.**
   - Deterministic rules check suitability using only each shelter's explicit DUSIB label. Anything the label doesn't say becomes "ask when you call".
   - Shelters are ranked by evidence (reported last night with room first), then by road travel time from Amazon Location.
   - The app recommends, asks you to confirm first, or **abstains** when no suitable shelter reported room.
4. **The handoff.**
   - Request a place and get a reply deadline.
   - The shelter holds places for a set time, or declines.
   - On a decline or timeout, move to the next option.
   - If the trip takes longer than the hold, the app warns and lets you ask for more time.
   - Every step is audited.
5. **Shelter view (simulated, and labelled).**
   - Caretakers have no API, so in the demo you play the caretaker.
   - Your replies run the real backend: transactional holds, timeouts and audit events.
   - Each one is marked as simulated.

## Where AWS fits

| Service | What it does here |
|---|---|
| EventBridge Scheduler | Fetches DUSIB every 3 hours; one-time schedules end holds that run out |
| Lambda (Python 3.12) | Ingest (sanitise, parse, validate, publish), API, expiry |
| S3 | Sanitised snapshots, kept as last-known-good |
| DynamoDB | Atomic `CURRENT` snapshot pointer, referrals, audit events; transactions stop two teams holding the same last place |
| API Gateway HTTP API | Public API, throttled, CORS limited to our domain |
| Amazon Location Service | Road travel times for the shortlist (route matrix), map tiles, one-off stored geocodes for shelters DUSIB doesn't locate |
| SSM Parameter Store | Signing key for workspace-isolated demo sessions |
| CloudWatch, AWS Budgets | 3-day logs, spend alerts |

The frontend is React + Vite on Vercel.

We kept Bedrock out of every decision. Ranking, suitability and trust labels are rules you can read and test. The app works fully without any AI.

## What we measured

- **Race test against the live stack:** 8 parallel holds for 3 places gave exactly 3 holds and 5 refusals.
- **Tests:** 87 backend tests (parser, sanitiser, suitability, ranking, state machine, API privacy) and frontend unit tests, all run in CI with gitleaks secret scanning.
- *(Historical replay results go here once `docs/EVALUATION.md` is run.)*

## Limits we're honest about

- **Counts describe last night, not tonight.** The app says so on every screen.
- **Caretaker confirmation is simulated.** A real deployment needs DUSIB to authorise caretakers.
- **Some locations are approximate.** 150 shelter locations are geocoded from addresses and labelled "approximate"; 49 shelters have no location at all.
- **No case data.** Demo cases are fictional, and no names or phone numbers are stored.

## Use of AI tools

We used an AI coding assistant (Claude Code) to help write code, tests and documentation. The team made the product, design and data decisions recorded in `docs/DECISIONS.md`, and reviewed the result. The running application uses no generative AI.

## Links

- App: https://warmhandoff.vercel.app
- Repo: https://github.com/ANIRUDDH-001/warmhandoff
- Demo video: *(to add)*
