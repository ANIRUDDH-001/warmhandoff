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
- [x] **Public release prepared and published (19 Dec).** Public at https://github.com/ANIRUDDH-001/warmhandoff; checked signed out (repository, README, source, docs, tags).
  - Internal working documents removed from the tree and archived privately (F-20). The engineering handover became `docs/ARCHITECTURE.md`.
  - AWS account ID and support case number redacted from the docs. Earlier commits still contain them; history was not rewritten.
  - Full-history gitleaks scan: no leaks. No credentials, `.env` files, raw HTML or personal data about referred people in any commit.
  - Licence: MIT for code and the team's documentation (`LICENSE`). `DATA_NOTICE.md` excludes and credits the DUSIB data, archived snapshots, stored coordinates and map imagery. The team chose to publish with that notice, because neither DUSIB nor the Amazon Location terms explicitly grant open redistribution.
  - Commit author emails are public with the history. Both teammates accepted this.
  - Writeup corrected: validated Phase 3A statistics, frozen v1 vs corrected suitability evaluation, replay vs admissions, and the tool disclosure (Claude Code and Codex). README gained prerequisites and `backend/samconfig.example.toml`.

## Final closure (19 Dec, checked again by us today)

- [x] **Demo video** uploaded: https://youtu.be/iXyM6gEZPRQ (2:55, unlisted, which the rules allow). Signed-out check: playable, English captions uploaded, the description links to the app and the repository, and every credit link returns 200.
- [x] Video link in the README (thumbnail links to the video) and in `docs/WRITEUP.md`.
- [x] Writeup disclosure: Claude Code and Codex for development; Sarvam AI Bulbul v4 for the video narration only.
- [x] Official rules re-read on 19 Dec (wemakedevs.org/aws/winter and /rules): video up to 3 min on YouTube, public repo with matching history, short writeup with AI coding tools listed, AWS shown in the video, credits and licences for third-party material.
- [x] Third-party material: `DATA_NOTICE.md` keeps DUSIB data and the Amazon Location geocodes outside MIT, with attribution and a removal route. Kept unchanged so the tests and evaluations stay reproducible (see FINAL_VERIFICATION §9).

## For the team (needs your approval or action)

- [ ] **Sarvam credits:** confirm the narration was generated on paid credits, or that the product terms allow this use (Sarvam's terms §10.2: free or trial output may be limited to non-commercial use).

- [ ] **Map check on the desktop where the plain green background was seen.** Scroll the map on https://warmhandoff.vercel.app and confirm the problem is gone (D-79).
- [ ] Submit the form: repository link, video link, writeup. **Only the team submits it.**
- [ ] Optional, costs money, so it needs approval (F-19): DynamoDB point-in-time recovery and API Gateway access logs.

## After judging: teardown

1. Set `DeletionProtectionEnabled: false` on the table (template change, then deploy) before deleting the stack.
2. Empty the snapshot bucket, then run `sam delete --stack-name warmhandoff --region ap-southeast-2`.
3. Delete any leftover one-time schedules in the `warmhandoff-expiry` group, the SSM parameter `/warmhandoff/session-key`, and the Amazon Location API key used for map tiles.
4. Remove the Vercel project or leave it pointing at a stopped API, then check Cost Explorer a day later.
