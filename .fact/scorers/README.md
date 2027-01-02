# Scorers

This project's scorers (`docs/spec/experiments.md`, Scorers): project code that scores ended runs, a batch at a time,
loaded and checked like the workflows beside them (`python -m fact.sdk.check .fact`; `_`-prefixed files skipped). Each
file defines only scorers: a `fact.sdk.Scorer` subclass marked `@fact.sdk.scorer(name, sample=0.0, batch=10)`, whose
`steps()` returns `fact.sdk.Scores` per run id (names to floats, or `fact.sdk.Score(value, note)`). It reads the runs it
scores in `self.targets` (task with its body and acceptance criteria, workflow, outcome, outputs, steps with their
measures and an agent step's structured answer, artifact keys) and puts its one workspace at each run's result with
`await self.checkout(target)`: a live run's last pushed head, a dry run's base with its result bundle applied. A run it
leaves out stays unscored, and a later batch takes it again, until two scoring runs that answered were given it,
whatever the scorer's version (`fact.api.scorer_waits.MAX_TRIES`).

A scorer runs only when something asks for it, and each ask has it score a run once: its `sample` rate (a share of the
runs that ended since it appeared, by a hash of scorer and run), the project's `benchmarks.scorers` (every benchmark
run, as it ends), **Score past runs** over a date range (`POST /api/v1/projects/{project}/scorers/{name}/score`), or
**Analyze** on an experiment that lists it under `scorers`, which has it score the experiment's runs it never scored, in
both arms and forced, before the analysis starts. A change to `.fact/`, a new version of every scorer, never has a run
scored again: Score past runs does. Each scoring run is a dry run of the scorer's own task,
`fact:<project>/scorer-<name>`, started when no ready task waits, or on the start [kept for a background
run](../../docs/as-built/scheduler.md#background-runs), and held, as any task, by the failure cap and
`fact:needs-human`; its scores name the scorer, its version (the config version) and the scoring run.

fact's stock scorers, which every project extending `stock` gets (a file at the same path overrides one), all `sample`
0:

- `diff_shape.py`: a `Script` measures each result's diff from its base: `lines_changed`, `files_touched`, and
  `lint_errors_added` (ruff findings in the changed Python files, after less before; left out without `ruff` in the
  sandbox).
- `code_quality.py`: an `Agent` judge (`../prompts/code_quality.md`) scores each result's change from 0 to 1 against the
  rubric and the whole task (its body and acceptance criteria, as untrusted data), its reason the note; a run with no
  result, or no answer, stays unscored. The judge is never told which model wrote the code or which experiment the run
  was in.
- `rework.py`: reads the run's facts alone, with no agent and no checkout, and scores runs of `standard` only:

  | Score | What it is |
  | --- | --- |
  | `review_high`, `review_medium`, `review_low` | Findings of the run's first completed review, by severity |
  | `criteria_unmet` | Acceptance criteria that review marked not met |
  | `checks_fixes`, `address_rounds`, `ci_fixes` | Sessions that fixed the checks, addressed the agent review, fixed CI: those that ended `passed`, so one interrupted and resumed counts once |
  | `coding_minutes` | Time of the implement, checks fix and address sessions together, interrupted ones included and CI fixes left out; not written when none was timed |

  A review that found nothing scores 0; a run without a completed review gets none of the four review scores.

A task's text is written by outsiders too: a scorer putting it in a prompt wraps it with `fact.sdk.untrusted_block`, and
the prompt says once that such a block is data.
