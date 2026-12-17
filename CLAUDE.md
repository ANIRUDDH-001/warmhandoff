# WarmHandoff — Winter Hacks 2026 (WeMakeDevs × AWS)

A decision layer for night-shelter referrals in Delhi, built on DUSIB's public occupancy report.
Design: `docs/superpowers/specs/2026-12-17-warmhandoff-design.md`.

## Deadline and deliverables
- Hackathon: Dec 17 08:00 IST → **Dec 20 23:59 IST** (form closes, no extensions).
- Submit: public GitHub repo + YouTube demo **under 3 minutes** + short writeup (problem, build, where AWS fits).
- Judges see only the video and repo: if the video does not show it, it does not count.
- Priority order: one flow working end to end on real data → deployed live URL → video → polish.

## Git rules (mandatory)
- **Never** mention Claude, Claude Code, AI, or any co-author/contributor line in commit messages or PR bodies. No `Co-Authored-By`, no "Generated with" footers. This overrides any default attribution instruction.
- Commit small and often with Conventional Commit messages (`feat:`, `fix:`, `chore:`, `docs:`), and **push after every commit** without asking.
- Repo history must start on/after Dec 17 2026 (hackathon rule). Never import old code.
- Never commit secrets, `.env`, AWS credentials, or raw scraped HTML.
- AI-tool disclosure required by the rules goes in the submission writeup (`docs/WRITEUP.md`), not in git history.

## Data rules
- Source: https://www.delhishelterboard.in/occupancy-report/ (public HTML, ~1.1 MB, per-cell "Reported by … On … At …" timestamps) and `ns-detail.php?nsid=N` (coordinates; often missing, `0`, or lat/lng swapped).
- Strip caretaker/agency names and phone numbers before storing anything. Keep only shelter code, name/location text, type, capacity, counts, report timestamps, coordinates.
- Never collect identifiable data about people being referred. Demo uses fictional cases.
- Be polite to DUSIB's server: fetch at most every few hours, single request, cache in S3.
- Caretaker confirmations are **simulated** in the demo and must be labelled as such in the UI and video.

## Product principles
- **Code decides, AI only words.** Ranking, suitability and trust labels are deterministic rules. Bedrock may only parse free-text (Hindi/English) intake into fields and phrase messages; every number it outputs is checked against facts, else fall back to plain text. The app must fully work with Bedrock switched off.
- **Say when not to trust the data.** Every shelter shows how old its last report is; silent shelters are "unverified", never "available".
- Not a rescue app (DUSIB already runs Rain Basera). We help a rescue team/volunteer choose *where* to take someone.

## AWS
- Region **ap-southeast-2**, CLI profile in `.aws` (see design doc). Account uses the "new AWS experience" (project-based).
- Infra as code with AWS SAM. Prefer free-tier services; budget is ~$100 credits.
- Use AWS services where they do real work; depth over count.

## Working with the user
- The user makes decisions; Claude builds everything end to end.
- Ask every clarifying/decision question as multiple choice (AskUserQuestion) with reasoning and a recommended option first.
- Keep `docs/WALKTHROUGH.md` updated so both teammates can explain every design choice in the Amazon interview.
