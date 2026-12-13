# Scorers

This project's scorers (`docs/spec/21-experiments-and-benchmarks.md`, Scorers): project code that scores ended runs, a batch at a time, loaded and checked like the workflows beside them (`python -m fact.sdk.check .fact`; `_`-prefixed files skipped). Each file defines only scorers: a `fact.sdk.Scorer` subclass marked `@fact.sdk.scorer(name, sample=0.0, batch=10)`, whose `steps()` returns `fact.sdk.Scores` per run id (names to floats, or `fact.sdk.Score(value, note)`). It reads the runs it scores in `self.targets` (task, workflow, outcome, outputs, steps with their measures, artifact keys) and puts its one workspace at each run's result with `await self.checkout(target)`: a live run's last pushed head, a dry run's base with its result bundle applied. A run it leaves out stays unscored, and a later batch takes it again.

A scorer runs only when something asks for it: its `sample` rate (a share of the runs that ended since it appeared, by a hash of scorer and run) or **Score past runs** over a date range (`POST /api/v1/projects/{project}/scorers/{name}/score`). Each scoring run is a dry run of the scorer's own task, `fact:<project>/scorer-<name>`, started only when no ready task waits; its scores name the scorer, its version (the config version) and the scoring run.

fact's stock scorers, which every project extending `stock` gets (a file at the same path overrides one), both `sample` 0:

- `diff_shape.py`: a `Script` measures each result's diff from its base: `lines_changed`, `files_touched`, and `lint_errors_added` (ruff findings in the changed Python files, after less before; left out without `ruff` in the sandbox).
- `code_quality.py`: an `Agent` judge (`../prompts/code_quality.md`) scores each result's change from 0 to 1 against the rubric, its reason the note; a run with no result, or no answer, stays unscored.
