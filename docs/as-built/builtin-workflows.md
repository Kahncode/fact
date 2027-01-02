# Built-in workflows

fact's built-in workflows are the ones every project has, whatever its `.fact/` says: today `analyze` alone (an
experiment's analysis, a comparison's report). Their code and prompts ship in `builtin/.fact/`, so they change only with
a new fact version. The design is in [experiments](../spec/experiments.md). No chat is one: every chat runs the
project's own [`chat` workflow](planning.md), [AI edit](fact-chats.md#ai-edit) and those [on a gate and on
results](gate-and-results-chats.md) included. Nor is onboarding: fact runs nothing for a project before it has a runner
([onboarding](onboarding.md)).

## Serving

`builtin/.fact/` is loaded once per worker generation, from the worker's checkout or the factory's commit
(`fact.worker.builtin_loader.load_builtin`): its config version is the git tree hash of `builtin/.fact`, its build id
`<factory SHA, 12 characters>+<tree hash>`. `python -m fact.sdk.check builtin/.fact` checks it in CI; it has no route
hook, since every task it runs names its workflow.

Every runner serves it for each project it serves whose `.fact/project.yaml` reads
(`fact.worker.builtin_versions.BuiltinVersions`), in that project's namespace (`fact-<project>`), as a worker deployment
of its own: queue and deployment `builtin-<project>`. Once served they stay served until the project leaves the runner,
whether a later version of its `.fact/` is refused or its `project.yaml` stops reading. A `.fact/` change never moves
them: their version moves only with the worker's.

Their workspace activities run on every pool of the project's that the runner serves, each pool's workers apart. Why: a
run may be given a slot on any of them, and one a changed `pools` list no longer names keeps its workers while open runs
are on it.

Their workflow worker also serves `fire_schedule`, which a scheduled task's Temporal Schedule starts and which has no
run ([internal tasks](internal-tasks.md#firing)).

A worker generation records each project it serves them for (`Generation.builtins`), and `Generation.versions()` lists
their versions beside the projects' own. An older generation therefore keeps running while an analysis runs on it, and a
restart serves them again whatever became of the project's `.fact/` ([upgrades](upgrades.md#when-a-generation-stops)).

Why their own deployment: a project's workflows and the built-ins change at different times, a pinned run of each
finishes on its own build, and a refused `.fact/` must never stop an analysis.

## Whose run it is

A built-in run is a run of the project it works on, like any other: in its namespace, on its pools, at its cost, in its
Runs and Insights, reached by its people and its pools' tokens alone. `runs.built_in` records that its workflow is built
in, and the run reads its prompts from the worker's copy of `builtin/.fact/prompts/` (`factory_prompts`), never from the
workspace.

They use a light workspace: the project's home alone, from its registered row, as its `.fact/` may be refused; no setup
command, nothing of the repository executed. Why: [Project code never runs in the
factory](../adr/2026-12-04-project-code-never-runs-in-the-factory.md). The analysis agents only read.

The analysis runs on Claude Code alone.

A built-in run is never scored, in an experiment or benchmarked: a scorer's waiting runs leave it out
(`fact.api.scorer_waits`), it is assigned no experiment and records no exposure (409), and its task cannot be copied as
a benchmark task (422).

## fact's tools in the sandbox

The sandbox of a chat that changes `.fact/` runs `fact-check` of the worker's own fact version, which the runner
installed ahead. Its `Script` steps name the command alone (`run=["fact-check", ".fact"]`). The `script_step` activity
resolves a command of `fact.core.fact_check.FACT_TOOLS` to the copy the runner installed (`fact.worker.fact_tools`,
`Runner.fact_tool`):

- A `docker` runner keeps it beside `fact-harness` in the read-only harness volume of the factory SHA
  (`fact.worker.runners.sandbox_harness`), which installs `fact-sdk` there too.
- A `local` runner takes it from the worker's own environment: the runner's version venv, or a checkout's.

Nothing is fetched during a turn, and the check reports the worker's version, the one `$sdk_api` names. When the runner
has no copy, the step fails at once and names how to install it.

Why not `uvx` from fact's `main`: every turn would fetch `main` and the first would build it, measured at 7 to 20 s a
turn, and the check would run against `main` rather than the factory's version.

A prompt naming `$sdk_api` gets fact's SDK snapshot (`sdk/api-snapshot.json`): the public names and signatures of
`fact.sdk`, the schemas of `.fact/project.yaml` and of a schedule file, the step and harness protocols, and the sandbox
contract.

The authoring rules, what fact requires of a `.fact/`, are one text per domain,
`builtin/.fact/prompts/shared/authoring_config.md`, `authoring_sandboxes.md` and `authoring_workflows.md`. The docs for
agents publish all three, which the stock `chat` reads as files (`fact_docs`)
([`core/README.md`](../../core/README.md)), so after changing one run `uv run python scripts/agent_docs.py`.

## Analysis

Each experiment has one analysis task of its project, `fact:<project>/analyze-<experiment>`, made at its first analysis,
never ready and hidden from the Tasks list. Each comparison has one too, `fact:<project>/analyze-comparison.<id>`: no
experiment's name holds a `.`, so the two never meet (`fact.core.tasks.analysis_keys`).

Its run gives one read-only session the experiment's numbers and sampled transcripts, and records the answer as the
run's `report` output. The task's key says which it is: an experiment is read by `read_experiment` and analysed on the
prompt `analyze`, a comparison by `read_comparison` on `analyze_comparison`. Once the report is recorded, the workflow
sends one [`step_notice`](workflows.md#notifications), whoever started it: what the report recommends in its title, the
report's summary as its body. What the agent reads, and what starts an analysis, are in [experiments and
benchmarks](experiments-and-benchmarks.md).
