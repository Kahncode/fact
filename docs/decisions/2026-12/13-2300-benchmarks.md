# Benchmark tasks, points and fills

**What:** A benchmark task is an internal task `fact:<project>/bench-<n>` whose mirror row holds the copied text, work type, complexity and labels, and whose `benchmark_tasks` row holds the base SHA per repository and `copied_from`. Benchmark runs are dry runs (trigger `benchmark`) that `start_next` starts as background runs after scoring runs. Each run is linked to its point (`benchmark_runs`). Points (`benchmark_points`) are keyed by task, config version, fact version and forced variant, and keep the `repetitions` they were made with. Fills (`benchmark_fills`) name the points whose missing runs they start. The project's current key (`benchmark_states`) is recorded from `POST .../route-holds/release`, which a runner calls each time it makes a version current. That call now also carries the worker's `fact_version`.

**Why:** Everything reuses what scorers already added: internal tasks, dry starts, background starts and `run_scores`. The route-holds release is the one call that already says "this version is now current", for both a config change and a new fact version (a new generation's runner makes its build current), so neither the worker nor Temporal needs new machinery.

**Choices:**
- A point counts a run only when the run's recorded config and fact versions match the point's key, or are not recorded yet. A run whose version moved while it waited belongs to no point, and the fill starts another.
- A point is full when its counted runs, the ones still going included, reach its `repetitions`. A failed run counts: its outcome is a measure.
- A fill ends once every point it names is full or no longer of the current key. A point left behind by a new key is never filled.
- The `drift` cron is read at each task sync pass (`drift_due`), as nothing ticks in the API: it fires once per cron time after the project's last drift (or after its key was first made current), and a drift fill makes a new point only beside a full one.
- Compare forces each variant of the experiment and its default (`default`), one point each. Other experiments are assigned by their hash as usual.
- A copy's base SHA is its first run's: a dry run's recorded base, a live run's PR head's merge base with the default branch (GitHub's compare), else the default branch's head. `base_sha` given with a copy overrides it per repository.
- Benchmark runs start with none of the task's pending instructions, and fact's own `fact:*` labels are not copied.
- The routes resolve a benchmark task's project from its key (`by_task`), so a key asked through another project's path is not found. Reads are signed in only, never anonymous on a public project.
