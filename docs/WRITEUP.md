# WarmHandoff: writeup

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
   - Occupancy among the shelters that reported, with coverage shown separately. Shelters that sent no report are unknown, not empty.
   - Example, from the archived DUSIB snapshot `20261217T1809` for the night of 16 Dec:
     - 245 of 382 shelters reported and 137 did not;
     - comparable historical occupancy was **37.36%** (5,935 people in 15,888 listed places, across the 244 reporting shelters with a positive listed capacity);
     - 19 shelters reported more people than their positive listed capacity;
     - 99 shelters sent no report on any of the seven nights from 10 to 16 Dec.
   - These describe what was reported for past nights. They do not say how many beds are free tonight.
2. **Intake.**
   - Who needs a place, with no names: up to 8 people, plus their needs (yes, no or don't know).
   - A pickup point rounded to about 100 m.
3. **Where to take them.**
   - Deterministic rules check suitability using only each shelter's explicit DUSIB label. Anything the label doesn't say becomes "ask when you call".
   - Shelters within 12 km are ranked by evidence first (last night's report showed room for the whole group), then by documented suitability, then by road travel time from Amazon Location.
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
6. **Shelter intelligence.**
   - Shows which shelters have stopped reporting and where demand has been rising over the past week.
   - Shows where the nearest shelters don't document that they suit a given group.
   - It describes the past and never predicts tonight's vacancies.
7. **Allocation explorer (simulation).**
   - For several groups and a few shelters with simulated places, it compares a greedy plan with the exact best plan (most groups placed, or most people placed).
   - Nothing is written to referrals.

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

The running app uses no generative AI. Ranking, suitability and trust labels are rules you can read and test.

## What we measured

- **Ranking replay** on two archived DUSIB snapshots, with 360 fictional cases per split. These are two separate evaluations:
  - *Frozen v1 evaluation* (`docs/RESULTS.md`, kept unchanged as the pre-registered record):
    - On development nights, the first shelter WarmHandoff suggested had spare beds that night in 91.1% of cases. For "nearest suitable shelter" the figure was 57.5%, and 41.7% of those nearest shelters had no report that night.
    - The cost is distance: a median of 2.6 km further than the nearest suitable shelter.
  - *Corrected suitability rules* (`docs/EVALUATION_ADDENDUM_P0.md`): the same snapshots, cases and ranking, re-run after two suitability fixes (de-addiction and wheelchair labels, D-44/D-45). On held-out test nights the first suggestion had spare beds in 89.2% of cases and was full in 0.3%, against 90.0% and 0.3% under v1.
  - Both are **historical replays** of what DUSIB's report said about a past night. They are not admissions: nobody was taken to a shelter, and no shelter confirmed a bed.
- **Allocation explorer:**
  - The exact solver matched a brute-force oracle in 755/755 frozen scenarios and in 3,600/3,600 generated scenarios per objective.
  - Its answer never changed across 14,400 reorderings of the input.
  - The greedy plan depended on input order in 661 generated scenarios, which is why the explorer shows both plans.
- **Concurrency on real DynamoDB:** 8 parallel holds for 3 places gave exactly 3 holds and 5 refusals (17 Dec). A 5-for-2 race gave exactly 2 holds (18 Dec, repeated at release on 19 Dec). These are records of those runs; they were not repeated for the video.
- **Tests:** 504 backend tests (parser, sanitiser, publication rules, suitability, ranking, allocation, state machine, rate limits, API privacy) and frontend unit tests, run in CI with gitleaks secret scanning.
- **Red-team audit:** an independent audit found 20 issues, each fixed or documented in `docs/FINAL_REMEDIATION_REPORT.md`.

## Limits we're honest about

- **Counts describe last night, not tonight.** The app says so on every screen.
- **Caretaker confirmation is simulated.** A real deployment needs DUSIB to authorise caretakers.
- **Some locations are approximate.** 150 shelter locations are geocoded from addresses and labelled "approximate"; 49 shelters have no usable location, and the app lists them without a distance.
- **Suitability comes from labels.** A shelter "suits" a group only when DUSIB's own label says so; no shelter has verified these labels.
- **No case data.** Demo cases are fictional, and no names or phone numbers are stored.

## Use of AI tools

We used AI coding tools, **Claude Code and Codex**, to help write code, tests and documentation. The team made the product, design and data decisions recorded in `docs/DECISIONS.md`, and reviewed the result. The running application uses no generative AI. For the demo video only, the narration is an AI-generated voice (**Sarvam AI** Bulbul v4) reading the team's own script, and the video was edited with Claude Code's help.

## Links

- App: https://warmhandoff.vercel.app
- Repo: https://github.com/ANIRUDDH-001/warmhandoff
- Demo video: https://youtu.be/iXyM6gEZPRQ
