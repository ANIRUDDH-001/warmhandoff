# AWS / free-tier verification checklist

Checked 17 Dec 2026 (rows updated for the 19 Dec release) with profile `winterhacks`, region ap-southeast-2. ✅ verified · ⚠️ verified with caveat · ⏳ to do · ❓ needs team decision

| Item | Status | Evidence / note |
|---|---|---|
| Sign-in and identity | ✅ | `sts get-caller-identity` → the team project account (ID redacted), AccountFullAccessRole |
| Plan and credits | ✅ | FREE plan; **$140** available credits (team-reported 17 Dec, was $100); no upgrade |
| Region restriction | ✅ | New AWS experience: all regional resources in ap-southeast-2 only |
| Lambda | ⚠️ | Account concurrency 10, unreserved 10: **reserved concurrency cannot be set**; rely on API throttling |
| API Gateway, DynamoDB, S3, EventBridge, CloudFormation | ✅ | Listed for Free plan; list calls succeed |
| EventBridge Scheduler | ✅ | Works; minute precision; one-time schedules use `ActionAfterCompletion=DELETE` |
| AWS SAM CLI | ✅ | v1.175 installed |
| Amazon Location geocode | ✅ | Works; quality varies (Kashmere Gate result ~4 km off) |
| Amazon Location route matrix | ✅ | Works (3.4 km / 427 s test). Quota 100 req/s. Billed per origin×destination |
| Amazon Location storage terms | ⚠️ | Long-term storage requires `IntendedUse="Storage"` (geo-places SDK; higher price tier) |
| Amazon Location free allowance | ⚠️ | 3 months: 20k geocodes, 10k routes, 500k tiles per month (pricing page) |
| Amazon Location map tiles + attribution on Vercel | ✅ | Key restricted to GetTile/GetStaticMap + localhost/`*.vercel.app` referrers; "© AWS, HERE" shown uncollapsed. Tiles 403 without a Referer (D-34); app now shows a notice instead of a blank map (D-38) |
| Bedrock | — | Not used. Invocation was blocked on the Free-plan project on 17 Dec and a support request was opened; the released app uses no generative AI (D-06) |
| AWS Budgets | ✅ | `warmhandoff-monthly` created: $50 limit, alerts at 10/40/100% actual, credits excluded, to team leader's email |
| Log retention | ✅ | 3 days on every log group in the SAM template |
| API throttling / CORS | ✅ | 20 rps, burst 40; CORS = `https://warmhandoff.vercel.app` only; local development goes through the Vite proxy (red-team F-07); preflight answered with 204 |
| Teardown | ⏳ | Steps in `docs/SUBMISSION_CHECKLIST.md` (deletion protection off first, empty bucket, `sam delete`, schedules, SSM key, map key) |
| Vercel Hobby | ✅ | Project `warmhandoff` live at https://warmhandoff.vercel.app (root `frontend`, Vite) |
| GitHub | ✅ | Public repository ANIRUDDH-001/warmhandoff (made public 19 Dec after the release privacy, secret and redistribution checks) |
| Live race test | ✅ | `scripts/p0_live.py` (17 Dec, after D-35/D-36): 20 same-key creates → 1 referral (first run: 7 of the 20 got 503 from Lambda throttling at the account's concurrency of 10, confirmed by 7 throttles in CloudWatch; the script now retries 5xx with the same key, as a volunteer would, and still gets exactly 1); 8 parallel holds for 3 places → 3 held, 5 refused; stale place count → 409 `pool_changed`; pool back to 3/0 after cancel |
| Deployed end-to-end flow | ✅ | Playwright on warmhandoff.vercel.app: desktop Chromium (man → request → caretaker saves 4 beds → hold → HELD) and mobile WebKit (transgender person → confirm box required → tick → request → hold) |
| Error and recovery states | ✅ | `scripts/e2e/states.mjs` on production: `/city` down → error + Retry recovers; "location approximate" shown (AIIMS pickup, 2 options); 5 declines → "No more options" + Search again → /new; API unreachable on an open referral → offline banner, clears when back |
| Group confirmation + decision expiry | ✅ | `scripts/e2e/confirm-and-expiry.mjs`: mobile WebKit tap without the tick → no request sent, box scrolled into view and focused, reason shown; bogus `decision_id` → "Search again" → fresh search → referral created; search received 16 min ago → "Search again"; phone clock 2 h fast → fresh search still usable |
| Map failure fallback | ✅ | Referer stripped: Chromium and WebKit show the "Map unavailable" notice, list still works; with Referer: tiles 200. Firefox not verified: Playwright's Firefox fails to launch on this machine |
