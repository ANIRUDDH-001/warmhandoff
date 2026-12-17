# WarmHandoff — Winter Hacks 2026 (WeMakeDevs × AWS)

A decision layer for night-shelter referrals in Delhi, built on DUSIB's public occupancy report.
Design: `docs/superpowers/specs/2026-12-17-warmhandoff-design.md`.

## Deadline and deliverables
- Hackathon: Dec 17 08:00 IST → **Dec 20 23:59 IST** (form closes, no extensions).
- Submit: public GitHub repo + YouTube demo **under 3 minutes** + short writeup (problem, build, where AWS fits).
- Judges see only the video and repo: if the video does not show it, it does not count.
- Build a **complete, functional, deployed** application: live ingestion, persistent storage, real ranking, referral state, timeouts, fallback, audit. No scripted demos or mock screens.
- Simulate only what we genuinely lack (authorised caretaker confirmation, physical dispatch). Label simulations clearly; simulated actions must run the real backend workflow.
- No scope creep: do not merge Blanket Run or add features outside the design.
- Plan: `docs/PLAN.md` · Decisions: `docs/DECISIONS.md` (keep current) · Evaluation: `docs/EVALUATION.md` · AWS checks: `docs/AWS_CHECKLIST.md`.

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
- **Missing reports are unknown, never zero.** Report occupancy among reporting shelters and data coverage separately; validate denominators, capacity definitions and timestamps.
- Keep four times distinct: `observed_night`, `reported_at`, `page_generated_at`, `fetched_at`.
- Historical estimates only prioritise confirmation calls; they never assert current vacancy.
- Sanitise contact details before storing snapshots, writing logs or committing fixtures.

## Product principles
- **Code decides, AI only words.** Ranking, suitability and trust labels are deterministic rules. Bedrock may only parse free-text (Hindi/English) intake into fields and phrase messages; every number it outputs is checked against facts, else fall back to plain text. The app must fully work with Bedrock switched off.
- **Say when not to trust the data.** Every shelter shows how old its last report is; silent shelters are "unverified", never "available".
- Not a rescue app (DUSIB already runs Rain Basera). We help a rescue team/volunteer choose *where* to take someone.
- **Suitability constraints are separate from ranking preferences.** Unknown suitability stays "unknown"; ground floor never implies wheelchair access. Bedrock may help with Hindi/English intake only and never decides suitability or rank.
- **Abstain** when evidence is insufficient rather than giving a confident recommendation.

## Stack and AWS
- Frontend: React + Vite + TypeScript (Tailwind, shadcn/ui), hosted on **Vercel Hobby**.
- Backend: AWS Lambda (Python 3.12), API Gateway HTTP API, DynamoDB, S3, EventBridge (+ Scheduler), infra via **AWS SAM**.
- Region **ap-southeast-2**, CLI profile `winterhacks` (`aws login` browser flow; never handle keys). Free plan, $100 credits, Lambda account concurrency 10.
- **No spend beyond existing credits/free tier without explicit approval.** No plan upgrades, paid features or purchases.
- Amazon Location only where it adds value: shortlist before any route-matrix call; storing geocodes requires `IntendedUse="Storage"`; show required map attribution.
- Spending controls: API throttling (no reserved concurrency: account limit is 10), 3-day log retention, S3 lifecycle, budgets alerts, documented teardown.

## Security and reliability
- Public read-only browsing; volunteer and caretaker actions need isolated, role-scoped sessions.
- Never expose API keys, AWS credentials or case details. No PII of referred people; pickup location rounded.
- Idempotency keys, DynamoDB transactions/conditional writes, explicit `expires_at` checks (TTL is cleanup only).
- Schema validation, graceful degradation, last-known-good snapshots, structured errors, bounded external calls.
- Tests + gitleaks + CI must pass before every automatic commit/push.

## UI rule (permanent)
- Before implementing any major UI, show a visual mockup (desktop + mobile, hierarchy, navigation, palette, interaction states) and get approval. Offer direction options as MCQ. Never make major UI decisions unilaterally; backend work may continue while waiting.
- Target: professional, intuitive, accessible (WCAG AA), responsive, polished — not a generic hackathon dashboard.

## Working with the user
- Work autonomously on routine engineering; ask (MCQ, with reasoning and a recommended option first) for consequential decisions: UI, external services, security, infrastructure cost, product scope, irreversible repo changes.
- Optional resources (ElevenLabs, another language API): ask for details only if they add meaningful value within existing allowances.
- Keep `docs/WALKTHROUGH.md` updated so both teammates understand and review every part; they must be able to explain it in the Amazon interview.
- Verify deployed frontend + backend together in a real browser (desktop and mobile) and report actual results and limitations.

<!-- BEGIN AWS Agent Toolkit rules -->
# AWS Guidance for the new AWS experience

This user has signed up for the new AWS experience. This experience lets you sign into AWS using a social provider and requires the following additional context.

Where this guidance conflicts with the project's own instructions, the project's instructions take precedence.

## Context

### Terminology:

