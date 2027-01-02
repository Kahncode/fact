# Competitor copy: Warp and Factory (read 1 Dec 2026)

Public marketing pages, read for buyer objections and voice. Quotes are verbatim and short. Pages read: warp.dev (home,
/factories, /enterprise, /pricing); factory.com (factory.ai redirects there: home, /pricing, /security, /enterprise).
Warp's pricing page showed conflicting prices; Factory's home was only partly readable.

## Warp

- **Hero:** "The software factory infrastructure platform". "build on Warp: factories as code, any model or harness,
  with evals, benchmarks, and self-improvement built in." /factories: "Measurement > Vibes". /enterprise: "Interactive
  agents don't scale. Factories do."
- **Claims:** "Your software factory, defined in code." "Baked-in measurement and self-improvement". "Cutting our cost
  per PR from $80 to $30". "Warp is enterprise ready". "Open at every layer" (any agent, any model, your compute or
  ours). "Opinionated, but flexible". "Set up your first factory in 5 minutes". "Agents prove their work with computer
  use". A live counter: "224 tasks · 0 active · 1,422 PRs shipped".
- **Objections answered:** security and compliance (SOC 2 Type 2, zero data retention, secret redaction); hosting (their
  cloud or your VPC, bring your own LLM); customisation (`factory.yaml`, any harness, Claude Code or Codex);
  integrations (Slack, Linear, Jira, GitHub, GitLab); cost (usage-based, in dollars, budget caps); lock-in ("Open at
  every layer"); oversight ("from approving every step to allowing full autonomy", approval gates); quality (every run
  scored, evals).
- **FAQ:** "what is a cloud software factory?", "do i have to use warp's models or config?", "where does our data
  live?", "how do humans interact with the factory?", "can we start small?", "what does it cost?", and on /enterprise
  SSO/SCIM, training on data, agent spend, "How do we measure whether it's working?"
- **Pricing:** Free (bring your own keys), Build about $20/month, Max about $200/month, Business about $50/user/month,
  Enterprise custom; each plan includes agent usage at API rates, then pay as you go.
- **Tone:** confident, technical, playful lowercase, metrics-driven. "Measurement > Vibes"; "do i have to use warp's
  models or config?"

## Factory

- **Hero:** "Build Your Software Factory". "an agent-native software development platform for planning, building,
  reviewing, testing, and shipping production software." /enterprise: "Enterprise software development is more than just
  coding".
- **Claims:** "Industry-grade security and compliance", "Never misusing your data", "Securely hosted" (single-tenant
  VPC), "Built for large enterprises" (SSO, SAML, dedicated compute), "Native Integrations" (GitHub, GitLab, Jira,
  Linear, Slack, Teams, Notion, Sentry, PagerDuty and more), unsourced stats ("7x faster", "96.1% reduction"),
  enterprise logos (NVIDIA, Wipro, Blackstone).
- **Objections answered:** security and compliance first (SOC 2 Type I, GDPR, ISO 42001), "Your code is your IP", not
  used for training, on-premise and data residency on Enterprise, many models, bring your own keys on Free, human
  approval checkpoints, audit logs.
- **Pricing:** per seat: Free (bring your own inference), Pro $20, Plus $100, Max $200 per person per month; Teams
  $60/team + $40/person; Enterprise custom.
- **Tone:** formal, measured, security-first, outcome-focused. "Your code is your IP."

## What this means for fact (interviewer's reading)

- **Warp now claims most of fact's mechanism:** factories as code, any harness, measurement, self-improvement,
  "Opinionated, but flexible", "Open at every layer", and even a live PR counter. Positioning on mechanism alone
  ("workflows as code, measured") reads as a copy of Warp.
- **What Warp and Factory cannot say:** fully open source (Apache) and forkable; a public instance anyone can open, no
  account, showing the factory building itself; never written by hand; no seats and no enterprise tiers, at cost plus a
  stated cut; not enterprise and not corporate in look or voice.
- **Both answer security with certificates.** fact cannot (one person, no SOC 2). Its answer is the opposite move: say
  it is risky, show the code and the instance, and explain what is done about it.
- **Tone gap:** Warp is playful lowercase tech; Factory is formal enterprise. Neither is calm, warm or candid about
  risk. A coffee shop is open ground.
