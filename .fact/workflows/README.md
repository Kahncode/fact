# Workflows

This project's workflow code (`*.py`), each with its settings beside it (`<name>.yaml`). It is also the `stock` base
that projects extend. How the pieces work is in `docs/as-built/workflows.md`, and the SDK's design in
`docs/spec/workflow-sdk.md`.

## Rules of the files

- A workflow subclasses `Workflow`, is marked `@workflow("<name>")` and implements only `async def steps(self)`. It
  declares its stages once, as class attributes whose names are their ids.
- `steps()` returns None when the run succeeded, or a `RunResult` to end it `needs_human`, `failed` or `stopped`. The
  framework runs everything around it.
- Import only `fact.sdk`, and other `.fact` modules relatively.
- Temporal replays workflow code: no I/O, clock, randomness or settings read in it.
- Files starting with `_` are skipped: they are helpers a workflow imports, such as `_harnesses.py`, the harnesses and
  models all three run on, and `_classifier.py`, the script of `standard.py`'s classifier. A file that fails to import
  stops the whole version from loading.
- `<name>.yaml` sets, by stage id, the `prompt` (`../prompts/<name>.md`, over the one the code names) and `max_fixes`. A
  `Checks` step's id there is its attribute's name, its `prompt` that of its fix sessions and its `max_fixes` their
  limit. The limit of CI fixes is `max_fixes` of `wait_for_ci`.
- An agent step's harness and model are in the code only: the call's `harness=` (`await
  self.implement(harness=codex(model="gpt-6.2-sol"))`, for that call's sessions alone), else the step's `harness=`, else
  the class's `harness`, else Claude Code on sonnet. Each may be a chooser: `first_usable([...])`, the first of a list
  the session's machine can use, which also sends the run only to a pool that has one of them, or an async function
  asking the session's machine what it has (`run.can_use_harness`, `run.has_secret`). No harness's secret is required
  for the version to load: a session whose secret the runner lacks pauses the pool.
- A base's files may read an experiment (`self.experiment`): a project extending it that does not declare the experiment
  gets None, and no exposure is recorded.
- Which workflow a task runs is the route hook's code (`../hooks/route.py`), never a setting.
- A change that needs a newer fact raises the `fact` range in `../project.yaml`, so an older worker refuses it and keeps
  the previous version.

Check with `uv run python -m fact.sdk.check .fact`, as CI does. The workflow tests are in `worker/tests/`;
`test_standard_workflow.py` replays a fresh green run, which fails when the workflow is not deterministic.

A change merged to `main` loads in the running workers within about 30 seconds, without a restart. Runs going keep the
version they started with (`docs/as-built/workflow-versions.md`).

## The workflows

- `standard.py`, `standard.yaml`: from a task to its merged PR. The route hook sends every task here. The checks get 3
  fixes and CI 2. It reads the `coder` experiment of `../project.yaml` once per chain: its `codex_sol` and `codex_astra`
  (Codex on the model their payload names, `gpt-6.2-sol` and `gpt-6.3-astra`) and `pi` (Pi on OpenRouter's coding
  router, `openrouter/auto-code`) variants run implement, the checks' fixes, address and `ship`'s sessions (CI fixes,
  the change described again, classify, review replies, conflict resolves) on that harness, in `rework` too, while
  review and learn stay on the workflow's harness: Claude Code on Opus when the machine can use it, else Codex on Astra
  (`gpt-6.3-astra`). All three are at probability 0: a run gets one only when a person forces it, and the default, like
  a project extending `stock` without declaring `coder`, runs every step on the workflow's. A run without a `coder`
  variant reads one more experiment, by the provider that writes its code and its complexity: on Claude Code
  `sonnet_coder` when trivial or standard (`sonnet` at 0.5) and `sonnet_coder_complex` when complex (at 0, for Compare),
  on Codex `sol_coder` and `sol_coder_complex` (`sol`, `gpt-6.2-sol`, at the same probabilities). The variant runs
  implement, the checks' fixes and address, in `rework` too, and leaves review, learn and all of `ship` on the
  workflow's harness. It is read as each session starts, so a run that moves to a pool of the other provider goes on
  with that one's. Once CI is green `ship`'s `redescribe` session describes the change again from its final diff, and a
  criterion it finds unmet waits for a person. `ship`'s classifier asks an OpenRouter decision model
  (`CLASSIFIER_MODEL`, the key `OPENROUTER_API_KEY`) the classify session's questions, only to compare them in the PR.
  What it does, step by step: `docs/as-built/standard-workflow.md`.
- `chat.py`, `chat.yaml`: the project's chats, named by `workflows.chat` in `../project.yaml`, never by the route hook.
  One interactive session on a light workspace, whatever it was opened on (a run's gate and a comparison's, an
  experiment's or a benchmark task's results included), which may end in an answer (a held task's or a gate's), an
  ending of the results, a plan, a change of `.fact/` as a PR, or a plan and that PR in one commit
  (`docs/as-built/planning.md`). Its turns may change the planning paths and the home's `.fact/` alone, and `fact-check`
  runs after each that changed `.fact/`. Its composer offers Opus, Sonnet, and on Codex Astra (`gpt-6.3-astra`) and Sol
  (`gpt-6.2-sol`) (`choices`). A new chat starts on the first a runner pool can run: Opus, or Astra in a project with
  Codex alone. Those no pool can run are shown off.
- `report.py`, `report.yaml`: planning's unattended counterpart, for a scheduled task that reports instead of building.
  The schedule names it (`workflow: report`). It runs on Opus, else Astra.

`report` runs one read-only session that cannot ask a person; a blocked agent ends the run `needs_human`. Its summary is
the report. The tasks it proposes are filed at once as `fact:planned`, and the run sends one notification: the summary,
a link to each task, and a chat to plan them. One that found nothing says so.

It files nothing as ready and edits or closes no existing task, and a filed task may only name another one of the same
report as its parent or dependency. The code enforces this whatever the agent answers, since an injected agent must not
touch tasks it did not file.

A report with no finding ends `succeeded`, so a clean report never holds its scheduled task.
