# Static analysis and code quality tools landscape (Python + TypeScript monorepo, late 2026)

Research date: 2026-12-05. Method notes, read first:
- Package versions and release dates come from live queries of the PyPI JSON API and the npm registry made on 2026-12-05 (cited as the PyPI/npm project page). These are reliable.
- Vendor pricing pages (sonarsource.com, codescene.com, qlty.sh) could NOT be fetched directly from this session (host blocked by the session's network allowlist); prices below come from web-search snippets of those pages, official docs, and third-party trackers. Where sources disagree it is flagged. Re-check every price on the vendor page before a purchase decision.
- GitHub API access (stars, archived flag) was blocked in this session, so star counts are a gap throughout.

## 1. Commercial / SaaS platforms

### Takeaway
For a small private repo the cheapest serious options are SonarQube Cloud's free tier (private code up to 50k LOC, which this ~60k-line Python + TS repo likely exceeds, so the paid Team plan from roughly $32-34/month applies), GitHub Code Quality ($10/active committer/month, new in 2026, CodeQL-based maintainability/reliability ratings with PR comments), and Qlty's free tier. CodeScene is the only one centred on behavioural "code health"/hotspots (git history), free for OSS and about EUR 18/active author/month otherwise. All of these become free (or nearly) if the repo goes public. CodeSonar is not a sensible fit.

### Cited Findings

**SonarQube Cloud (formerly SonarCloud)**
- Sonar's pricing page: "SonarQube Team Plan, free for your private projects up to 50k LOC. No card, no expiry." — [Sonar Cloud pricing](https://www.sonarsource.com/products/sonarqube/cloud/pricing/); docs confirm the Free plan analyses "up to 50k lines of private code" — [SonarQube Cloud subscription plans](https://docs.sonarsource.com/sonarqube-cloud/administering-sonarcloud/managing-subscription/subscription-plans)
- Team plan price: $34/month on one Sonar page, $32/month ("previously listed at $65") on others, EUR 30 on the German page; billing is by lines of code, not seats; Team tiers start at 100k LOC — [Sonar Cloud plans](https://www.sonarsource.com/plans-and-pricing/sonarqube-cloud/); [Dupple guide, Nov 2026](https://dupple.com/learn/sonarqube-cloud-pricing) (conflict between $32 and $34 unresolved)
- Third-party claim the free tier caps an organization at 5 members — [Dupple](https://dupple.com/learn/sonarqube-cloud-pricing) (not confirmed on Sonar's own pages)
- Billing model doc — [SonarQube Cloud billing model](https://docs.sonarsource.com/sonarqube-cloud/administering-sonarcloud/managing-subscription/billing-model)
- Public (open source) projects have historically been free on SonarCloud; I did not get a 2026 primary-source quote confirming it in this session (see Gaps).
- Sonar markets the Cloud plans as "Works with your coding agents" / "Code verification and governance for the AI era" (page titles) — [Sonar Cloud pricing](https://www.sonarsource.com/products/sonarqube/cloud/pricing/)

**SonarQube Server and Community Build (self-hosted)**
- Community Build: branch analysis on the main branch only; pull request analysis "Not available" — [Community Build feature comparison](https://docs.sonarsource.com/sonarqube-community-build/feature-comparison-table/)
- Developer edition adds branch/PR analysis (and therefore PR decoration), more languages, stronger security; PR decoration for monorepos is an Enterprise feature — [SonarQube Server editions 2026.4](https://docs.sonarsource.com/sonarqube-server/2026.4/discovering/sonarqube-server-editions.md); [Sonar downloads, release 26.11](https://www.sonarsource.com/downloads/); [community forum](https://community.sonarsource.com/t/branch-scanning-sonarqube-community/110477)
- Without branch analysis there is no PR decoration in Community Build (third-party explanation) — [dev.to comparison](https://dev.to/rahulxsingh/sonarqube-community-vs-developer-edition-24oo)
- Python support: Sonar announced Python 3.14 support (with new rules) in late 2025; I found no Python 3.15 announcement — [Sonar community Python tag](https://community.sonarsource.com/tag/python); [SonarQube Python docs](https://docs.sonarsource.com/sonarqube-server/analyzing-source-code/languages/python)
- Latest Community Build release seen: 26.11.0 — [Sonar downloads](https://www.sonarsource.com/downloads/)

**CodeScene**
- Free for open-source projects; GitHub Marketplace listing describes a free plan for up to 50 OSS projects, unlimited active authors — [CodeScene FAQ](https://codescene.io/faq); [GitHub Marketplace](https://fr.github.com/marketplace/codescene)
- Standard: about EUR 18 per active author/month billed annually (EUR 20 monthly per one source), unlimited private repos; Pro: about EUR 27/active author/month, adds portfolio overview, team and delivery insights, code coverage; Enterprise custom. Some sources list the same numbers in USD — [CodeScene plans](https://codescene.io/plans); [toolradar](https://toolradar.com/tools/codescene/pricing); [stackpick](https://stackpick.net/pricing/codescene/) (currency conflict)
- "Active author" = committed in the past three months, counted once across projects; historic authors free — [CodeScene pricing](https://codescene.com/pricing)
- CodeHealth Monitor (IDE) is listed among paid plan features; no evidence it is free for private code — [CodeScene pricing](https://codescene.com/pricing)
- (Note for the AI-agent use case: CodeScene measures code health from code smells plus git-history hotspots and change coupling; agent-authored commits all count under whichever git author identity they use, which matters for per-author pricing.)

**CodeSonar (GrammaTech -> CodeSecure -> AdaCore)**
- AdaCore lists support beyond C/C++ for Java, C#, Kotlin, Python, Go, Rust, JavaScript, TypeScript; Python/JS/TS were added in 8.1; 9.0 added CWE references for Python warnings; current version 9.2 — [AdaCore CodeSonar](https://www.adacore.com/codesonar); [Verifysoft](https://www.verifysoft.com/en_codesonar.html)
- CodeSonar joined AdaCore (Oct 2025 digest; distributor notice 18 Jan 2026 says CodeSecure is now part of AdaCore; dates differ) — [AdaCore Digest Oct 2025](https://www.adacore.com/uploads/digest/AdaCore-Digest-October-2025-Updated.pdf); [Verifysoft news](https://www.verifysoft.com/en_codesonar_news.html)

**Codacy**
- Free Developer plan for individuals; Team from $18/dev/month annual ($21 monthly), for teams up to 30 devs; free forever for open-source projects — [Codacy pricing](https://www.codacy.com/pricing)

**DeepSource**
- Open Source tier free; Team $24/contributor/month annual or $30 monthly per official billing docs; the upgrade guide says $10 (conflict); free tier reportedly capped at 1,000 PR analyses/month — [DeepSource billing docs](https://docs.deepsource.com/docs/platform/reference/billing); [DeepSource upgrade guide](https://deepsource.com/docs/guides/upgrade-plan); [toolquestor](https://toolquestor.com/vs/codacy-vs-deepsource)

**JetBrains Qodana**
- Community licence free, limited to Community linters; Python is supported in Community and Ultimate; the Community Python linter runs locally without a licence or Qodana Cloud account — [Qodana editions 2026.2](https://www.jetbrains.com/help/qodana/2026.2/pricing.html); [Qodana pricing 2025.3](https://www.jetbrains.com/help/qodana/2025.3/pricing.html)
- Ultimate: custom pricing, minimum 10 active contributors; cached page shows $5 and $15 per contributor/month tiers (labels unclear); 60-day trials — [Qodana buy](https://jetbrains.com/qodana/buy) (unconfirmed figures)

**Semgrep**
- Semgrep CE and Opengrep (community fork after Semgrep's licence change) are free; Semgrep AppSec Platform free for up to 10 contributors and 10 private repos, then from $30/contributor/month; CE has no reporting features; the platform adds cross-file (Pro engine) analysis, Pro rules, dependency scanning, AI triage — [Semgrep vs Opengrep FAQ](https://docs.semgrep.dev/faq/comparisons/opengrep); [Semgrep Pro vs OSS](https://docs.semgrep.dev/semgrep-pro-vs-oss); [Semgrep pricing](https://semgrep.dev/pricing); [The New Stack on Opengrep](https://thenewstack.io/opengrep-launches-as-free-fork-after-semgrep-license-shift/)
- semgrep 1.188.0 released 2026-12-02, LGPL-2.1, requires Python >=3.10 — [PyPI semgrep](https://pypi.org/project/semgrep/)

**Code Climate Quality -> Qlty**
- Code Climate API disabled July 18, 2025; Quality orgs/repos/users import into Qlty; old test reporter not supported (CI change needed); Qlty claims "nearly all" Quality functionality "and much more" — [Qlty migration guide](https://docs.qlty.sh/migration/guide)
- Qlty Cloud has a $0/month tier with linting, coverage and maintainability checks; page title says "Free for unlimited private contributors" — [Qlty pricing](https://qlty.sh/pricing); [Qlty plans docs](https://docs.qlty.sh/cloud/billing/plans.md)
- Paid tiers per third parties: Pro $20, Enterprise $30 or $36 per contributor/month (conflicting) — [usagepricing](https://www.usagepricing.com/blueprint/qlty); [acr review](https://acr-9c8.pages.dev/tool/qlty)
- Qlty CLI licence reported variously as BSL 1.1, FSL, or "Fair Source" — sources disagree; check the repo LICENSE — [positioniseverything](https://www.positioniseverything.net/tools/qlty-cloud/)

**GitHub CodeQL / Code Security / Code Quality**
- Code scanning (CodeQL), secret scanning and dependency review are free on public repositories; private repos need paid licences billed per active committer — [GitHub Advanced Security billing](https://docs.github.com/en/enterprise-cloud@latest/billing/managing-billing-for-github-advanced-security/about-billing-for-github-advanced-security)
- GitHub Code Security $30/active committer/month, Secret Protection $19 (announced March 2025; 2026 price not re-confirmed) — [GitHub changelog 2025-03-04](https://github.blog/changelog/2025-03-04-introducing-github-secret-protection-and-github-code-security%C2%A0)
- GitHub Code Quality: public preview Oct 2025, GA 20 July 2026, $10 per active committer/month (active = pushed in last 90 days to a repo with it enabled), plus Actions minutes for the CodeQL runs; available on GitHub Team and Enterprise Cloud org repos — [GA changelog 2026-07-20](https://github.blog/changelog/2026-07-20-github-code-quality-is-now-generally-available); [Code Quality billing](https://docs.github.com/en/enterprise-cloud@latest/billing/concepts/product-billing/github-code-quality); [preview changelog](https://github.blog/changelog/2025-10-28-github-code-quality-in-public-preview/)
- Code Quality gives repo-level Maintainability and Reliability ratings from CodeQL rule findings, a separate "AI findings" dashboard, inline PR comments with Copilot Autofix, an org dashboard (score bubble chart, filters by team/topic); rule-based analysis covers C#, Go, Java, JavaScript, Python, Ruby, TypeScript — [About code quality](https://docs.github.com/en/code-security/concepts/about-code-quality); [Metrics and ratings](https://docs.github.com/en/code-security/reference/code-quality/metrics-and-ratings); [Explore code quality](https://docs.github.com/en/code-security/how-tos/maintain-quality-code/explore-code-quality)

### Inferences
- ~60k lines of Python plus the TS app and site is above SonarQube Cloud's 50k-LOC free cap, so a private repo would need the paid Team plan (first tier 100k LOC). If the repo goes public, SonarQube Cloud, CodeScene, Codacy, DeepSource, Qlty and GitHub code scanning are all free.
- For a team whose code is mostly written by agents, per-committer pricing (GitHub, Codacy, DeepSource, CodeScene, Semgrep) stays cheap because few human identities push; LOC pricing (Sonar) scales with output, which agents inflate.
- Duplication, complexity and maintainability trend dashboards: SonarQube (duplication %, cognitive complexity, tech debt), CodeScene (code health, hotspots, trends), Qlty (maintainability, duplication), Codacy/DeepSource. GitHub Code Quality gives ratings and findings but I found no duplication or dead-code metric in its docs.
- CodeSonar now lists Python/TS but is an enterprise safety/security SAST priced for regulated C/C++ shops; not a cost-effective fit here.
- Semgrep/CodeQL are security-oriented (custom rules can encode architecture bans, but import-linter already covers that).

### Gaps
- Exact current (Dec 2026) prices from Sonar, CodeScene and Qlty pricing pages could not be fetched; figures are from snippets and third parties with noted conflicts.
- No primary 2026 confirmation that SonarQube Cloud stays free for public projects (long-standing policy; unverified this session).
- No source found on Python 3.15 support in SonarQube, CodeScene, Codacy, DeepSource, Qodana or CodeQL. Python 3.15 is new (final release expected October 2026); expect lag in third-party parsers.
- SonarQube Server Developer edition price (LOC-based) not found.
- CodeScene AI refactoring (ACE) and MCP server details not confirmed in this session.

## 2. Python OSS: complexity, dead code, duplication, typing

### Takeaway
Actively maintained in 2026: complexipy (cognitive complexity, Rust), lizard (multi-language incl. TS), vulture and deadcode (dead code), pylint (R0801 duplicate-code), jscpd (cross-language clones), mypy and pyright. radon (last release March 2023), xenon (Oct 2024) and wily (Oct 2023) are stale; ruff already covers mccabe C901 and PLR thresholds, so radon/xenon add little beyond maintainability index and Halstead.

### Cited Findings
- radon 6.0.1, last release 2023-03-26, MIT (CC, MI, Halstead, raw metrics) — [PyPI radon](https://pypi.org/project/radon/)
- xenon 0.9.3, 2024-10-21, MIT (threshold gate on radon) — [PyPI xenon](https://pypi.org/project/xenon/)
- complexipy 9.0.0, 2026-11-13, MIT, requires_python `<3.16,>=3.8` (so declares 3.15) — [PyPI complexipy](https://pypi.org/project/complexipy/)
- wily 1.25.0, 2023-10-11 (metrics over git history; stale) — [PyPI wily](https://pypi.org/project/wily/)
- lizard 1.26.1, 2026-11-16, MIT (CCN, NLOC, params; many languages incl. TypeScript; has a duplicate-code extension) — [PyPI lizard](https://pypi.org/project/lizard/)
- vulture 2.16, 2026-03-25, MIT, Python >=3.9 — [PyPI vulture](https://pypi.org/project/vulture/)
- deadcode 2.7.0, 2026-11-16, Python >=3.10 — [PyPI deadcode](https://pypi.org/project/deadcode/)
- pylint 4.1.5, 2026-11-29, GPL-2.0-or-later (duplicate-code R0801 is a pylint checker) — [PyPI pylint](https://pypi.org/project/pylint/)
- jscpd 5.4.3, 2026-11-08, MIT (npm; clone detection across many languages incl. Python and TS, HTML/JSON reports) — [npm jscpd](https://www.npmjs.com/package/jscpd)
- mypy 2.4.1, 2026-10-28, MIT — [PyPI mypy](https://pypi.org/project/mypy/); pyright 1.1.414 (PyPI wrapper), 2026-09-10, MIT — [PyPI pyright](https://pypi.org/project/pyright/)
- ruff's PyPI page lists Python 3.15 compatibility — [PyPI ruff](https://pypi.org/project/ruff)

### Inferences
- For agent-written code, the high-value additions over the current stack are: a cognitive-complexity gate (complexipy) and clone detection (jscpd for both languages, or pylint R0801 for Python only), plus dead-code detection (vulture or deadcode with a whitelist for FastAPI routes, Temporal activities and Pydantic fields, which are used dynamically).
- mypy/pyright strict mode is a large quality lever not in the current stack (ruff's ANN rules check annotations exist, not that they are correct).
- Trend over git history: wily is stale; SaaS (Sonar/CodeScene/Qlty) or a home-grown script storing complexipy/jscpd JSON per commit are the realistic options.

### Gaps
- Whether radon/wily still parse Python 3.14/3.15 syntax correctly was not tested.
- mypy and pyright Python 3.15 support status not found.
- GitHub stars unavailable (API blocked).

## 3. Python architecture / dependency graph tools

### Takeaway
import-linter and its engine grimp are very actively maintained (Nov 2026 releases) and remain the best fit for `fact.*` namespace packages; tach (Rust, module boundaries and interfaces) moved to a new org (tach-org) after a maintenance gap; pytestarch is maintained; pydeps and pyan3 maintained for graphs; impulse (Seddon) for exploring a package's graph; emerge is stale.

### Cited Findings
- import-linter 2.17, 2026-11-18, BSD-2, Python >=3.11 — [PyPI import-linter](https://pypi.org/project/import-linter/)
- Contract types documented: forbidden (including indirect imports), independence, layers (optional layers supported), plus a "protected" type in the latest docs; one search summary described it as forbidding cycles between siblings and mapped it to "acyclic_siblings", which is unverified and may be wrong — [import-linter contract types (stable)](https://import-linter.readthedocs.io/en/stable/contract_types/); [layers](https://import-linter.readthedocs.io/en/latest/contract_types/layers/)
- grimp 3.20, 2026-11-13, BSD-2 (import graph library behind import-linter) — [PyPI grimp](https://pypi.org/project/grimp/)
- impulse 2.2, 2025-12-12, BSD-2 (David Seddon's graph viewer) — [PyPI impulse](https://pypi.org/project/impulse/)
- pydeps 3.0.9, 2026-10-01, BSD-2 (Graphviz module graphs) — [PyPI pydeps](https://pypi.org/project/pydeps/)
- pyan3 2.9.0, 2026-10-06, GPL-2.0-or-later, `<3.16,>=3.10` (call graphs) — [PyPI pyan3](https://pypi.org/project/pyan3/)
- tach 0.35.3, 2026-10-06 — [PyPI tach](https://pypi.org/project/tach/); upstream moved to tach-org/tach; the dtach fork (created because the original was unmaintained) was archived 19 Nov 2025 once upstream moved and the fork author became a maintainer — [tach-org/tach](https://github.com/tach-org/tach); [DetachHead/dtach](https://github.com/DetachHead/dtach)
- pytestarch 5.1.1, 2026-11-08, Apache-2.0 (architecture rules as pytest tests) — [PyPI pytestarch](https://pypi.org/project/pytestarch/)
- emerge-viz 2.0.7, last release 2024-08-17 (interactive HTML d3 graphs, multi-language) — [PyPI emerge-viz](https://pypi.org/project/emerge-viz/)

### Inferences
- The repo already has the strongest Python boundary tool. Additions worth considering: an import-linter contract forbidding cycles between sibling modules inside each package (check the "protected"/acyclic contract docs for the installed 2.17), and tach only if interface (public API) enforcement is wanted.
- For interactive HTML on namespace packages: emerge (stale but works offline), pydeps (SVG via Graphviz, supports `--only fact`), impulse (built on grimp so it understands namespace packages as import-linter does).

### Gaps
- Exact semantics and names of import-linter's newer contract types not verified from primary docs.
- Whether `lint-imports` itself emits graphs: not found.
- Sourcetrail successors (e.g. NumbatUI fork) not researched in this session.

## 4. TypeScript OSS

### Takeaway
knip (unused files/exports/deps) and dependency-cruiser (rules + graph output) are very active and the right picks; madge's last release is Aug 2024; ts-prune is long dead (use knip); eslint-plugin-sonarjs is active (cognitive complexity, duplicate strings, identical functions) but LGPL-3.0.

### Cited Findings
- knip 6.52.0 released 2026-12-05, ISC — [npm knip](https://www.npmjs.com/package/knip)
- dependency-cruiser 18.9.0, 2026-11-22, MIT — [npm dependency-cruiser](https://www.npmjs.com/package/dependency-cruiser)
- madge 8.0.0, last release 2024-08-05, MIT — [npm madge](https://www.npmjs.com/package/madge)
- ts-prune 0.10.3, last release 2021-12-12 — [npm ts-prune](https://www.npmjs.com/package/ts-prune)
- eslint-plugin-sonarjs 4.2.3, 2026-11-25, LGPL-3.0-only — [npm eslint-plugin-sonarjs](https://www.npmjs.com/package/eslint-plugin-sonarjs)
- @nx/js 24.1.1, 2026-12-03, MIT (Nx project graph) — [npm @nx/js](https://www.npmjs.com/package/@nx/js)
- ESLint core rules complexity, max-lines, max-lines-per-function, max-depth exist in core ESLint (general knowledge; not re-sourced this session).

### Inferences
- knip + dependency-cruiser cover dead exports and architecture drift in `web/` and `site/`; eslint-plugin-sonarjs adds cognitive complexity to match complexipy on the Python side. Nx is overkill unless the build moves to Nx.

### Gaps
- No source pulled for madge maintenance intentions beyond release date.

## 5. Mutation testing and coverage

### Takeaway
All main tools are maintained: mutmut 3.10 (Dec 2026), cosmic-ray 8.9 (Nov 2026), Stryker 10.1 (Oct 2026); coverage.py 7.18, vitest coverage-v8 5.1, diff-cover 12.0 (Dec 2026) for gating coverage on changed lines only.

### Cited Findings
- mutmut 3.10.0, 2026-12-02, BSD-3 — [PyPI mutmut](https://pypi.org/project/mutmut/)
- cosmic-ray 8.9.0, 2026-11-10 — [PyPI cosmic-ray](https://pypi.org/project/cosmic-ray/)
- @stryker-mutator/core 10.1.1, 2026-10-23, Apache-2.0 — [npm Stryker](https://www.npmjs.com/package/@stryker-mutator/core)
- coverage 7.18.0, 2026-11-29, Apache-2.0, Python >=3.11 — [PyPI coverage](https://pypi.org/project/coverage/)
- @vitest/coverage-v8 5.1.2, 2026-11-25, MIT — [npm @vitest/coverage-v8](https://www.npmjs.com/package/@vitest/coverage-v8)
- diff-cover 12.0.0, 2026-12-04, Apache-2.0, Python >=3.11 — [PyPI diff-cover](https://pypi.org/project/diff-cover/)

### Inferences
- Mutation testing is a direct check on agent-written tests that assert little; run it on changed modules only (it is slow on a 60k-line codebase). diff-cover fits the repo's "run what the change touches" CI philosophy.

### Gaps
- Mutmut/cosmic-ray compatibility with pytest-xdist and Temporal test environments not checked.

## 6. Visualization and history-based tools

### Takeaway
CodeCharta (MaibornWolff) is actively released (Nov 2026) and renders metrics as a 3D city with importers for Sonar and others; code-maat and Gource are the classic git-history tools; emerge gives interactive HTML graphs but is stale.

### Cited Findings
- codecharta-analysis 2.4.0, 2026-11-10, BSD-3 (npm) — [npm codecharta-analysis](https://www.npmjs.com/package/codecharta-analysis)
- emerge-viz last release 2024-08-17 — [PyPI emerge-viz](https://pypi.org/project/emerge-viz/)

### Inferences
- A free "CodeScene-lite": code-maat (hotspots, change coupling from git log) + CodeCharta visualisation, fed with complexipy/lizard metrics.

### Gaps
- CodeCharta's importer list (Sonar, CodeScene, code-maat, etc.), code-maat and Gource maintenance status were not verified in this session (GitHub blocked).