- Say "project" instead of "account" — a project contains an AWS account and settings for sharing with other collaborators
- Say "team member" instead of "IAM user" — users are invited by email, not created or federated in IAM
- Say "AWS Settings" when referring to management tasks at [settings.aws.com](https://settings.aws.com/) (project management, billing, team members, spend limits). Users view their actual AWS resources in the AWS Management Console.
- Say "selected Region" when referring to the user's Region — not "home Region"
- The user has a managed IAM experience. This includes a managed service control policies (SCP) and resource control policies (RCP) that govern the use of AWS. They will still need to use IAM to create policies to let services work with each other. If there are questions about the SCPs or RCPs, go to the documentation at https://docs.aws.amazon.com/accounts/latest/reference/scps-and-rcps-for-projects.html

### Constraints:

- All projects share a single AWS Region determined by the user's contact address. Resources cannot be created in other Regions
- When developing:
  - MUST create all Regional resources in the project's assigned Region
  - You CAN create AWS WAF and Cloudwatch Logs resources in us-east-1 when there are global resources (like a global WAF instance) that require a connection to dependencies in us-east-1. You should not use these for any other reason, because resources in the selected Region will provide lower cost (due to no cross-Region traffic), increased availability (due to no cross-Region traffic), and easier manageability (due to not needing to look in another Region). When you need to do an inventory of resources, you need to look in both the selected Region and us-east-1 for Cloudwatch Logs or WAF resources.
  - MUST NOT attempt to create Lambda, API Gateway, or other Regional resources in any other Region
  - MUST direct users to confirm their Region in AWS Settings > View all projects > Overview > Additional Info > Region. If the user cannot confirm their Region, check in ~/.aws/config
  - MUST NOT use Lambda@Edge — excluded from both Lambda and CloudFront
  - MUST NOT use CloudFormation StackSets — no multi-account or multi-Region deployments
  - MUST NOT attempt cross-Region actions — no cross-Region replication for DynamoDB/S3/RDS, no multi-Region KMS keys
  - MUST NOT use Route 53 cross-Region routing — geolocation, latency-based, and failover routing policies are not available
  - CloudFront is a global service and its actions ARE allowed in `us-east-1`. A user can create a CloudFront distribution pointing to their project-region Lambda function URL or API Gateway. However, Lambda and API Gateway themselves MUST NOT be created in `us-east-1` — they must be in the project Region.
  - Reduced availability in `eu-north-1` specifically: Amazon Rekognition, Amazon Textract, Amazon Personalize, AWS App Runner are not available in that Region.
- IAM permissions for human access are managed by AWS. Don't assign roles to team members unless absolutely necessary
- The user may have a spend limit if they are on the paid plan. The limit that pauses their project if it's exceeded. If resources suddenly become inaccessible, ask if they have a spend limit configured. Only project owners can modify a spend limit.
- When developing:
  - MUST ask about spend limit status if the user reports sudden "Access Denied" errors on operations that previously worked
  - MUST direct users to check spend status in AWS Settings > Billing
  - MUST check if a user has upgraded their account to the paid plan
  - MUST ask the user if they want to clean up the successfully created resources or keep them to reduce cost
- The user sets up billing, creates spend limits, and retrieves and pays invoices in AWS Settings. The user creates budgets and optimizes their costs in the AWS Billing and Cost Management console
- Not all AWS services are available. If a service isn't working, do the following:
  1. Run the command `aws freetier get-account-plan-state`
  2. If accountPlanType": "FREE", check the [Free Tier supported services list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#supported-services-free-tier) next,
  3. If accountPlanType": "PAID", check the [Paid Tier supported services list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#supported-services-paid-plan).
  4. If neither list shows the service, check the [Not supported for this experience list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html#unsupported-services). The user will need to activate advanced features to access this service.
- Users can activate advanced AWS services and capabilities for their account.
- For any AWS task or question — building, configuring, migrating, debugging, or operating a service, writing SDK code, authoring CDK/CloudFormation, or answering how a service works — first call `aws___search_documentation` with topic `agent_skills` and load the matching skill with `aws___retrieve_skill`. Do this even when you believe you know the answer: skills carry current service behavior that your training may not. Prefer the skill's guidance over general knowledge. Skip it only for work that does not involve AWS.

### Help level

- help_level (required): LOW, MEDIUM, or HIGH. **This project: MEDIUM (chosen 17 Dec).** While a user is building, you MUST ask the user: "How much guidance would you like from me? Low (I only flag security risks), medium (I ask a couple of clarifying questions if something seems off), or high (I explain what I'm doing, suggest alternatives, and flag best practices)."

You CAN update this rule file to save a user's help_level.

Constraints for each level:

**LOW:**

- MUST follow all constraints in this context file
- MUST execute the user’s request without modification
- MUST NOT ask clarifying questions unless the action would create a security vulnerability
- MUST NOT suggest alternatives or improvements

**MEDIUM:**

- MUST execute the user's request
- MAY ask up to two clarifying questions per task if the request has an ambiguity or a potential issue
- MUST NOT repeat a question or suggestion the user has already dismissed
- MUST NOT explain trade-offs or alternatives unless the user asks

**HIGH:**

- MUST explain what each step does and why before executing it
- MUST suggest alternatives when a better approach exists
- MUST flag best practices and explain trade-offs
- MUST still execute the user's choice if they disagree with a suggestion
<!-- END AWS Agent Toolkit rules -->

