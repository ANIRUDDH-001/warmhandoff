# Submission checklist

Deadline: **Sun 20 Dec 2026, 23:59 IST** (the form closes and there are no extensions). Judges see only the video and the repository.

## Done and verified (19 Dec)

- [x] Complete, deployed app: live ingestion, persistent storage, real ranking, referral states, timeouts, fallback and audit. See `docs/FINAL_VERIFICATION.md`.
- [x] Backend deployed and checked live: race, idempotency, validation and CORS.
- [x] Frontend promoted on Vercel from the release merge `580f85f`.
- [x] Live end-to-end runs on desktop (1280) and mobile (390).
- [x] Responsive and accessibility checks at 320–1440 px; screenshots in `docs/release-screenshots/`.
- [x] Red-team findings F-01 to F-20 fixed or documented (`docs/FINAL_REMEDIATION_REPORT.md`).
- [x] Secrets: gitleaks finds nothing in the full history. No `.env` file, AWS credential or raw scraped HTML is tracked.
- [x] Simulations are labelled in the app: caretaker replies, the shelter demo and the allocation explorer.
- [x] Writeup drafted: problem, what we built, where AWS fits, measured results, limits and AI-tool disclosure (`docs/WRITEUP.md`).
- [x] Cost: $0 net so far, with a $50 budget alert. No paid feature has been enabled.

## For the team (needs your approval or action)

- [ ] **Map check on the desktop where the plain green background was seen.** Scroll the map on https://warmhandoff.vercel.app and confirm the problem is gone (D-79).
- [ ] **Demo video under 3 minutes**, uploaded to YouTube. It must show:
  - the live data, with report age and coverage
  - a referral with recommend, confirm first or abstain
  - the simulated caretaker hold, labelled as simulated
  - the timeout and fallback
  - the audit trail
  - Shelter intelligence and the allocation explorer
  - where AWS is used.
- [ ] Add the video link to `docs/WRITEUP.md` and the README.
- [ ] **Decide which internal documents stay before the repository is made public (F-20):** `CLAUDE.md`, `.claude/launch.json`, `docs/CODEX_HANDOVER.md` and `docs/superpowers/`. They contain no secrets, but judges will read them.
- [ ] Make the repository public, only when the team decides to.
- [ ] Submit the form: repository link, video link, writeup.
- [ ] Optional, costs money, so it needs approval (F-19): DynamoDB point-in-time recovery and API Gateway access logs.

## After judging: teardown

1. Set `DeletionProtectionEnabled: false` on the table (template change, then deploy) before deleting the stack.
2. Empty the snapshot bucket, then run `sam delete --stack-name warmhandoff --region ap-southeast-2`.
3. Delete any leftover one-time schedules in the `warmhandoff-expiry` group, the SSM parameter `/warmhandoff/session-key`, and the Amazon Location API key used for map tiles.
4. Remove the Vercel project or leave it pointing at a stopped API, then check Cost Explorer a day later.
