# fact.sdk

The step library and workflow base class that project workflows import (`from fact.sdk import ...`), `fact.sdk.check`, which checks a project's `.fact/` folder, and `fact.sdk.markdown_check`, which checks the line
and file sizes of a repository's Markdown.

How it works:

- [workflows.md](../docs/as-built/workflows.md): stages, step types, retries, project hooks, the check, the SDK snapshot.
- [run-lifecycle.md](../docs/as-built/run-lifecycle.md): what the framework does around `steps()`.
- [agent-sessions.md](../docs/as-built/agent-sessions.md): harness values, prompts, outcomes, resumes, asking a person.
- [interactive-sessions.md](../docs/as-built/interactive-sessions.md), [planning.md](../docs/as-built/planning.md), [change-sets.md](../docs/as-built/change-sets.md), [experiments-and-benchmarks.md](../docs/as-built/experiments-and-benchmarks.md): the larger step types.

The design is [docs/spec/workflow-sdk.md](../docs/spec/workflow-sdk.md) and [docs/spec/standard-workflow.md](../docs/spec/standard-workflow.md).

## Working on it

```bash
uv run pytest sdk/tests
uv run python -m fact.sdk.check .fact
uv run python scripts/sdk_snapshot.py
```

- A workflow's behaviour is tested in `worker/tests`, which runs fact's own workflows against fake activities.
- A change to a public name, its signature, `project.yaml`'s or a schedule file's schema, the step protocol, the harness protocol or the sandbox contract (`fact.core.sandbox_contract`: the build arguments a project's Dockerfile gets and what its image must have) changes `api-snapshot.json`. Move fact's version in the root `pyproject.toml`, then run `scripts/sdk_snapshot.py`. Before 1.0, a breaking change moves the minor, any other the patch; for the sandbox contract a requirement added or a build argument removed is breaking.
- The docs for agents (`core/README.md`, The docs for agents) publish every public name's signature and docstring at this version: after changing either, run `uv run python scripts/agent_docs.py`, whose `--check` fails in CI until then. A person's own agent runs `fact-check` with nothing installed, `uvx --python 3.15 --from "fact-sdk @ git+https://github.com/Kahncode/fact@<commit>#subdirectory=sdk" fact-check .fact` (`fact.core.fact_check.check_line`).
- A step's call is typed by its `run_on` (`Step.__get__`): give a new step type's `run_on` precise parameters and a precise return, never `Any` or `**kwargs`, since `fact-check` refuses a project's workflow by them. The package ships `py.typed`.
- ty is a dependency at an exact version, the one `uv run ty check` uses on fact's own code. Moving it can refuse a project's workflows: run `fact-check` on `.fact/`, `builtin/.fact/` and the examples, and read `RULES` in `check_types.py` against the new version's rules.
- `fact-check` is this package's console script.
- `fact-markdown` (`markdown_check.py`, with `markdown_lines.py` and `markdown_fix.py`) is the other: it fails on
  Markdown over [the limits](../docs/spec/standard-workflow.md#markdown-limits), `--fix` breaks long prose lines, and
  `.github/actions/markdown` runs it in a project's CI. fact runs it on no project by itself.

## Rules for changing `fact.sdk`

- Workflow code is deterministic: no I/O, no clock, no randomness, no settings. Everything else is an activity.
- Schedule an activity only through `call_activity`, which applies its `ActivitySpec`. A step may ask for its own maximum duration and nothing else.
- Call activities by name. `fact.sdk` never imports `fact.worker`, `fact.api` or `fact.harness`.
- Keep no state in process memory. A test refuses an in-process lock or a mutable registry in `sdk/src` (`worker/tests/test_in_process_state.py`); an exception goes in its `ALLOWED` list with why losing it changes only speed.
- A run's state lives on `Run`, and behaviour goes in a component of it. `FactWorkflow` stays without an `__init__`.
- Handler names for people (`answer_gate`, `send_message`, `status`, `instruct`) and their models live in `fact.core.gates`. Clients call them by name and never import `fact.sdk`.
- A run tells the task's source what it does only through `TaskStatusSteps.report`. Never call a `TaskSource` write-back from elsewhere in a run.
- Text that comes from a log or a check goes into a session's context through `untrusted_block`.
- The agent never holds a tracker write token. `converse` and `redescribe` sessions are read-only, enforced by the path limit (`fact.sdk.read_only`).
- An agent can express a follow-up only as an idea: no status, no labels.
- Only maintainers' reviews and comments count.
- fact never pushes a default branch, never force-pushes, never approves a deployment, never queues its own merges and never resolves a review thread.

## Rules for `.fact/workflows/`

These hold for fact's own workflows and for every project's.

- Write only `async def steps(self)`, never `@workflow.run`.
- Import only `fact.sdk`, and the project's own `.fact` modules relatively (`from ..workflows.standard import Standard`).
- Declare each stage once, as a class attribute. Its id is the attribute's name; never write it a second time.
- Give each stage a `description`: one sentence, in the present, saying what the step does and, when it does not always run, when it does. `Checks` and `ChangeSet` describe their own stages; `descriptions={"<stage id>": "..."}` replaces a text. A stage the framework gains needs one too.
- Declare the stages in the order a run goes through them: that order is the run graph's main path. An `Agent` with `then=` is an alternative path off the stage declared before it, and a library step declares its own inner shape (`entries()`). A project writes no graph.
- How a stage shows is declared, never known by its id: `folded=True` for a step in no view, `hidden_until_started=True` for one that shows only once it ran. A stage the framework gains declares it the same way.
- Never catch `FailureError` or `ActivityError`, never pass a workspace, never call `limit_text`: the framework does all three. Stop needs no handling either.
- Set a harness or a model in code only (`claude_code(model=...)`), never in a workflow file or `project.yaml`.
- A session stopped at its step's time or turn limit is committed and resumed by the framework, at most `max_continuations` times (`step_defaults.agent`, 3) and only while it changes the workspace. It ends `stopped_by_monitor` past that, as a shell step does at its limit. Never write a loop for it.
- A step that resumes its session (`Interactive`, or an `Agent` that asks) needs a harness that declares `resume`.
- A `Script` with an effect outside its sandbox declares `external=True` and how it runs dry (`dry=`).
- A project has exactly one `@route` function, in `hooks/route.py`, its own or its base's. There is no fallback workflow. A hook is a pure function.
- Read an experiment only with `await self.experiment(name)`, where the code branches. A base may read one: a project that does not declare it gets None and records no exposure. No activity input or harness carries one: the workflow passes a step what the variant means, such as `await self.implement(harness=codex())`.
- A `harness=` may be a chooser (`run_machine.py`): `first_usable([...])`, which the worker reads without a run to say what the run needs of a pool, or an async function of the run, which states nothing and which an `Interactive` step refuses. It is called before each session, and asks the machine only there: `has_secret` and `can_use_harness` are refused while the run holds no workspace.
- A step's call may name its harness (`harness=`, keyword only, on `Agent`, `Checks` and `ChangeSet`), over the declared one, for every session that call starts; the next call starts from the declared one again. No harness's secret is required for a version to load.
- A machine not set up for its work is a `RunnerConfigurationError` (`runner_configuration.py`), never a failure: a session whose secret is missing or refused, a `Script` whose `env` names a missing one, or a workflow raising it or a subclass of its own. The pool is paused until a person resumes it, the run waits for the next pool that can take it, and what raised it runs again.
- Any other exception a workflow's code raises pauses the pool the same way and ends the run, naming its file and line (`workflow_errors.py`).

## Designing a workflow

- Do no unnecessary work and add no artificial waiting.
- React to events rather than polling, and keep poll intervals short where a poll is needed.
- Read state from its one source, such as a PR's state from GitHub, instead of copying or predicting it.
- Keep the graph simple: states that loop over the same steps, not special-case paths.
