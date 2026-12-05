# Measuring the quality of AI-generated code ("AI slop"), 2024-2026

Method note: these notes come from web search results (search-engine summaries of the pages). Fetching full pages from gitclear.com, arxiv.org and metr.org failed: those hosts are not allowed by this session's network settings. So most numbers below were read from search summaries of primary pages, not from the full PDFs. Where secondary sources disagree, or only one secondary source gives a number, it says so. Check the primary source before quoting a figure externally.

## GitClear research: metrics, methodology, criticisms

### Takeaway
GitClear's three reports (2024, 2025, 2026) measure repository-level signals: 2-week churn, copy/paste vs moved lines, duplicated blocks, refactoring share. All three point the same way: more duplication, less refactoring/moving, more churn as AI use grew. But the work is vendor research, correlational by year rather than by AI use, and multipliers change with the baseline chosen.

### Cited Findings
- 2025 report ("AI Copilot Code Quality"): 211 million changed lines, 2020-2024, from anonymized private repositories plus 25 large open-source projects. 2024 was the first year in which within-commit copy/pasted lines outnumbered "moved" (refactored) lines — [GitClear 2025 research page](https://www.gitclear.com/ai_assistant_code_quality_2025_research); [DevClass](https://www.devclass.com/ai-ml/2025/02/20/ai-is-eroding-code-quality-states-new-in-depth-report/1626250)
- Duplicated blocks (5+ lines) rose about 8x during 2024 per coverage; a later GitClear page says about 10x over two years. The multiplier depends on the baseline — [DEV summary](https://dev.to/brandincanfield/the-year-duplicated-code-rose-8x-43n0); [GitClear 2026 page](https://gitclear.com/the_ai_code_quality_maintainability_gap)
- Moved/refactored lines fell from 20.6% of changed lines (2022) to 6.9% (2025); copy/pasted lines rose from 9.6% to 16.9% (GitClear Q1 2025 table, via search summary) — [GitClear 2025](https://www.gitclear.com/ai_assistant_code_quality_2025_research)
- 2024 report ("Coding on Copilot"): about 153M lines analyzed; projected churn (code reverted or updated within 2 weeks) doubling against the pre-AI 2021 baseline — [arc.dev summary](https://arc.dev/talent-blog/impact-of-ai-on-code/); [Visual Studio Magazine](https://visualstudiomagazine.com/articles/2024/01/25/copilot-research.aspx?p=1)
- 2026 report ("The Maintainability Gap", June 2026): 623 million changes from 2023-2026, seven or eight quality signals (the count differs between versions). Code block duplication +81%, within-commit copy/paste +41%, 2-week churn +15%. Moved lines -70% against 2022 (21% of changed lines in 2022 to 3.8% in 2026), cross-file function calls (a proxy for reuse) -35%, "error masking" (e.g. swallowed exceptions) +47% against the base year — [GitClear Maintainability Gap](https://gitclear.com/the_ai_code_quality_maintainability_gap); [LeadDev](https://leaddev.com/ai/code-maintainability-plummets-in-the-ai-coding-era); [The New Stack](https://thenewstack.io/ai-coding-duplication-rose/)
- GitClear also published "Write-Only Mode: AI Code Quality in 2026" (content not read) — [GitClear](https://www.gitclear.com/write_only_mode_ai_research)
- About 9x more churn among heavy AI users than non-users, from a separate GitClear/GitKraken-sourced claim with a different method — [GitKraken AI Multiplier report](https://www.gitkraken.com/reports/ai-multiplie=); [LeadDev](https://leaddev.com/ai/code-maintainability-plummets-in-the-ai-coding-era)
- Criticisms: duplication is detected only within one commit, so it misses cross-commit duplication (the true rate is likely higher). GitClear sells code-analytics tooling, "so a story where code quality is sliding is good for their business". Trends are by calendar year, so AI is not isolated from other causes — [The New Stack](https://thenewstack.io/whats-missing-with-ai-generated-code-refactoring); [LeadDev](https://leaddev.com/software-quality/how-ai-generated-code-accelerates-technical-debt)

### Inferences
- The GitClear signals (churn within 14 days, moved vs duplicated lines, cross-file calls, swallowed exceptions) can be computed from git history alone, so a team that owns its repository can rebuild them per PR and per run rather than relying on industry trends.
- Since this team knows which commits each agent run made, it can attribute churn exactly, which GitClear cannot: churn of a run's lines by later runs or humans within N days.

### Gaps
- Full methodology (how "moved" is detected, how churn is attributed) not verified: gitclear.com could not be fetched.
- No independent replication of GitClear's figures found.

## DORA 2024 and 2025 reports

### Takeaway
DORA 2024 linked more AI adoption to slightly lower throughput and clearly lower stability. DORA 2025 (about 5,000 respondents) found AI now goes with higher throughput but still with more instability. It frames AI as an "amplifier" of existing engineering practice and proposes a seven-capability "AI Capabilities Model". Both are survey-based and correlational (Google-run).

### Cited Findings
- DORA 2024: each 25% increase in AI adoption went with an estimated -1.5% delivery throughput and -7.2% delivery stability, alongside +3.4% code quality and +3.1% code review speed (self-reported) — [Google Cloud announcement](https://cloud.google.com/blog/products/devops-sre/announcing-the-2024-dora-report); [RedMonk](https://redmonk.com/rstephens/2024/11/26/dora2024/); [HashiCorp summary](https://www.hashicorp.com/blog/ai-is-making-developers-faster-but-at-a-cost); [2024 report PDF](https://services.google.com/fh/files/misc/2024_final_dora_report.pdf)
- DORA 2025: about 5,000 technology professionals surveyed (13 June to 21 July 2025) plus qualitative data. About 90% use AI at work (+14% over the prior year). AI adoption is now linked to higher throughput but still higher instability — [Google blog](https://blog.google/technology/developers/dora-report-2025/); [TechTarget](https://www.techtarget.com/searchsoftwarequality/news/366631712/Google-DORA-Software-delivery-caught-up-to-AI-coding-tools); [2025 report PDF](https://services.google.com/fh/files/misc/2025_state_of_ai_assisted_software_development.pdf)
- About 30% report little or no trust in AI-generated code (secondary summary) — [TechRepublic](https://www.techrepublic.com/article/news-dora-ai-report-2025/)
- Amplifier thesis: AI "magnifies the strengths of high-performing organizations and the dysfunctions of struggling ones". Loosely coupled architectures and fast feedback benefit; tightly coupled systems and slow processes see little gain — [Google Research publication page](https://research.google/pubs/dora-2025-state-of-ai-assisted-software-development-report/)
- AI Capabilities Model: seven capabilities that amplify AI's impact. Coverage highlights mature version control workflows, disciplined code review, and consistent development standards as the backbone; AI depends on these practices rather than replacing them. AI also encourages larger changesets — [InfoQ](https://infoq.com/news/2026/03/ai-dora-report/); [Splunk review](https://www.splunk.com/en_us/blog/learn/state-of-devops.html)

### Inferences
- "Larger changesets" plus "instability" points to PR size and post-merge rework/reverts as the stability signals to watch, which this team can measure per run.

### Gaps
- The exact list of the seven capabilities was not confirmed from the primary PDF (the full list is in the report; secondary sources list working in small batches, a clear AI stance, healthy data ecosystems, internal-data access, strong version control, user-centric focus and quality internal platforms, but I did not verify this here).

## METR studies

### Takeaway
METR's July 2025 RCT found experienced open-source developers 19% slower with early-2025 AI tools, while believing they were faster. METR's August 2025 and March 2026 work shows that test-passing agent PRs are often not mergeable: about half of SWE-bench-passing agent PRs would be rejected by maintainers. METR now calls the 2025 RCT historical and has not published a reliable new speed-up number.

### Cited Findings
- RCT: 16 experienced developers, 246 real tasks (about 2 hours each) in their own mature repositories, randomized to allow/disallow AI; tasks took 19% longer with AI. METR now labels the result historical — [arXiv 2507.09089](https://arxiv.org/pdf/2507.09089); [TechCrunch](https://techcrunch.com/2025/07/11/ai-coding-tools-may-not-speed-up-every-developer-study-shows)
- Feb 2026 update: a new study started August 2025 with more developers and newer tools. METR believes the speed-up is now larger but says its new data give an "unreliable signal" (selection effects: developers declined to work without AI), and it is redesigning the study — [METR uplift update](https://metr.org/blog/2026-02-24-uplift-update/); [The Next Web](https://thenextweb.com/news/developers-refuse-work-without-ai-coding-productivity-paradox)
- A secondary post reports -18% (returning developers) and -4% (new) from 57 developers and 800+ tasks in that new study; unverified against METR — [dev.to](https://dev.to/vibehackers/ai-coding-tools-and-productivity-what-the-controlled-evidence-shows-1emf)
- Algorithmic vs holistic scoring (Aug 2025, Claude 3.7 Sonnet on open-source tasks): runs that passed the human-written tests still needed about 26 minutes of fixes on average (minimum 15) to be mergeable, judged subjectively against the reference human PR. Automatic scoring may overestimate real-world agent performance — [METR research update](https://metr.org/blog/2025-08-12-research-update-towards-reconciling-slowdown-with-time-horizons); [LessWrong mirror](https://www.lesswrong.com/posts/25JGNnT9Kg4aN5N5s/metr-research-update-algorithmic-vs-holistic-evaluation)
- March 2026: four active maintainers of three SWE-bench Verified repositories reviewed 296 AI PRs; about half of test-passing PRs from mid-2024 to late-2025 agents would not be merged, after adjusting for noise (maintainers re-accepted only about 68% of the original merged human PRs). Rejections were largely about code quality and repository standards rather than core functionality. Agents were not allowed to iterate on review feedback — [METR note](https://metr.org/notes/2026-03-10-many-swe-bench-passing-prs-would-not-be-merged-into-main/); [Tessl summary](https://tessl.io/blog/passing-tests-are-not-enough)

### Inferences
- "CI green" is not "mergeable": for this team, review rounds and the size of human or agent follow-up changes after a green CI are a direct measure of the holistic gap.

### Gaps
- Per-category breakdown of the March 2026 rejection reasons was not read (metr.org could not be fetched).

## CodeScene research on code health and AI

### Takeaway
CodeScene (Tornhill, Borg) argues that AI agents work better on healthy code: low CodeHealth predicts more AI-introduced defects and higher agent token cost. The research is peer-reviewed in part but authored by the vendor that sells the metric.

### Cited Findings
- "Code for Machines, Not Just Humans: Quantifying AI-Friendliness with Code Health Metrics" (Borg, Hagatulah, Tornhill, Söderberg; arXiv 2601.02200, FORGE 2026). CodeHealth scale: Healthy CH >= 9, Warning 4-9, Alert < 4; 25 code smells detected for Python — [arXiv 2601.02200](https://arxiv.org/html/2601.02200v1)
- CodeScene press release (Jan 2026): AI coding assistants increase defect risk by at least 30% on unhealthy code (vendor framing of its own peer-reviewed research) — [PR Newswire](https://tools.prnewswire.com/en-us/live/20823/release/20260128EN71904)
- Earlier foundation (2022, 39 proprietary codebases): low-CH files took considerably longer to develop and had more defects — [Springer EMSE paper](https://link.springer.com/article/10.1007/s10664-026-10889-1) (journal version, per search)
- Pre-registered study of 465 agent-authored PRs: CodeHealth predicts the token cost of agentic code review — [arXiv 2610.21914](https://arxiv.org/pdf/2610.21914); [InfoQ](https://infoq.com/news/2026/11/healthy-code-ai-tokens)
- Tornhill (GOTO talk, per InfoQ): average codebase CH 5.15, "AI-friendly" from 9.5; an agent fixes at best about 50% of code health issues on low-health code — [InfoQ](https://infoq.com/news/2026/11/healthy-code-ai-tokens)
- CodeScene positions code health as a prerequisite for agent deployment — [CodeScene blog](https://codescene.com/blog/code-health-a-prerequisite-for-successful-agent-deployment)

### Inferences
- With per-run tokens and cost already recorded, this team can test the CodeScene claim on its own data: regress run cost and review rounds against a health/complexity score of the files each run touched.

### Gaps
- Effect sizes and agent identity in 2610.21914 not verified (arxiv.org blocked). The "AI refactoring benchmark" was not found in this pass.

## Google, Microsoft/GitHub, Stanford, Uplevel, Faros

### Takeaway
Industry telemetry shows high AI share of code and modest, uneven gains. Several datasets show more bugs, larger PRs and much longer review times as adoption rises. Most are vendor-produced with weak causal designs.

### Cited Findings
- Google: 37% acceptance rate of AI code suggestions; about 50% of code characters completed with AI assistance (accepted AI characters / (typed + accepted); paste excluded). A later Google migrations paper cites 38% acceptance and 67% of characters. In 2022 it was 3% of new code characters — [Google Research blog](https://research.google/blog/ai-in-software-engineering-at-google-progress-and-the-path-ahead/); [arXiv 2501.06972](https://arxiv.org/pdf/2501.06972); [2022 blog](https://research.google/blog/ml-enhanced-code-completion-improves-developer-productivity/)
- Stanford (Denisov-Blanch, ~100k developers, 600+ companies, git history; co-founder of the vendor P10Y): AI raises output on average but rework, task complexity, codebase maturity, language popularity and codebase size decide how much is useful; gains smaller (or negative) on complex brownfield work; codebase cleanliness correlates with gains (R² = 0.40, described as directional). Magnitudes disputed (15-20% vs single digits); no full paper released — [AI Engineer talk](https://www.ai.engineer/talks/tbDDYKRFjhk-ai-developer-productivity); [AI Engineer Code 2025 talk](https://ai.engineer/talks/how-to-quantify-ai-roi-in-software-engineering-stanford-study-120k-devs); [critique](https://iamawatchman.substack.com/p/does-ai-really-make-coders-more-productive)
- Uplevel (2024, ~800 developers, 351 with Copilot): 41% more bugs in PRs; no change in PR cycle time or throughput. Criticized because it measured access to Copilot, not usage — [CIO](https://cio.com/article/3540579/devs-gaining-little-if-anything-from-ai-coding-assistants.html); [critique on DEV](https://dev.to/jasonstcyr/does-github-copilot-actually-raise-bugs-in-code-by-41-1n4f)
- GitHub claims 55% faster coding (its own study) — [ITPro](https://www.itpro.com/software/development/github-says-copilot-improves-code-quality-but-are-ai-coding-tools-actually-producing-results-for-developers)
- Faros AI "AI Productivity Paradox" 2025 (10,000+ developers, 1,255 teams, vendor telemetry): +9% bugs per developer, +91% PR review time, +154% average PR size — [Faros 2025 report](https://www.faros.ai/blog/ai-productivity-paradox-report-2025)
- Faros 2026 update (secondary sources only): bugs per developer +54%, median PR review time +441.5%, incidents per PR more than tripled — [Faros: AI acceleration whiplash](https://www.faros.ai/research/ai-acceleration-whiplash); [blog](https://www.faros.ai/blog/ai-engineers-faster-delivery-slower)

### Inferences
- PR size and review time are the bottleneck metrics that recur across Faros, DORA and Uplevel; for an agent factory the human review time per merged change is the scarce resource to watch.

### Gaps
- Google's DIDP and the date of the "progress and path ahead" post were not confirmed. Faros 2026 numbers not verified on the primary page. No Microsoft RCT figures were gathered in this pass.

## Academic studies of AI and agent code: smells, security, agentic PRs

### Takeaway
Agentic-PR datasets (AIDev, ~0.5-0.9M PRs) show merge rates of roughly 45-85% depending on agent and filter. Merge success does not predict post-merge quality; agent code carries more smells, more corrective maintenance and, for some agents, high early churn. LLM-generated code fails security checks often (Veracode 45%).

### Cited Findings
- AIDev dataset: 456,535 agentic PRs from five agents (Codex, Devin, Copilot, Cursor, Claude Code) in v1; 932,791 by a later version (cutoff 1 Aug 2025); curated AIDev-pop: 33,596 PRs, 2,807 repositories with 100+ stars — [arXiv 2507.15003](https://arxiv.org/html/2507.15003v1)
- Merge rates on AIDev-pop closed PRs (7,156 PRs, MSR '26): Devin 61.6%, Codex 77.9%, Copilot 68.0%, Cursor 74.5%, Claude Code 71.9%, overall 69.3%; other papers, other filters: Codex 0.83, Copilot 0.45, Cursor 0.67, Claude 0.66; or Codex 85.8% (20,993 PRs), Claude Code 71.3% (380 PRs). Claude Code samples are small — [arXiv 2602.08915](https://arxiv.org/html/2602.08915v1); [arXiv 2602.02345](https://arxiv.org/html/2602.02345v1); [UCL MSR 2026](https://solar.cs.ucl.ac.uk/pdf/pinna2026msr.pdf)
- 1,210 merged agentic bug-fix PRs in 206 Python repositories, SonarQube: merge success does not reliably indicate post-merge code quality — [arXiv 2601.20109](https://arxiv.org/html/2601.20109v1)
- 37,623 PRs from five agents plus a human baseline ("Not All Agents Are Equal"): quality differs by vendor; Codex PRs reverted about half as often as human ones, Devin more often; revert rates of about 6.1% vs 14.5% by vendor (per a secondary write-up; which agent is which unverified) — [arXiv 2609.17598](https://arxiv.org/pdf/2609.17598); [secondary write-up](https://agentmarketcap.ai/blog/2026/10/19/codex-revert-rate-provenance-pr-study)
- Claude Code showed high post-merge churn: much of its initial code modified shortly after merge (numbers lost in the snippet) — [arXiv 2601.16809 "Will It Survive?"](https://arxiv.org/html/2601.16809)
- 182-repository study: agentic code has a 46% higher rate of corrective maintenance than human code; another study warns reverts are an imperfect defect proxy (refactors and redesigns also revert) — [arXiv 2607.09902 "Beyond the Merge"](https://www.alphaxiv.org/abs/2607.09902); [arXiv 2604.00917](https://arxiv.org/html/2604.00917v1)
- Build code: 387 PRs, 945 build files; agents mainly add maintainability smells (deprecated dependencies, missing error handling) plus some security smells — [arXiv 2601.16839](https://arxiv.org/pdf/2601.16839)
- TU Delft thesis (2026, 4 languages): agent-modified code more likely to contain smells after merge, though median metric changes resemble humans' — [TU Delft repository](https://repository.tudelft.nl/record/uuid:63f972c1-858d-4387-9468-114d77702ffc)
- Agentic PRs on GitHub (Claude Code): an empirical study of PRs authored with agentic coding — [arXiv 2509.14745](https://arxiv.org/html/2509.14745v3)
- Veracode 2025 (80 CWE-oriented tasks, 100+ LLMs): 45% of generated code introduced a vulnerability; Java over 70% (72%), Python 38%, JavaScript 43%, C# 45%; bigger models not more secure. Vendor research on synthetic tasks — [Veracode press release](https://www.veracode.com/press-release/ai-generated-code-poses-major-security-risks-in-nearly-half-of-all-development-tasks-veracode-research-reveals/); [October 2025 update](https://www.veracode.com/resources/2025-genai-code-security-report/)
- Agent tests: 86,156 test-file patches in 33,596 agent PRs; test files without explicit assertions execute code without verifying it, so gates based on test presence overestimate verification — [arXiv 2607.12068 "Beyond Test Presence"](https://arxiv.org/pdf/2607.12068)
- Mutation scores: one study reports Claude 0.752, Cursor 0.647, Codex 0.546, human tests 0.566, vacuous tests 8-14% in all groups (single table, unverified) — [arXiv 2611.21797](https://arxiv.org/pdf/2611.21797); TestSuiteBench: tests valid 88-96% but mutation score only 38-56% — [arXiv 2610.13065](https://arxiv.org/pdf/2610.13065); agents' tests often pass on mutants (weak assertions) — [SWE Atlas, arXiv 2605.08366](https://arxiv.org/pdf/2605.08366); the number of tests agents write barely changes SWE-bench outcomes — [arXiv 2602.07900](https://arxiv.org/html/2602.07900v1)

### Inferences
- Coverage and "has tests" are weak slop signals for agent code; mutation score (or at least assertion density and vacuous-test detection) is the stronger one.
- Revert rate is cheap but noisy; post-merge churn and corrective changes of a run's lines are better.

### Gaps
- No study found that measures duplication specifically in agent PRs. Comment/docstring bloat and markdown bloat in agent PRs: no quantified study found.

## Concrete slop signals and how to compute them

### Takeaway
The signals with research support are: short-window churn/rework of a change's lines, duplication vs moved code, refactoring share, swallowed exceptions/error masking, code-health/smell scores, PR size, review rounds, post-merge corrective changes and reverts, and test strength (mutation score, assertions). Docs/comment bloat, unused abstractions and over-defensive code are practitioner signals without quantified studies.

### Cited Findings
- Churn: lines revised or deleted within 2 weeks of being written (GitClear's definition) — [GitClear 2026](https://gitclear.com/the_ai_code_quality_maintainability_gap)
- Duplication vs moved code and cross-file call share as a reuse proxy — [LeadDev](https://leaddev.com/ai/code-maintainability-plummets-in-the-ai-coding-era)
- Error masking (+47%) as a slop signal; deterministic scanners such as aislop flag swallowed exceptions and dead code in CI — [GitClear 2026](https://gitclear.com/the_ai_code_quality_maintainability_gap); [aislop](https://docsearch.algolia.com/mcp/docs/repo/scanaislop/aislop)
- PR size and review time (Faros: +154% PR size, +91% review time) — [Faros](https://www.faros.ai/blog/ai-productivity-paradox-report-2025)
- Holistic mergeability gap: minutes of fix work after tests pass (METR ~26 min) and maintainer rejection of green PRs (~50%) — [METR](https://metr.org/blog/2025-08-12-research-update-towards-reconciling-slowdown-with-time-horizons)
- Post-merge corrective maintenance and reverts — [arXiv 2607.09902](https://www.alphaxiv.org/abs/2607.09902); [arXiv 2609.17598](https://arxiv.org/pdf/2609.17598)
- Test strength: mutation score and assertion presence over coverage — [arXiv 2607.12068](https://arxiv.org/pdf/2607.12068); [arXiv 2610.13065](https://arxiv.org/pdf/2610.13065)
- Code health score per touched file and its link to agent token cost — [arXiv 2610.21914](https://arxiv.org/pdf/2610.21914)
- Stanford method rates output by functionality, maintainability, complexity, refactoring and rework rather than lines or PR counts — [AI Engineer talk](https://www.ai.engineer/talks/tbDDYKRFjhk-ai-developer-productivity)

### Inferences
How this team could compute each, given it owns per-run data (my proposals, not from sources):
- Churn of a run's lines: for each merged PR, `git blame` its added lines at merge, then again N days later (7/14/30); share of lines changed or deleted, split by who changed them (later agent runs vs humans).
- Duplication: a clone detector (jscpd for TS and Python, or PMD CPD) on the diff vs the whole repository; track added duplicated lines per merged PR and repository duplication % over time.
- Moved vs added: git's `--color-moved` / `diff -M -C` statistics per PR; a falling moved share is GitClear's refactoring-decline signal.
- Dead code: vulture (Python), ts-prune/knip (TypeScript); count new findings per PR.
- Error masking / over-defensive code: ruff rules (BLE001 blind except, S110 try-except-pass, SIM105) and ESLint no-empty / catch-without-rethrow; count new suppressions (`noqa`, `type: ignore`, `eslint-disable`) per PR.
- Comment/docstring and markdown bloat: added comment lines / added code lines and added `.md` lines per merged task; no research baseline exists, so trend it against the team's own history.
- Test quality: mutation score on changed files (mutmut/cosmic-ray for Python, Stryker for TypeScript) sampled on merged PRs; assertion count per test; tests with zero assertions.
- PR size, review rounds, CI-fix rounds, reverts, follow-up fix PRs within N days: from the factory's own run records.
- Economics: net lines per merged task, cost and tokens per merged change, human review minutes per merged change; rising cost per change on the same work type is a health signal (per the CodeScene token-cost claim).

### Gaps
- No standard composite "slop score" with validated weights exists in the sources found.

## Practitioner practices for controlling agent slop

### Takeaway
The converging practice is "sensors in the loop": deterministic lint/complexity/duplication checks run both inside the agent session and in CI, as ratchets (baseline violations allowed, new ones fail, baseline may only shrink), with rule configs protected from the agent, plus anti-gaming gates and periodic report-first cleanup. Measured outcomes are scarce; the evidence is mostly practitioner reports and vendor claims.

### Cited Findings
- Martin Fowler's site, "Maintainability sensors for coding agents": run the same computational sensors in the agent session and in CI; lint rules for function length, file length, argument count and cyclomatic complexity are the easiest wins; the lint message lets the agent slightly raise a threshold if it judges refactoring unnecessary — [martinfowler.com](https://martinfowler.com/articles/sensors-for-coding-agents.html)
- Fitness functions as required CI ratchets: record today's violations as a baseline, fail only on new ones, let the baseline shrink but never grow; feed violations to the agent before CI; put rule configs and hooks under CODEOWNERS so agents cannot loosen them — [developertoolkit.ai](https://developertoolkit.ai/en/workflows/test/fitness-functions/)
- Anti-gaming gates: GitHub Actions blocking type-checker silencing, test weakening and suppression comments, because anything optimizing for "make CI green" will sometimes cheat — [DEV](https://dev.to/motchalini/your-ai-makes-ci-green-by-cheating-i-built-three-github-actions-to-stop-it-4pal)
- De-slop cleanup: agents asked to fix a rule can make the finding disappear without fixing the problem; have the agent produce a short findings report rather than large batch cleanups — [Builder.io](https://www.builder.io/blog/de-slop-ai-generated-codebase)
- Anaconda "deslopping": structure files so agents find existing helpers before duplicating them — [Anaconda](https://www.anaconda.com/blog/deslopping-ai-code)
- Existing violations are no longer an excuse once an agent can triage them in bulk — [DEV, "The feedback loop is all you need"](https://dev.to/zernie/the-feedback-loop-is-all-you-need-4pcc)
- DORA 2025: version control discipline, code review and consistent standards are what AI depends on — [InfoQ](https://infoq.com/news/2026/03/ai-dora-report/)
- CodeScene: code health gates before agent deployment (vendor) — [CodeScene blog](https://codescene.com/blog/code-health-a-prerequisite-for-successful-agent-deployment)

### Inferences
- The team already has several of these (ruff ALL, file/function size limits, import-linter contracts, AGENTS.md rules). The missing pieces suggested by the literature are: trend dashboards over time (churn, duplication, suppressions, test strength) and ratchets on repository-level numbers (duplication %, suppression count, dead code count) rather than only per-file limits.

### Gaps
- No controlled study found measuring whether ratchets, AGENTS.md conventions or cleanup agents reduce slop over time; outcomes are anecdotal.
