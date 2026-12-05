# File-size and function-size limits for AI coding agents: evidence and how to measure them

Research note, 5 Dec 2026. Network limits in this session: arxiv.org and factory.ai could not be fetched directly (DNS blocked), so arXiv and Factory findings come from search-result extracts and abstracts, not full-text reads. Where a number was only seen in a snippet, it says so.

## 1. How coding agents actually read files, and whether file size affects tokens, edit accuracy or task success

### Takeaway
Agents do not load whole files by default when files are large: they grep, then read windows (Claude Code reads up to 2000 lines per call, with offset/limit). The one controlled measurement of view size (SWE-agent, 2024) found a 100-line window beat both a 30-line window and the full file; general long-context studies show accuracy falls as input grows. That supports "don't flood the context", but none of it measures file size in the repository as such, and a 300-line file is far below the size where these effects were observed.

### Cited Findings
- Claude Code's Read tool "reads up to 2000 lines by default", accepts `offset` and `limit`, and its description tells the model "When you already know which part of the file you need, only read that part"; Edit performs exact string replacement where `old_string` "must match the file exactly ... and be unique", else the edit fails (or `replace_all`); the file must be Read in the conversation before an Edit. — first-hand: the tool schemas of the Claude Code session that wrote this note (no URL); consistent with third-party write-ups: [file operations reference](https://vineetagarwal-code-claude-code.mintlify.app/reference/tools/file-operations), [Why Claude Code's Edit Tool Doesn't Mangle Your Files](https://finisky.github.io/en/claude-code-edit-tool)
- Lines over 2000 characters are truncated by the Read tool; one analysis reports Edit refuses after a partial (offset/limit) read because uniqueness cannot be guaranteed. The latter is unverified against Anthropic docs. — [gist of tool schemas](https://gist.github.com/bgauryy/0cdb9aa337d01ae5bd0c803943aa36bd); [finisky](https://finisky.github.io/en/claude-code-edit-tool)
- Claude Code uses agentic search (Glob/Grep/Read on demand) rather than a vector index; Anthropic's creator reportedly said early RAG versions were outperformed by agentic search. Secondary sources only. — [vadim.blog](https://vadim.blog/claude-code-no-indexing/); [neurals.ca](https://neurals.ca/tech/claude/agentic-search/)
- SWE-agent (Yang et al., NeurIPS 2024) ablation on SWE-bench Lite (300 tasks, GPT-4 Turbo): file viewer window of 100 lines resolved 18.0%, 30 lines 14.3%, full file 12.7%. The docs say "the file viewer works best when displaying just 100 lines in each turn". Single run per setting, one model, so a few points is within plausible noise. — [SWE-agent paper v1 HTML](https://arxiv.org/html/2405.15793v1); [SWE-agent ACI docs](https://princeton-nlp.github.io/SWE-agent/background/aci)
- Important nuance: in SWE-agent the "full file" condition dumps the whole file into the observation every time it is opened; the files in SWE-bench repos (Django, sympy, astropy) are often thousands of lines. The result is about how much the tool shows per step, not about how big files in the repository are. — inference from the paper's setup, [SWE-agent paper](https://arxiv.org/html/2405.15793v1)
- Lost in the Middle (Liu et al., 2023/TACL 2024): retrieval/QA accuracy is U-shaped over position, worst for information in the middle of long contexts. — [arXiv 2307.03172](https://arxiv.org/abs/2307.03172) (from knowledge of the paper; not re-fetched this session)
- Chroma "Context Rot" (Hong, Troynikov, Huber, July 2025): 18 models; reliability declines as input length grows even on simple tasks; worse with low query-target similarity and with distractors; mechanism unexplained. — [Chroma research](https://trychroma.com/research/context-rot); [code](https://github.com/chroma-core/context-rot)
- NoLiMa (Modarressi et al., ICML 2025): with no literal keyword match, at 32K tokens 11 of 12 models (v3; v2 says 10 of 12) fall below half their short-context score; GPT-4o from 99.3% to 69.7%. — [arXiv 2502.05167v3](https://arxiv.org/html/2502.05167v3); [ICML](https://icml.cc/virtual/2025/poster/46685)
- LongCodeBench (Rando et al., COLM 2025): code comprehension and repair up to 1M tokens; Claude 3.5 Sonnet on LongSWE-Bench drops from 29% to 3% going from 32K to 256K context; Qwen2.5 from 70.2% to 40%; length sensitivity grows with task complexity. — [LongCodeBench](https://arxiv.org/html/2505.07897v3)
- IBM follow-up (2026): long-context code QA with distractor code shows brittle behaviour, position-dependent retrieval and recency bias. — [arXiv 2602.17183](https://arxiv.org/html/2602.17183)
- Aider: whole-file edit formats are easiest for models but most token-hungry and cap editable file size; diff-like formats edit larger files cheaply but produce more edits the harness cannot apply, more so for weaker models. — [Aider benchmark notes](https://aider.chat/docs/leaderboards/notes.html); [Aider benchmarks](https://aider.chat/docs/benchmarks.html); [Flutter/Dart diffs vs whole files, 2026](https://arxiv.org/pdf/2609.05779)
- Practitioner reports (GitHub issues, not studies): one Rust project reports lightweight agents spending much of their context on 5k-12k-line files, with "missed edge cases, edit-anchor failures, and multi-round rework"; another notes large files make each agent turn costlier (more read, larger cache writes when the file changes) and that growth accretes in the module that already owns the behaviour; a TypeScript project sets 800 lines and states "No study gives a file-size limit, so 800 lines is a judgement". — [Kewton/CommandAgent #1210](https://github.com/Kewton/CommandAgent/issues/1210); [coding-review-agent-loop #1623](https://github.com/wwind123/coding-review-agent-loop/issues/1623); [spy4x/seed #1302](https://github.com/spy4x/seed/issues/1302)

### Inferences
- The measured long-context degradation starts at tens of thousands of tokens (NoLiMa at 32K, LongCodeBench at 32K+). A 300-line Python file is roughly 3-5K tokens; fact's 495-line `core/src/fact/core/activity_inputs.py` is 19.5 KB (about 5K tokens). Even a 2000-line file (one full Read) is about 20-25K tokens. So a 300 vs 500 line threshold sits well inside the regime where no study shows a difference. The case against huge files (thousands of lines) is reasonably supported; the case for 300 specifically is not.
- Line count is a weak proxy for tokens. fact's own `AGENTS.md` is 343 lines but 153 KB (roughly 38K tokens), larger in tokens than seven 500-line source files, and it is loaded into every session. If the rationale is context, measure bytes/tokens, not lines.
- Where file size plausibly matters most for Claude Code specifically: (a) files over 2000 lines force multiple Reads or partial reads, (b) Edit's uniqueness rule fails more often in long files with repeated boilerplate, (c) every Read of a large file is re-sent on each subsequent turn (cached input, but still counted against context and compaction).
- The SWE-agent result argues for a tool-side fix (windowed reads, which Claude Code already supports via offset/limit) as much as for a repo-side one.

### Gaps
- No controlled study found that varies repository file size (holding code constant, e.g. the same code split vs unsplit) and measures agent success, tokens or edit failures.
- Could not verify the RULER "effective context length" numbers this session; not cited.
- Could not read the full SWE-agent ablation table (only extracts); the cost column in the extract looked garbled.

## 2. Countervailing evidence and published vendor guidance

### Takeaway
There is no measured evidence that splitting hurts agents either; the counterarguments (more files to discover, more cross-file hops, worse locality, shallow wrapper functions) are reasoned, not measured. Vendor guidance from Anthropic emphasises navigation aids (CLAUDE.md layering, codebase maps, scoping) rather than line limits; specific thresholds (200, 300, 500 lines) come from blogs and skills, not from Anthropic, OpenAI or Factory.

### Cited Findings
- Anthropic's "How Claude Code works in large codebases" focuses on layered CLAUDE.md files, starting Claude in a subdirectory, codebase maps and ignoring generated code; the line thresholds circulating with it (500 lines "hard for Claude to reason about", root CLAUDE.md under 100 lines) come from third-party guides, not the Anthropic article. One guide notes the limit you hit is total tokens loaded, not line count. — [claude.com article](https://claude.com/resources/articles/how-claude-code-works-in-large-codebases-best-practices-and-where-to-start); [mirror](https://github.com/RobGruhl/anthropic-docs-mirror/blob/main/claude-blog/how-claude-code-works-in-large-codebases-best-practices-and-where-to-start.md); [claudefa.st playbook](https://claudefa.st/blog/guide/development/large-codebase-playbook)
- Practitioner guides recommend splitting by responsibility and only via behaviour-preserving moves; a public Claude Code skill uses "~250 plan a split, ~300 do it" and exempts long test files. — [developertoolkit.ai](https://developertoolkit.ai/en/shared-workflows/context-management/file-organization/); [split-large-file skill](https://skills.lc/lpendrake/tabletop-timeline/lpendrake-tabletop-timeline-claude-skills-split-large-file-skill-md)
- MirrorCode (2026) observed AI-generated codebases were often monolithic (most code in one file) where human ones were split; it did not test whether this hurt. — [arXiv 2606.30182](https://arxiv.org/pdf/2606.30182)
- Hub files touched by most features are where parallel agents collide (merge conflicts), an argument for splitting hubs rather than all large files. — [spy4x/seed #1302](https://github.com/spy4x/seed/issues/1302)
- A 2026 guide calls Clean Code's 2-4 line function ideal contested because aggressive splitting creates shallow functions that force readers to jump between files; a practitioner: forcing code into arbitrary size limits "will make the code worse, not better". — [Scrimba](https://scrimba.com/articles/clean-code-principles-for-beginners-2026/); [Rule of 30](http://swreflections.blogspot.com/2012/12/rule-of-30-when-is-method-class-or.html)
- Factory.ai's Agent Readiness scores repositories on eight pillars and five levels (linters, tests, docs, dev environment, observability and the like) via `/readiness-report`; sample scores: CockroachDB and Temporal Level 4 (74%). From the search extracts, no criterion is a file- or function-size limit, and no published data was found correlating the score with agent success. — [Factory agent readiness](https://factory.ai/news/agent-readiness); [docs](https://docs.factory.ai/agent-readiness/overview); [measuring agent readiness](https://factory.ai/articles/measuring-agent-readiness)

### Inferences
- The strongest agent-specific argument against over-splitting: every extra file is another Glob/Grep/Read round trip, and an agent that reads only the file it greps into can miss behaviour defined elsewhere. That cost is invisible if you only count tokens per file.
- A splitting rule enforced by agents produces splits by agents: without a "split by responsibility" constraint, expect `utils_2.py`-style mechanical splits that increase navigation without improving cohesion. fact's current `refactor` skill's "types, constants, helpers, main logic" sections risk exactly that.

### Gaps
- Could not find OpenAI Codex / AGENTS.md or Cursor guidance that names a file-size number (searched indirectly; nothing surfaced). Sourcegraph guidance not found.
- No measured counter-evidence (split hurt agents) was found; absence of evidence, not evidence of absence.

## 3. Function length and LLM code quality

### Takeaway
The best evidence links "code health" (a composite of smells incl. long functions, deep nesting, complexity) to LLM refactoring correctness for mid-sized models, but the effect vanished for agentic Claude Code in the same study, and the main sources are vendor-affiliated. One 2026 preprint finds cyclomatic complexity predicts LLM success no better than length once length is controlled, i.e. length itself carries the signal.

### Cited Findings
- CodeScene + Lund (arXiv 2601.02200, Jan 2026): 5,000 Python files; LLM refactorings break behaviour significantly less on Healthy code (CodeHealth >= 9), 15-30% risk reduction; CodeHealth predicted correctness better than perplexity or SLOC; results "less clear for Sonnet" and the agentic Claude configuration was "uniformly conservative" with no significant difference. — [arXiv 2601.02200](https://arxiv.org/html/2601.02200v1)
- CodeScene whitepaper: across 100,000+ JS/TS code smells, AI tools produced functionally correct refactorings in 37% of cases. Vendor source. — [Refactoring vs Refuctoring](https://codescene.com/hubfs/whitepapers/Refactoring-vs-Refuctoring-Advancing-the-state-of-AI-automated-code-improvements.pdf)
- CodeScene blog: "Healthy code needs 22 to 35% fewer tokens for agentic code review", a pre-registered study of 465 agent-authored PRs; an earlier post (Qwen3 in gptme) found less healthy code consumed more tokens. Other CodeScene pages cite 35-60% for the same idea, inconsistent. Vendor marketing; full method not read. — [CodeScene blog](https://codescene.com/blog/does-code-quality-affect-ai-token-costs); [unhealthy code is burning tokens](https://codescene.com/blog/unhealthy-code-is-burning-your-token-usage-heres-the-data)
- InfoQ (2026) agentic refactoring case study: 300k-line C codebase, three weeks, about $4,000 tokens measured; the 70% defect and 45% token-waste figures were extrapolated, not measured. — [InfoQ](https://infoq.com/news/2026/09/agentic-refactoring-case-study)
- Xie et al. (2026, "Rethinking Code Complexity Through the Lens of LLMs"): common complexity metrics show no reliable association with LLM performance after controlling for code length; they propose LM-CC. — [arXiv 2602.07882](https://arxiv.org/html/2602.07882v1)
- Dou et al. (2024): LLMs struggle more on complex problems and produce shorter code than references; about task difficulty, not function length in an existing codebase. — [arXiv 2407.06153](https://arxiv.org/html/2407.06153v2)

### Inferences
- "Healthy code helps agents" has some support; "a 50-line function cap helps agents" has none directly. Function length is one input to CodeHealth, not tested in isolation.
- The null result for agentic Claude Code in 2601.02200 is the closest data point to fact's setup and is a reason not to assume the effect.

### Gaps
- No study isolating function length (same logic, long vs extracted) on agent edit success was found.

## 4. Origin of the 50-line function rule

### Takeaway
The numbers are conventions: Clean Code argues for functions "hardly ever 20 lines" (ideal 2-4); pylint's default is 50 statements (not lines); the 40-line Google figure could not be confirmed this session. Classic human defect studies found size dominates: El Emam et al. (2001) showed OO metrics lost their association with faults once class size was controlled. None of it was derived for LLMs.

### Cited Findings
- Clean Code: functions should rarely reach 20 lines, ideal 2-4; Martin: "a very few will be >20 lines". — [Coderanch thread](https://coderanch.com/t/131158/engineering/Clean-Code-LOC-method); [HN discussion](https://news.ycombinator.com/item?id=37519434)
- pylint R0915 too-many-statements default 50 (statements, not lines). — [pylint options](https://pylint.pycqa.org/en/latest/user_guide/configuration/all-options.html)
- El Emam et al., IEEE TSE 27(7), 2001: after controlling for class size, none of the studied OO metrics remained associated with fault-proneness; contested (later work: mediation, single project). — [ResearchGate](https://www.researchgate.net/publication/3188171_The_Confounding_Effect_of_Class_Size_on_the_Validity_of_Object-Oriented_Metrics); [It Will Never Work in Theory](https://neverworkintheory.org/2011/07/07/the-confounding-effect-of-class-size-on-the-validity-of-object-oriented-metrics.html)

### Inferences
- Size predicting defects (human studies) is consistent with "bigger units are where things go wrong" but does not say splitting them reduces defects; total code is unchanged.

### Gaps
- Google style guide's "about 40 lines" guidance not confirmed this session (from memory: Google C++ style guide "Write Short Functions", consider splitting past about 40 lines, explicitly not a hard limit); verify before citing.

## 5. How to measure whether a structural rule helps agents

### Takeaway
No published method or tool measures this directly; Factory's readiness score and CodeScene's CodeHealth are proxies without public outcome validation for Claude Code. fact already records most of what is needed (per-step tokens and cost, transcripts with every tool call, outcomes, review rounds, CI fix loops, experiments assigned per run), so the rule can be tested: observationally first, then with a controlled split experiment.

### Cited Findings
- The SWE-agent ablation is the template: hold model and tasks fixed, vary one interface property, compare resolve rate and cost. — [SWE-agent](https://arxiv.org/html/2405.15793v1)
- Factory Agent Readiness reports a per-criterion pass/fail with rationale and an org average; no outcome correlation published (in extracts seen). — [docs](https://docs.factory.ai/agent-readiness/overview)
- CodeScene's 465-PR token study shows the observational design (code health of touched files vs tokens per PR), pre-registered. — [CodeScene blog](https://codescene.com/blog/does-code-quality-affect-ai-token-costs)
- LongCodeBench notes performance at long contexts cannot be predicted from short ones: measure in your own regime. — [LongCodeBench](https://arxiv.org/html/2505.07897v3)

### Inferences (proposed design for fact)
Metrics per run, from transcripts and step rows (fact stores both; `AGENTS.md`: tokens and cost from the harness, transcripts in the artifact store, `runs.experiments`):
- Navigation: Read calls, Grep/Glob calls, partial reads (offset/limit), distinct files read, bytes/tokens of tool results, Read-to-Edit ratio.
- Edit friction: Edit failures (non-unique or not-found `old_string`), re-reads after a failed edit, "file not read" refusals.
- Outcome: run outcome, Checks fix attempts, CI fix attempts, review rounds (`review_reply` sessions), `needs_human` rate, merged-or-not, rework (a later PR touching the same lines within 14 or 30 days), cost and wall time per merged change.
- Exposure: for each run, the size (lines and bytes) and longest function of every file read and every file edited, at the run's base SHA.

Step 1, observational (cheap, now): regress per-run outcomes on max/mean size of edited files, controlling for task work type, complexity label, diff size and number of files changed (the big confounder: big files are core files that get hard tasks). Look for a threshold effect: plot Edit failure rate and tokens-per-edited-file against file size buckets (<200, 200-300, 300-500, 500-1000, 1000-2000, >2000 lines). If the curve is flat below 1000 lines, the 300 rule is not buying anything for agents.

Step 2, controlled replay (the decisive one): pick N (20-40) past merged tasks touching large files. For each, create two base commits: the original, and one where the touched large files were split by a behaviour-preserving refactor (mechanical, tests pass). Replay the task on both with the same model and prompt, several seeds each (agent runs are noisy; SWE-agent's few-point differences were single runs). Compare resolve rate (tests/hidden tests from the merged PR), tokens, tool calls, edit failures. Paired design removes task difficulty as a confounder.

Step 3, live A/B is weak here: fact's experiments assign variants per run, but file structure is a property of the repository, not the run, so a per-run variant can only vary agent instructions (e.g. "split files over 300 lines" in the prompt vs not), which tests the rule's effect on the code agents produce, not on how agents read. Outcomes then are the next tasks' metrics on that code, which needs months. Better: before/after on hotspots (interrupted time series): refactor one hotspot, compare metrics for tasks touching it before vs after, with untouched hotspots as controls (difference in differences).

Decision rule suggestion: keep a hard limit only where the data show a knee (likely around Read's 2000-line window or where Edit failures rise); make 300/50 advisory guidelines for cohesion, and measure tokens (bytes) instead of lines for always-loaded files such as `AGENTS.md`.

### Gaps
- No existing open tool computes "agent experience" metrics from Claude Code transcripts; would need a small script over fact's stored transcripts.
- The required sample size for Step 2 is unknown without a variance estimate; run a pilot of ~10 tasks x 3 seeds first.
