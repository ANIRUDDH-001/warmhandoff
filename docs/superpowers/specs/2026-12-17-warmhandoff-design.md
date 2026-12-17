# WarmHandoff — design

Status: draft for approval · 2026-12-17 · Winter Hacks (WeMakeDevs × AWS)

## 1. Intent

It is 1 AM in a Delhi cold wave. A rescue-team attendant or NGO outreach volunteer is standing next to someone who has agreed to go to a night shelter (*rain basera*). They must decide **where to take this person**. DUSIB publishes occupancy for all 382 shelters, but:

- Last night the city used **5,831 of 20,940 beds (28%)**, yet **34 shelters were over capacity** at least once this week. People pile into a few well-known central shelters while others nearby sit nearly empty.
- **142 shelters filed no report last night; 99 filed none all week.** A shelter that looks "empty" may simply be silent.
- Counts are filed around **midday the next day**, so nothing is live at 1 AM.
- Only **6 women's, 6 family and 5 de-addiction shelters** exist, so suitability matters more than raw distance.
- Coordinates on DUSIB's detail pages are often missing, `0`, or have latitude and longitude swapped.

WarmHandoff turns that public data into one honest answer: *the nearest suitable shelter that is likely to take this person tonight, and how much to trust that*, then gets the handoff confirmed and recovers if it falls through.

**Positioning:** DUSIB already runs the Rain Basera app (citizen photo reports → control room → rescue van). WarmHandoff is not a rescue app; it is the decision layer that a control room, rescue team or NGO could use to pick a destination. Caretaker confirmation is simulated in the demo.

## 2. Goals, non-goals, anti-goals

**Goals**
- Ingest the real DUSIB report on a schedule, clean it, and keep nightly history.
- Given a location and needs, return ranked suitable shelters with a visible trust label and a plain reason.
- Referral flow: request → (simulated) caretaker confirm/decline → handoff logged → automatic fallback on decline or timeout.
- A "city tonight" view that makes the imbalance visible (underused vs overcrowded vs silent) on a map.
- Deployed live on AWS with a shareable URL; works on a phone.

**Non-goals**
- Real dispatch, real calls/SMS to caretakers, integration with DUSIB systems.
- Other cities, native mobile apps, user accounts beyond what the demo needs.

**Anti-goals (failure even if it "works")**
- Showing a shelter as "available" when its data is stale or missing.
- Storing or displaying anything identifying about the person being referred, or the caretaker contact details DUSIB lists.
- An LLM deciding which shelter someone goes to.
- Presenting simulated parts as real in the UI or video.

## 3. Constraints

- 3.5 days, effectively one builder (Claude), deadline Dec 20 23:59 IST. Repo history must start Dec 17.
- AWS region ap-southeast-2, ~$100 credits; stay within free tier where possible.
- Must use AWS meaningfully and show it in the < 3 min video.
- DUSIB server: be polite (one fetch every few hours), tolerate it being down (fall back to last S3 snapshot).

## 4. Approaches considered

| Approach | Trade-off | Decision |
|---|---|---|
| **A. Rain Basera Rescue (voice rescue agent)** | Strong story, but duplicates DUSIB's existing app and needs live dispatch we cannot have. | Rejected |
| **B. ChatGPT's "WarmHandoff" with atomic bed reservations as the core** | Real data, but data shows beds are not scarce (28% use), so reservations solve a rare problem. | Folded in as a secondary safeguard |
| **C. WarmHandoff, suitability + stale-data routing as the core** | Matches what the data shows; honest about uncertainty; one strong flow. | **Chosen by the user** |
| D. Improved Blanket Run | Lowest risk, no data dependency, but on the event's own idea list and no real data. | Fallback only |

## 5. How it works

### 5.1 Data pipeline (real data)
1. **EventBridge Scheduler** triggers an **ingest Lambda** (Python) every 3 hours.
2. It fetches the occupancy page, stores the raw HTML in a **private S3** bucket, and parses 382 rows: shelter code, location text, type (RCC/porta cabin/tent/…), capacity, 7 days of day/night counts with per-cell report timestamps.
3. Contact names and phone numbers are dropped at parse time.
4. Suitability tags are derived from names and notes: women/ladies, family, de-addiction, handicapped, children, floor hints (GF/FF/SF).
5. Coordinates: from `ns-detail.php` when valid (fix swapped lat/lng by Delhi bounds); otherwise **Amazon Location Service** geocoding of the location text, flagged "approximate".
6. Writes shelters + nightly observations to **DynamoDB**.

### 5.2 Trust model (deterministic)
For each shelter, tonight's expected free beds and a trust label:
- **Reported** — last night's count exists; label shows age ("reported 13 h ago").
- **Estimated** — no report last night but reports in the past 7 nights; estimate from recent nights; label "estimated from last 5 reports".
- **Unverified** — no report in 7 nights; never recommended as available, shown only as "call first".
- **Overcrowded** — recent nights at or over capacity; ranked down with reason "avoid, over capacity".

### 5.3 Ranking (deterministic)
1. Hard filters: suitability for the person's needs (e.g. woman with child → women/family shelters; wheelchair → handicapped/ground floor), excluding Unverified.
2. Travel time from the pickup point via **Amazon Location route matrix** (fallback: straight-line distance).
3. Score = travel time + penalty for low expected free beds + penalty for low trust. Top 3 returned, each with a one-line reason.

### 5.4 Referral flow
1. Volunteer enters location (map pin / "use my location") and needs (chips; optional free text in Hindi or English).
2. Optional: **Amazon Bedrock** (a small model) turns free text into needs chips. Output is validated against the allowed chip list; if Bedrock is off or wrong, the chips are filled in by hand.
3. Volunteer picks a shelter → a referral is created in DynamoDB with a short **hold** (conditional write so two volunteers cannot both claim the last beds at a near-full shelter).
4. A **caretaker view** (separate URL, clearly marked "simulated caretaker") shows the incoming referral with Confirm / Full / No answer.
5. Decline or no answer within N minutes → **automatic fallback** to the next ranked shelter; every step is written to a referral timeline (audit trail).
6. Arrival marked → handoff complete.

### 5.5 City-tonight view
Map of all shelters coloured by state (underused / near full / overcrowded / unverified), with headline numbers from the real report. This is the opening shot of the video.

### 5.6 Architecture

```
EventBridge Scheduler ─► Lambda: ingest ─► S3 (raw HTML, private)
                                   │      └► Amazon Location (geocode)
                                   ▼
                              DynamoDB (shelters, nightly counts, referrals)
                                   ▲
Web app (React + Vite, MapLibre + Amazon Location maps) on AWS Amplify Hosting
        │
API Gateway (HTTP API) ─► Lambda: api  (rank, referrals, caretaker actions)
                              ├► Amazon Location (route matrix)
                              └► Amazon Bedrock (optional intake parsing)
```

Infra as code with **AWS SAM** (open-source AWS tool). Backend in Python 3.12; frontend in TypeScript.

## 6. Decided by the user
- Idea: WarmHandoff with suitability + stale-data routing (approach C).
- AWS region ap-southeast-2; sign-in via `aws login` browser flow.
- Commits: no Claude/AI attribution; commit and push automatically.
- Both teammates are 2027/2028 graduates and student-verified.

## 7. Builder's calls (stated, correctable)
- React + Vite SPA rather than Next.js: no server rendering needed, simpler Amplify static hosting.
- Python for Lambdas: best HTML parsing and quickest to write.
- No login for the demo; write endpoints rate-limited and demo data resettable.
- Ingest every 3 hours; history starts accumulating today (the page itself carries 7 days).
- Fallback timeout: 5 minutes in real mode, 20 seconds in demo mode.
- Name stays "WarmHandoff" unless the user picks another.

## 8. Plan by day
- **Thu 17:** repo, AWS access, ingest Lambda + parser + DynamoDB, trust model, ranking API with tests.
- **Fri 18:** frontend (intake → results → referral → caretaker view), map, deploy live on Amplify.
- **Sat 19:** fallback + timeline, city-tonight view, Bedrock intake, polish, record first video cut.
- **Sun 20:** final video, writeup (incl. AI-tool disclosure), Builder Center blog post, buffer. Submit by evening, not at midnight.

## 9. Risks
- DUSIB site changes or goes down → last S3 snapshot + committed sanitised sample keep the app working.
- Geocoding misses → hand-check the shelters near the demo locations; label approximate ones.
- Bedrock model access in ap-southeast-2 → feature is optional by design.
- Time → the referral flow on real data ships first; everything else is cut before it is.
