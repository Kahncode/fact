# The SDK reference

Every public name of `fact.sdk` at fact 0.27.8: the only names a workflow, a hook or a scorer may import from fact
(`from fact.sdk import Agent, Workflow, workflow`). A signature is the one fact's SDK snapshot records; a class lists
its public members. The schemas of `.fact/project.yaml` and of a scheduled task follow the names.

## `Agent`

```python
class Agent(label: str, *, prompt: str | None = None, answer: type[A] | None = None, required: bool = True, then: Step | None = None, pr_text: bool = True, ask: bool = True, writes: bool = True, paths: Sequence[str] | None = None, needs_change: bool = False, harness: Harness | None = None) -> None
```

An agent session on `.fact/prompts/<prompt>.md`.

The prompt is the workflow file's `prompt` for its stage, else `prompt`, else the stage's id.

Members:

- `asks`: `attribute: bool`
- `entries`: `def (self) -> list[ManifestStage]`. Return the manifest entries this declaration adds.
- `entry_id`: `property -> str`
- `id`: `property -> str`
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_resume`: `property -> bool`
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `parse`: `def (self, step: StepResult) -> AgentResult[A]`. Parse a passed step's answer; one that does not parse makes the step `failed_error`. A superseded one has none.
- `prompt`: `property -> str`
- `run_on`: `async def (self, run: Run, context: str = '', *, required: bool | None = None, harness: Harness | None = None) -> AgentResult[A]`. Run the step: one session, then `then` if it passed. `required` overrides the declaration's.
- `session`: `async def (self, run: Run, context: str = '', *, prompt: str | None = None, pr_text: bool | None = None, required: bool = True, supersede_on_base_merge: bool = False, hand_back: HandBack | None = None, harness: Harness | None = None) -> AgentResult[A]`. Run one session at this stage (with `prompt` instead of the step's, for a fix) and parse its answer.
- `shares_stages`: `attribute: bool`

## `AgentResult`

```python
class AgentResult(step: StepResult, answer: A | None = None, skipped: bool = False) -> None
```

An `Agent` step's result: its last session's step, and its answer parsed as the step's `answer` model.

Members:

- `answer`: `attribute: A | None`
- `outcome`: `property -> StepOutcome`
- `passed`: `property -> bool`
- `skipped`: `attribute: bool`
- `summary`: `property -> str`

## `ApplyResult`

```python
class ApplyResult(*, created: dict[str, str] = <factory>, edited: list[str] = <factory>, dropped_labels: dict[str, list[str]] = <factory>, superseded: str | None = None) -> None
```

What an Apply wrote: each proposed task's key by ref (created now or found from an earlier try), the keys edited.

`dropped_labels` are, by task key, the labels the proposal gave a task, or an edit removed, that fact did not write:
a `type:*` or `complexity:*` fact does not define, or one of fact's own (`fact:*`, `priority:*`), which only its
fields (`ready`, `idea`, `human`, `priority`) or the factory itself set.

Members:

- `dropped_text`: `def (self) -> str | None`. Say which labels were not written and why, for a person and the agent; None when none was dropped.

## `Assignment`

```python
class Assignment(*, variant: <class 'str'>, payload: dict[str, typing.Any] = {}) -> None
```

The variant of an experiment a run got, with its payload.

## `ChangeSet`

```python
class ChangeSet(label: str = 'Change set', *, ci_fix: Agent[Any] | CIFixSlot | None = None, max_ci_fixes: int = 2, on_green: OnGreen = 'merge', rework: Stage | None = None, max_base_syncs: int = 2, max_approved_syncs: int = 5, merge_method: MergeMethod = 'squash', auto_merge: bool = True, classify: ClassifyRules | None = None, describe: DescribeSlot | None = None, open: OpenSlot | None = None, merge: MergeSlot | None = None) -> None
```

The change set's whole path, from its PRs to the merge; its stages are the framework's.

Members:

- `asks`: `attribute: bool`
- `classify_on`: `def (self, run: Run) -> ClassifyRules`. Return the rules classify runs by: the step's `classify`, the project's `classify:` paths added to its own.
- `entries`: `def (self) -> list[ManifestStage]`. Return the change set's stages, the `ci_fix` agent's among them unless the workflow declares it itself.
- `entry_id`: `property -> str`
- `id`: `property -> str`
- `max_ci_fixes_on`: `def (self, run: Run) -> int`. Return the CI fix limit: the workflow file's `max_fixes` for stage `wait_for_ci`, else `max_ci_fixes`.
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `run_on`: `async def (self, run: Run, *, review: Review | None = None, criteria: Sequence[CriterionResult] | None = None, harness: Harness | None = None) -> RunOutput | None`. Open the change set and take it to its end; return its output.
- `shares_stages`: `attribute: bool`

## `ChangeSetFacts`

```python
class ChangeSetFacts(*, repo: <class 'fact.core.types.RepoCheckout'>, task: <class 'fact.core.types.Task'>, title: <class 'str'>, summary: <class 'str'>, check_results: list[fact.core.activity_inputs.CheckResult] = <factory>, criteria: list[fact.core.activity_inputs.CriterionResult] = <factory>, assumptions: list[str] = <factory>, spec_ambiguous: <class 'bool'> = False) -> None
```

What a PR description is written from: the run's data and what its agents answered (a `describe` input).

## `Checks`

```python
class Checks(checks: Sequence[Check] = (), *, fix: Agent[Any] | FixSlot | None = None, max_fixes: int = 3, fix_prompt: str = 'fix_checks', run: RunSlot | None = None, on_exhausted: ExhaustedSlot | None = None, script: Script[Any, Any] | None = None, needs_change: bool = True) -> None
```

Lint, test or any other `.fact/repo.yaml` check, each its own stage, looped with fix sessions at the `fix` stage.

Members:

- `asks`: `attribute: bool`
- `entries`: `def (self) -> list[ManifestStage]`. Return a stage per check and the framework's `fact_check`; a `Script`'s is the declaration's own.
- `entry_id`: `property -> str`
- `failed_stage`: `def (self, failures: Sequence[Failure]) -> str`. Return the stage of the first failure: its check's (`lint`, or `lint (repo)` with several repositories).
- `fix_prompt_on`: `def (self, run: Run) -> str`. Return the fix prompt: the workflow file's `prompt` for this stage, else the declaration's.
- `id`: `property -> str`
- `max_fixes_on`: `def (self, run: Run) -> int`. Return the fix limit: the workflow file's `max_fixes` for this stage, else the declaration's.
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `run_on`: `async def (self, run: Run, *, harness: Harness | None = None) -> list[CheckResult]`. Loop until every check passes, and return their results; a person who ends the loop ends the run.
- `shares_stages`: `attribute: bool`

## `ClassifyRules`

```python
class ClassifyRules(*, schema_paths: list[str] = <factory>, api_paths: list[str] = <factory>, always_review_paths: list[str] = <factory>, review_spec_ambiguous: <class 'bool'> = True, review_before_merge_paths: list[str] = <factory>) -> None
```

A `ChangeSet`'s classify rules.

Path globs (repository-relative, `**` spans folders) whose change raises a signal with no LLM, and whether an
ambiguous spec forces a review. A change to `review_before_merge_paths` is never merged before a person reviews
it, whatever the step's `on_green`.

## `ExperimentData`

```python
class ExperimentData(*, project: <class 'str'>, experiment: <class 'str'>, description: <class 'str'> = '', declared: <class 'bool'> = True, variants: dict[str, float] = <factory>, scorers: list[str] = <factory>, arms: list[fact.core.experiment_stats.ArmSummary] = <factory>, runs: list[fact.core.experiment_stats.ArmRun] = <factory>, transcripts: list[fact.core.experiment_stats.TranscriptSample] = <factory>) -> None
```

Everything an analysis reads: the experiment's declaration, its arms, its exposed runs and sampled transcripts.

## `ExperimentReport`

```python
class ExperimentReport(*, recommendation: typing.Literal['continue', 'ship', 'stop'], confidence: typing.Literal['directional', 'moderate', 'strong'], summary: typing.Annotated[str, MinLen(min_length=1)], report: typing.Annotated[str, MinLen(min_length=1)]) -> None
```

An analysis run's `report` output: what changed, how sure it is and what it recommends.

## `GateDecision`

An enum: `APPROVE` (`'approve'`), `REJECT` (`'reject'`)

Enum where members are also (and must be) strings

## `Harness`

```python
class Harness(*, command: typing.Annotated[tuple[str, ...], MinLen(min_length=1)], environment: dict[str, str | fact.core.harness_spec.Secret] = <factory>, arguments: tuple[str, ...] = (), model: str | None = None, tools: tuple[str, ...] = (), capabilities: frozenset[str] = frozenset(), label: str | None = None, icon: typing.Annotated[str | None, _PydanticGeneralMetadata(pattern='^[a-z][a-z0-9-]*$')] = None) -> None
```

One harness value: `command` (an argument list) run in the sandbox by the harness protocol, with `environment`.

`arguments` are added to the agent CLI's own, `model` is the model it asks for (None: its default), `tools` are the
only tools its sessions get (empty: every tool), and `capabilities` what it declares it can do (`resume`). `label`
and `icon` say how a chat's model picker shows it ("Claude Code", `claude`); None: its name, and a generic icon.

Members:

- `can`: `def (self, capability: str) -> bool`
- `name`: `property -> str`
- `same_harness`: `def (self, other: Harness) -> bool`. Whether `other` runs the same harness command, so it can resume this one's session (another model, maybe).
- `secret_names`: `def (self) -> list[str]`. Return the secrets its environment references, by name, sorted.
- `shown_as`: `property -> str`

## `Interactive`

```python
class Interactive(label: str, *, prompt: str | None = None, output: type[O] | None = None, writes: bool = True, harness: Harness | None = None, paths: Sequence[str] | None = None, check: Script[Any, Any] | None = None, commit_label: str = 'Commit plan', choices: Mapping[str, Harness] | None = None) -> None
```

A conversation between a person and an agent on `.fact/prompts/<prompt>.md`, until the person finishes it.

Each turn resumes the same session, so its harness (`harness`, else the workflow's) must declare `resume`.

`paths` limits what its turns may change, as `Agent(paths=...)` does: a turn that changed another path has its
clones restored to their heads at the turn's start and pushes nothing, and the person and the agent are told.
`check`, a `Script` the workflow declares as a stage too, runs after each turn (its checkpoint done): whether it
passed is on the session's status, and a commit is refused until the last one passed (instead of the agent saying
its plan is complete). `commit_label` names the commit to the person (`Commit plan`, AI edit's `Open PR`).

`choices` offers the person several harnesses by name, the first the default, instead of one `harness`
(`fact.sdk.interactive_choices`): each must declare `resume`, and only the default's secrets are required.

Members:

- `asks`: `attribute: bool`
- `entries`: `def (self) -> list[ManifestStage]`. Return the manifest entries this declaration adds.
- `entry_id`: `property -> str`
- `id`: `property -> str`
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_resume`: `attribute: bool`
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `prompt`: `property -> str`
- `run_on`: `async def (self, run: Run, context: str = '', *, apply: Apply[O] | None = None, commit: Commit[O] | None = None) -> O | None`. Converse until Finish (or `commit`, a planning session's); return the last output. Apply runs `apply`.
- `shares_stages`: `attribute: bool`

## `OnboardingChoices`

```python
class OnboardingChoices(*, task_source: typing.Literal['github', 'internal'] = 'github') -> None
```

New project's options, which `scaffold` writes where the home has no `.fact/project.yaml`.

One repository per project: the home holds its `.fact/`, its code and, with `github`, its tasks. New project's
request is refused a key it does not have; choices stored on a task are read with `stored`.

Members:

- `stored`: `classmethod (data: Mapping[str, Any] | None) -> OnboardingChoices`. Return the choices stored on an onboarding task, those it no longer has (`RETIRED_CHOICES`) ignored.
- `task_repository`: `def (self, home: str) -> str | None`. Return the repository whose issues are the project's tasks: the home's with `github`, else None.

## `PRDescription`

```python
class PRDescription(*, title: <class 'str'>, body: <class 'str'>) -> None
```

A PR's title and body, as the `describe` slot wrote them; the framework adds its footer to the body.

## `PendingGate`

```python
class PendingGate(human: HumanSteps, gate: OpenGate, step_id: str | None) -> None
```

A gate opened beside the run's other stages (`HumanSteps.open_beside`, `FactWorkflow.open_gate`).

Its answer is recorded as soon as it comes, so its step ends then, while the run goes on. `wait` returns the
answer, and when it has not come yet waits for it as `gate` does: the run `waiting`, its slot and workspace given
back (a long wait).

Members:

- `answered`: `property -> bool`
- `wait`: `async def (self) -> GateAnswer`. Return the gate's answer, waiting for it (a long wait, the run `waiting`) if it has not come yet.

## `Proposal`

```python
class Proposal(*, create: list[fact.core.proposal.ProposedTask] = <factory>, edit: list[fact.core.proposal.TaskEdit] = <factory>, subject: fact.core.proposal.SubjectFate | None = None, commit_title: typing.Annotated[str | None, MaxLen(max_length=256), _PydanticGeneralMetadata(pattern='^\\S[^\\r\\n]*$')] = None, decisions: list[typing.Annotated[str, FieldInfo(annotation=NoneType, required=True, metadata=[MaxLen(max_length=500), _PydanticGeneralMetadata(pattern='^\\S[^\\r\\n]*$')])]] = <factory>) -> None
```

The tasks to create and the edits to existing ones; every ref it names is one of its tasks, with no cycle.

Members:

- `ordered`: `def (self) -> list[ProposedTask]`. Return the tasks to create, each after its parent and dependencies of the proposal, else in list order.

## `ProposedAnswer`

```python
class ProposedAnswer(*, decision: <enum 'GateDecision'>, instructions: typing.Annotated[str, MaxLen(max_length=4000)] = '') -> None
```

The answer a gate's chat proposes: its decision and the instructions for the run.

The person edits it and sends it as their own answer, its instructions the answer's note (`GateAnswer.note`;
`docs/spec/asking-a-person.md`, Talking it through).

## `Review`

```python
class Review(*, criteria: list[fact.core.activity_inputs.CriterionResult] = <factory>, findings: list[fact.sdk.review.Finding] = <factory>) -> None
```

What the review session answered: each acceptance criterion met or not, and its findings.

Members:

- `blocking`: `property -> list[Finding]`
- `needs_changes`: `property -> bool`
- `unmet`: `property -> list[CriterionResult]`

## `RunOutcome`

An enum: `SUCCEEDED` (`'succeeded'`), `NOTHING_TO_DO` (`'nothing_to_do'`), `FAILED` (`'failed'`), `NEEDS_HUMAN` (`'needs_human'`), `STOPPED` (`'stopped'`)

How a run ended, whatever its workflow; what it produced is in its outputs (`OutputType`).

## `RunResult`

```python
class RunResult(*, outcome: <enum 'RunOutcome'>, prs: list[fact.core.types.PRRef] = <factory>, summary: <class 'str'> = '', outputs: list[fact.core.types.RunOutput] = <factory>, end: fact.core.run_end.RunEnd | None = None) -> None
```

How a run ended: a generic outcome, the outputs its steps recorded, and a summary (cut to fit a payload).

`end` says, as data, which stage ended a `needs_human` run and how (`RunEnd`), when the framework's loop knows.

## `ScaffoldInput`

```python
class ScaffoldInput(*, project: <class 'str'>, home: <class 'str'>, default_branch: <class 'str'> = 'main', choices: <class 'fact.core.onboarding.OnboardingChoices'> = <factory>, fact_range: str | None = None) -> None
```

What `scaffold` writes `.fact/` from: the project, its home and the person's choices.

## `ScaffoldResult`

```python
class ScaffoldResult(*, written: list[str] = <factory>) -> None
```

The files `scaffold` wrote.

## `Score`

```python
class Score(*, value: <class 'float'>, note: typing.Annotated[str | None, MaxLen(max_length=4000)] = None) -> None
```

One score with its note (a judge's reason); a bare float is a score without one.

## `Scorer`

```python
class Scorer()
```

Base class for scorers: `steps()` returns `Scores` per run id, reading `self.targets` (module docstring).

Members:

- `analysed_experiment`: `async def (self) -> ExperimentData`. Read the experiment the analysis task names (the factory's `analyze`): its exposed runs per arm, transcripts.
- `answer_gate`: `def (self, answer: GateAnswer) -> None`. Answer an open gate: approve or reject, with a note. The validator refuses any other gate id.
- `apply_proposal`: `async def (self, proposal: Proposal, *, notify: bool = False) -> ApplyResult`. Write a proposal through the project's task source (the `apply_proposal` control activity).
- `checkout`: `async def (self, target: ScoreTarget) -> CheckedOut`. Put the workspace at `target`'s result, set up once for the batch; return each repository's head and base.
- `commit_plan`: `async def (self, proposal: Proposal) -> ApplyResult`. Commit a planning session's plan: `await self.plan(commit=self.commit_plan)` (`fact.sdk.planning`).
- `commit_pr`: `async def (self, description: PRDescription) -> str`. Commit an editing session by opening its work branch as a PR: `await self.edit(commit=self.commit_pr)`.
- `experiment`: `async def (self, name: str) -> Assignment | None`. Return the run's variant of experiment `name` (its name and payload), or None for the default.
- `fact_run`: `attribute: cached_property`
- `fact_steps`: `async def (self) -> RunResult | None`. Read the targets, run `steps()` and write the scores it returned (the framework's, never overridden).
- `gate`: `async def (self, stage: Stage | str, details: dict[str, Any] | None = None, *, approve: str | None = None, decline: str | None = None) -> GateAnswer`. Open a gate at `stage`, a choice for a person, and wait for their answer (`fact.sdk.human`).
- `github_event`: `def (self, event: GitHubEvent) -> None`. Wake a wait on the event's PR or issue (a webhook delivery): it reads GitHub now (`fact.sdk.wakes`).
- `harness`: `attribute: ClassVar[Harness | None]`
- `input`: `property -> RunInput`
- `instruct`: `def (self, instruction: SteeringInstruction) -> None`. Take a person's instruction: the running agent session gets it where its harness can, else the next one.
- `light_workspace`: `attribute: ClassVar[bool]`
- `manifest`: `classmethod () -> list[dict[str, Any]]`. Return the stage manifest as plain data.
- `notify_end`: `attribute: ClassVar[bool]`
- `open_gate`: `async def (self, stage: Stage | str, details: dict[str, Any] | None = None) -> PendingGate`. Open a gate at `stage` beside the run's other stages, which go on; `await gate.wait()` waits on it later.
- `planning`: `attribute: ClassVar[bool]`
- `prs`: `property -> list[PRRef]`
- `record_report`: `async def (self, report: ExperimentReport) -> None`. Record an experiment's report and recommendation as the run's `report` output (the factory's `analyze`).
- `rework`: `async def (self, context: str) -> Review | None`. Rework the change as a review asked (`context`, from its `review_reply` session), before `ChangeSet` pushes it.
- `sandbox`: `attribute: ClassVar[str | None]`
- `sandbox_args`: `attribute: ClassVar[tuple[str, ...]]`
- `scorer_spec`: `attribute: ClassVar[ScorerSpec | None]`
- `send_message`: `def (self, action: SessionAction) -> SessionAck`. Act in the interactive step the run is in: send, edit, commit, apply or finish (`fact.sdk.interactive`).
- `shallow_clone`: `attribute: ClassVar[bool]`
- `slot_granted`: `def (self) -> None`. `start_next` gave the run, asking for a slot, one of its pool's (`fact.sdk.slots`).
- `stage_manifest`: `attribute: tuple`
- `status`: `def (self) -> WorkflowStatus`
- `steer`: `def (self, text: str) -> None`. Take a person's instruction without its author, as an older API sends it.
- `steps`: `async def (self) -> dict[str, Scores]`. Score `self.targets`: return the scores of each run scored, by run id.
- `targets`: `property -> list[ScoreTarget]`

## `Scores`

```python
def Scores(*args, **kwargs)
```

dict() -> new empty dictionary
dict(mapping) -> new dictionary initialized from a mapping object's
    (key, value) pairs
dict(iterable) -> new dictionary initialized as if via:
    d = {}
    for k, v in iterable:
        d[k] = v
dict(**kwargs) -> new dictionary initialized with the name=value pairs
    in the keyword argument list.  For example:  dict(one=1, two=2)

## `Script`

```python
class Script(label: str, *, run: Sequence[str], input: type[I] | None = None, output: type[O] | None = None, max_duration: timedelta | str | None = None, workspace: bool = True, writes: bool = True, external: bool = False, dry: DrySetting = None) -> None
```

A command of the project's repository, run in the run's runner by the step protocol.

Members:

- `asks`: `attribute: bool`
- `dry_output`: `def (self) -> O | None`. Return the output a dry run gets instead of running it (`dry=<output>`), validated against `output`.
- `entries`: `def (self) -> list[ManifestStage]`. Return the manifest entries this declaration adds.
- `entry_id`: `property -> str`
- `id`: `property -> str`
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `parse`: `def (self, step: StepResult) -> tuple[O | None, StepResult]`. Validate a passed step's result against `output`; one that does not match makes the step `failed_error`.
- `run_on`: `async def (self, run: Run, value: I | dict[str, Any] | None = None) -> O | None`. Run the script on `value` (the `input` model) and return its result as the `output` model.
- `shares_stages`: `attribute: bool`
- `step`: `async def (self, run: Run, data: dict[str, Any]) -> tuple[O | None, StepResult]`. Run one attempt on `data` (the input as JSON data) and return its result, validated, with the step.

## `Secret`

```python
class Secret(*, secret: typing.Annotated[str, _PydanticGeneralMetadata(pattern='^[A-Za-z_][A-Za-z0-9_]*$')]) -> None
```

A secret by its name: the runner fills it from its pool's environment (`.env`, the project's Actions secrets).

## `Stage`

```python
class Stage(label: str, executor: StepExecutor, *, loops_to: Stage | str | None = None, id: str | None = None) -> None
```

A stage declaration: a label, its executor and the stage it loops back to; its id is the attribute it is assigned to.

`needs_workspace`: the stage runs in the run's workspace, so the workspace's lifecycle stages come before the
first one that does; `needs_runner`: it runs in the run's runner without a checkout, so only the stages that
prepare the runner's workspace come before it. A library stage (in a `StageGroup`) passes its `id`.

Members:

- `asks`: `attribute: bool`
- `entries`: `def (self) -> list[ManifestStage]`. Return the manifest entries this declaration adds.
- `entry_id`: `property -> str`
- `id`: `property -> str`
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `shares_stages`: `attribute: bool`

## `StageGroup`

```python
class StageGroup(stages: Sequence[Stage], *, needs_workspace: bool = True) -> None
```

Several library stages declared together, each with the id its library steps use.

Members:

- `entries`: `def (self) -> list[ManifestStage]`

## `StepExecutor`

An enum: `AGENT` (`'agent'`), `SHELL` (`'shell'`), `GITHUB` (`'github'`), `GATE` (`'gate'`), `NOTIFY` (`'notify'`)

Enum where members are also (and must be) strings

## `TaskInfo`

```python
class TaskInfo(*, key: <class 'str'>, source: typing.Literal['github', 'internal'], title: <class 'str'>, body: <class 'str'> = '', labels: tuple[str, ...] = (), type: typing.Literal['feature', 'chore', 'bug', 'onboard'] = 'feature', complexity: typing.Literal['trivial', 'standard', 'complex'] = 'standard', priority: typing.Literal['urgent', 'high', 'medium', 'low'] = 'medium', state: typing.Literal['needs_human', 'running', 'idea', 'ready', 'blocked', 'planned', 'closed'] = 'ready', parent: str | None = None, trigger: typing.Literal['scheduler', 'manual', 'plan', 'restart'] = 'scheduler') -> None
```

What a project hook knows of a task: the `route` hook's input.

## `Workflow`

```python
class Workflow()
```

Base class for project workflows: the Temporal handlers, the run's state, gates, and the `rework` hook.

Members:

- `analysed_experiment`: `async def (self) -> ExperimentData`. Read the experiment the analysis task names (the factory's `analyze`): its exposed runs per arm, transcripts.
- `answer_gate`: `def (self, answer: GateAnswer) -> None`. Answer an open gate: approve or reject, with a note. The validator refuses any other gate id.
- `apply_proposal`: `async def (self, proposal: Proposal, *, notify: bool = False) -> ApplyResult`. Write a proposal through the project's task source (the `apply_proposal` control activity).
- `commit_plan`: `async def (self, proposal: Proposal) -> ApplyResult`. Commit a planning session's plan: `await self.plan(commit=self.commit_plan)` (`fact.sdk.planning`).
- `commit_pr`: `async def (self, description: PRDescription) -> str`. Commit an editing session by opening its work branch as a PR: `await self.edit(commit=self.commit_pr)`.
- `experiment`: `async def (self, name: str) -> Assignment | None`. Return the run's variant of experiment `name` (its name and payload), or None for the default.
- `fact_run`: `attribute: cached_property`
- `fact_steps`: `async def (self) -> RunResult | None`. Run what the lifecycle runs: `steps()` (a scorer's also writes the scores it returns, `fact.sdk.scorers`).
- `gate`: `async def (self, stage: Stage | str, details: dict[str, Any] | None = None, *, approve: str | None = None, decline: str | None = None) -> GateAnswer`. Open a gate at `stage`, a choice for a person, and wait for their answer (`fact.sdk.human`).
- `github_event`: `def (self, event: GitHubEvent) -> None`. Wake a wait on the event's PR or issue (a webhook delivery): it reads GitHub now (`fact.sdk.wakes`).
- `harness`: `attribute: ClassVar[Harness | None]`
- `input`: `property -> RunInput`
- `instruct`: `def (self, instruction: SteeringInstruction) -> None`. Take a person's instruction: the running agent session gets it where its harness can, else the next one.
- `light_workspace`: `attribute: ClassVar[bool]`
- `manifest`: `classmethod () -> list[dict[str, Any]]`. Return the stage manifest as plain data.
- `notify_end`: `attribute: ClassVar[bool]`
- `open_gate`: `async def (self, stage: Stage | str, details: dict[str, Any] | None = None) -> PendingGate`. Open a gate at `stage` beside the run's other stages, which go on; `await gate.wait()` waits on it later.
- `planning`: `attribute: ClassVar[bool]`
- `prs`: `property -> list[PRRef]`
- `record_report`: `async def (self, report: ExperimentReport) -> None`. Record an experiment's report and recommendation as the run's `report` output (the factory's `analyze`).
- `rework`: `async def (self, context: str) -> Review | None`. Rework the change as a review asked (`context`, from its `review_reply` session), before `ChangeSet` pushes it.
- `sandbox`: `attribute: ClassVar[str | None]`
- `sandbox_args`: `attribute: ClassVar[tuple[str, ...]]`
- `send_message`: `def (self, action: SessionAction) -> SessionAck`. Act in the interactive step the run is in: send, edit, commit, apply or finish (`fact.sdk.interactive`).
- `shallow_clone`: `attribute: ClassVar[bool]`
- `slot_granted`: `def (self) -> None`. `start_next` gave the run, asking for a slot, one of its pool's (`fact.sdk.slots`).
- `stage_manifest`: `attribute: ClassVar[tuple[ManifestStage, ...]]`
- `status`: `def (self) -> WorkflowStatus`
- `steer`: `def (self, text: str) -> None`. Take a person's instruction without its author, as an older API sends it.
- `steps`: `async def (self) -> RunResult | None`. Run the project's graph: return None once done, or a `RunResult` to end the run another way.

## `analysis_context`

```python
def analysis_context(data: ExperimentData) -> str
```

Return what the analysis agent reads about the experiment, as markdown.

## `claude_code`

```python
def claude_code(*, model: str | None = 'sonnet', tools: Iterable[str] = (), args: Iterable[str] = (), env: Mapping[str, str | Secret] | None = None) -> Harness
```

Return Claude Code, the harness fact ships as `fact-harness claude-code`, on `model`.

`tools` are the only tools its sessions get, in Claude Code's names and rules (`Read`, `Bash(git:*)`); empty, every
tool. `env` is added to its own, which signs in with `secret("CLAUDE_CODE_OAUTH_TOKEN")`. It declares `resume`,
`live_session` (an interactive step's turns reach one `claude` it keeps alive while the step holds its slot) and
`steer` (a person's instruction reaches the running session through `claude`'s stream-json input) and
`instructions` (an interactive step's prompt goes into its system prompt, the person's message alone as the prompt).

## `codex`

```python
def codex(*, model: str | None = None, tools: Iterable[str] = (), args: Iterable[str] = (), env: Mapping[str, str | Secret] | None = None) -> Harness
```

Return Codex, the harness fact ships as `fact-harness codex` (`codex exec`), on `model` (None: Codex's default).

Codex takes no list of tools: a value listing `tools` runs in Codex's `read-only` sandbox, `workspace-write` when
they include `apply_patch`, with web search only when they include `web_search`; empty, its sandbox is off in a
container and `workspace-write` on the runner's own machine. `args` are added to `codex exec`'s own (a sandbox of
your own: `["-c", 'sandbox_mode="workspace-write"']`). `env` is added to its own, which signs in with
`secret("CODEX_API_KEY")`. A session it saved resumes in a fresh workspace, so it declares `resume`.

## `harness`

```python
def harness(*, command: Iterable[str], env: Mapping[str, str | Secret] | None = None, args: Iterable[str] = (), model: str | None = None, tools: Iterable[str] = (), capabilities: Iterable[str] = (), label: str | None = None, icon: str | None = None) -> Harness
```

Return a harness of your own: `command` runs in the sandbox by the harness protocol (`fact.core.harness_protocol`).

`label` and `icon` are how a chat's model picker shows it (`Interactive(choices=...)`): its name and a generic icon
when unset; `icon` names one the UI draws (`claude`, `openai`), an unknown name the generic one.

`capabilities` are what it declares it can do: `resume` lets an interactive step, a question's answer and a
retried session resume the session it started; `live_session` asks it to keep an interactive step's agent alive
between turns (`HarnessRequest.keep_alive_s`, `fact.core.live_sessions`); `steer` gives every other session a
person's instructions while it runs (`fact.core.harness_protocol.STEERING_ENV`); `prepare`, with `live_session`,
lets a chat start its agent while the person types (`HarnessRequest.prepare`).

## `pi`

```python
def pi(*, provider: str, model: str, tools: Iterable[str] = (), args: Iterable[str] = (), env: Mapping[str, str | Secret] | None = None) -> Harness
```

Return Pi, the harness fact ships as `fact-harness pi`, on `provider`'s `model` (Pi's names: `openrouter`, ...).

`tools` are the only tools its sessions get, in Pi's names (`read`, `grep`, `find`, `ls`, `edit`, `write`, `bash`);
empty, Pi's defaults. `env` is added to its own: for a provider in `PI_PROVIDER_KEYS` the key Pi reads, as the
secret of the same name (`secret("OPENROUTER_API_KEY")`); any other provider's key goes in `env`. It declares
`resume` and `instructions` (appended to Pi's system prompt; a skill runs as `/skill:<name>`).

## `review_context`

```python
def review_context(review: Review) -> str
```

Build the text an `address_review` session gets: unmet criteria, then findings by severity, highest first.

## `route`

```python
def route(fn: Route) -> Route
```

Mark `fn` as the project's `route` hook: given a task, the workflow class its run takes.

## `scorer`

```python
def scorer(name: str, *, sample: float = 0.0, batch: int = 10) -> Callable[[type[S]], type[S]]
```

Make a `Scorer` subclass the scorer `name`: its Temporal workflow type is `scorer-<name>`.

`sample`: the share of ended runs it scores on its own (0 to 1, by a hash of scorer and run); `batch`: the runs one
scoring run scores at most.

## `secret`

```python
def secret(name: str) -> Secret
```

Return a reference to the secret `name` of the runner pool's environment, for a harness's `env`.

## `seed_home`

```python
def seed_home(owner: FactWorkflow, home: RepoCheckout) -> None
```

Give an empty home its first commit (a README on its default branch); a home with a commit is left as it is.

## `workflow`

```python
def workflow(name: str) -> Callable[[type[W]], type[W]]
```

Make a `FactWorkflow` subclass the workflow `name`: Temporal's `workflow.defn`, with the framework's run method.

The run method runs the lifecycle around the class's `steps()` (`fact.sdk.lifecycle`); a class defining its own
`run` is refused, as the framework owns the run.

## `.fact/project.yaml`

The JSON schema `project.yaml` is read against; a key it does not name is refused.

```json
{
  "$defs": {
    "AgentStepDefaults": {
      "additionalProperties": false,
      "properties": {
        "max_turns": {
          "anyOf": [
            {
              "minimum": 1,
              "type": "integer"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Max Turns"
        },
        "permission_mode": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Permission Mode"
        },
        "timeout_minutes": {
          "anyOf": [
            {
              "exclusiveMinimum": 0,
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Timeout Minutes"
        }
      },
      "title": "AgentStepDefaults",
      "type": "object"
    },
    "BenchmarksConfig": {
      "additionalProperties": false,
      "description": "`benchmarks:` in `.fact/project.yaml`: how its benchmark tasks are replayed.",
      "properties": {
        "drift": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Drift"
        },
        "on_change": {
          "default": true,
          "title": "On Change",
          "type": "boolean"
        },
        "repetitions": {
          "default": 3,
          "maximum": 20,
          "minimum": 1,
          "title": "Repetitions",
          "type": "integer"
        },
        "scorers": {
          "default": [],
          "items": {
            "type": "string"
          },
          "title": "Scorers",
          "type": "array"
        }
      },
      "title": "BenchmarksConfig",
      "type": "object"
    },
    "ClassifyPaths": {
      "additionalProperties": false,
      "description": "A project's own classify paths, `classify:` in its `.fact/project.yaml`.\n\n`ChangeSet` adds them to its step's `ClassifyRules` (both apply), so a workflow shared by several projects names\nno path of its own. The run carries them (`RunInput.classify`); workflow code never reads the file.",
      "properties": {
        "always_review_paths": {
          "items": {
            "type": "string"
          },
          "title": "Always Review Paths",
          "type": "array"
        },
        "review_before_merge_paths": {
          "items": {
            "type": "string"
          },
          "title": "Review Before Merge Paths",
          "type": "array"
        }
      },
      "title": "ClassifyPaths",
      "type": "object"
    },
    "ExperimentConfig": {
      "additionalProperties": false,
      "description": "One experiment's variants, in config order (the runs none of them takes get the default), and its analysis.",
      "properties": {
        "analyze": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Analyze"
        },
        "description": {
          "default": "",
          "title": "Description",
          "type": "string"
        },
        "scorers": {
          "default": [],
          "items": {
            "type": "string"
          },
          "title": "Scorers",
          "type": "array"
        },
        "variants": {
          "additionalProperties": {
            "$ref": "#/$defs/VariantConfig"
          },
          "minProperties": 1,
          "title": "Variants",
          "type": "object"
        }
      },
      "required": [
        "variants"
      ],
      "title": "ExperimentConfig",
      "type": "object"
    },
    "Extends": {
      "anyOf": [
        {
          "const": "stock",
          "type": "string"
        },
        {
          "$ref": "#/$defs/ExtendsConfig"
        }
      ]
    },
    "ExtendsConfig": {
      "additionalProperties": false,
      "description": "A base in any repository at any ref (`extends: {repo, ref, path}`): its `.fact/` the project's is laid over.\n\n`ref` is a branch, a tag or a SHA, never interpreted: the worker resolves it with `git ls-remote` in its config\nround. `path` is the base's folder in that repository, `.fact` by default.",
      "properties": {
        "path": {
          "default": ".fact",
          "title": "Path",
          "type": "string"
        },
        "ref": {
          "maxLength": 255,
          "minLength": 1,
          "pattern": "^[^\\s~^:?*\\[\\\\-][^\\s~^:?*\\[\\\\]*$",
          "title": "Ref",
          "type": "string"
        },
        "repo": {
          "pattern": "^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$",
          "title": "Repo",
          "type": "string"
        }
      },
      "required": [
        "repo",
        "ref"
      ],
      "title": "ExtendsConfig",
      "type": "object"
    },
    "PlanningConfig": {
      "additionalProperties": false,
      "description": "What a planning run's commit may merge through its own PR (`docs/spec/planning-sessions.md`, The planner).\n\n`direct_paths` are globs over repository paths, matched whole (`PurePosixPath.full_match`): `*` stays within one\nfolder, `**` spans any number, so `*.md` is a top-level file and `docs/**` everything under `docs/`.",
      "properties": {
        "direct_paths": {
          "default": [],
          "items": {
            "type": "string"
          },
          "title": "Direct Paths",
          "type": "array"
        }
      },
      "title": "PlanningConfig",
      "type": "object"
    },
    "RepositoryConfig": {
      "additionalProperties": false,
      "properties": {
        "default_branch": {
          "default": "main",
          "title": "Default Branch",
          "type": "string"
        },
        "full_name": {
          "title": "Full Name",
          "type": "string"
        },
        "merge_order": {
          "default": 0,
          "title": "Merge Order",
          "type": "integer"
        },
        "role": {
          "title": "Role",
          "type": "string"
        }
      },
      "required": [
        "full_name",
        "role"
      ],
      "title": "RepositoryConfig",
      "type": "object"
    },
    "RunnerPoolSettings": {
      "additionalProperties": false,
      "description": "A runner pool as its project declares it: its name and how many of its runs go at once (the only concurrency cap).\n\nHow a machine runs the pool (`docker` or `local`), its slots and the sandbox limits are each runner's own\n(`fact.core.runner_settings.RunnerPool`; `docs/spec/runner-pools.md`, A runner decides how it runs a pool), so a\nproject's config never reaches another person's machine. A pool without `type` is served by the runners enrolled\nwith its tokens. `github` dispatches its project's runner workflow `workflow` per run, whose job runs the run's\ncontainer with fact's default limits; `workflow` and `job_deadline_margin` mean something only there.",
      "properties": {
        "job_deadline_margin": {
          "default": "PT30M",
          "format": "duration",
          "title": "Job Deadline Margin",
          "type": "string"
        },
        "max_concurrent_runs": {
          "default": 2,
          "minimum": 1,
          "title": "Max Concurrent Runs",
          "type": "integer"
        },
        "name": {
          "pattern": "^[a-z0-9]+(?:-[a-z0-9]+)*$",
          "title": "Name",
          "type": "string"
        },
        "type": {
          "anyOf": [
            {
              "const": "github",
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Type"
        },
        "workflow": {
          "default": "fact-runner.yaml",
          "pattern": "^[A-Za-z0-9_.-]+\\.ya?ml$",
          "title": "Workflow",
          "type": "string"
        }
      },
      "required": [
        "name"
      ],
      "title": "RunnerPoolSettings",
      "type": "object"
    },
    "ShellStepDefaults": {
      "additionalProperties": false,
      "properties": {
        "timeout_minutes": {
          "anyOf": [
            {
              "exclusiveMinimum": 0,
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Timeout Minutes"
        }
      },
      "title": "ShellStepDefaults",
      "type": "object"
    },
    "StepDefaultsConfig": {
      "additionalProperties": false,
      "description": "Limits per step executor. Typed fields, not a dict, so setting one value keeps the others' defaults.",
      "properties": {
        "agent": {
          "$ref": "#/$defs/AgentStepDefaults"
        },
        "shell": {
          "$ref": "#/$defs/ShellStepDefaults"
        }
      },
      "title": "StepDefaultsConfig",
      "type": "object"
    },
    "TaskSourceConfig": {
      "additionalProperties": false,
      "description": "Where the project's tracker tasks live: the issues of one GitHub repository.",
      "properties": {
        "repo": {
          "title": "Repo",
          "type": "string"
        },
        "type": {
          "const": "github",
          "title": "Type",
          "type": "string"
        }
      },
      "required": [
        "type",
        "repo"
      ],
      "title": "TaskSourceConfig",
      "type": "object"
    },
    "VariantConfig": {
      "additionalProperties": false,
      "properties": {
        "payload": {
          "additionalProperties": true,
          "default": {},
          "title": "Payload",
          "type": "object"
        },
        "probability": {
          "maximum": 1,
          "minimum": 0,
          "title": "Probability",
          "type": "number"
        }
      },
      "required": [
        "probability"
      ],
      "title": "VariantConfig",
      "type": "object"
    },
    "WorkflowsConfig": {
      "additionalProperties": false,
      "description": "The project's named workflows: its planning workflow.\n\nWhich workflow a task's run takes is the project's `route` hook (`.fact/hooks/route.py`, `fact.core.hooks`).\n`plan` is the workflow Plan and New task start (`docs/spec/planning-sessions.md`, The planner), named explicitly as\na scheduled task names its own; None: the project has no planner.",
      "properties": {
        "plan": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Plan"
        }
      },
      "title": "WorkflowsConfig",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "benchmarks": {
      "$ref": "#/$defs/BenchmarksConfig",
      "default": {
        "drift": null,
        "on_change": true,
        "repetitions": 3,
        "scorers": []
      }
    },
    "budget_usd_per_day": {
      "anyOf": [
        {
          "minimum": 0,
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Budget Usd Per Day"
    },
    "classify": {
      "$ref": "#/$defs/ClassifyPaths",
      "default": {
        "always_review_paths": [],
        "review_before_merge_paths": []
      }
    },
    "default_sandbox": {
      "anyOf": [
        {
          "pattern": "^[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*$",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Default Sandbox"
    },
    "experiments": {
      "additionalProperties": {
        "$ref": "#/$defs/ExperimentConfig"
      },
      "default": {},
      "title": "Experiments",
      "type": "object"
    },
    "extends": {
      "anyOf": [
        {
          "$ref": "#/$defs/Extends"
        },
        {
          "type": "null"
        }
      ],
      "default": null
    },
    "fact": {
      "title": "Fact",
      "type": "string"
    },
    "name": {
      "title": "Name",
      "type": "string"
    },
    "planning": {
      "$ref": "#/$defs/PlanningConfig",
      "default": {
        "direct_paths": []
      }
    },
    "pools": {
      "items": {
        "$ref": "#/$defs/RunnerPoolSettings"
      },
      "title": "Pools",
      "type": "array"
    },
    "repositories": {
      "items": {
        "$ref": "#/$defs/RepositoryConfig"
      },
      "minItems": 1,
      "title": "Repositories",
      "type": "array"
    },
    "runner_pool": {
      "default": "local",
      "pattern": "^[a-z0-9]+(?:-[a-z0-9]+)*$",
      "title": "Runner Pool",
      "type": "string"
    },
    "step_defaults": {
      "$ref": "#/$defs/StepDefaultsConfig",
      "default": {
        "agent": {
          "max_turns": null,
          "permission_mode": null,
          "timeout_minutes": null
        },
        "shell": {
          "timeout_minutes": null
        }
      }
    },
    "task_source": {
      "anyOf": [
        {
          "$ref": "#/$defs/TaskSourceConfig"
        },
        {
          "type": "null"
        }
      ],
      "default": null
    },
    "workflows": {
      "$ref": "#/$defs/WorkflowsConfig",
      "default": {
        "plan": null
      }
    }
  },
  "required": [
    "name",
    "fact",
    "repositories"
  ],
  "title": "ProjectConfig",
  "type": "object"
}
```

## `.fact/schedules/<name>.yaml`

The JSON schema of a scheduled task: a 5-field cron, a workflow and exactly one of `prompt` and `body`.

```json
{
  "additionalProperties": false,
  "description": "One scheduled task: when it fires (UTC), the workflow it runs, its body and the task fields of its runs.",
  "properties": {
    "body": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Body"
    },
    "complexity": {
      "default": "standard",
      "enum": [
        "trivial",
        "standard",
        "complex"
      ],
      "title": "Complexity",
      "type": "string"
    },
    "cron": {
      "title": "Cron",
      "type": "string"
    },
    "enabled": {
      "default": true,
      "title": "Enabled",
      "type": "boolean"
    },
    "priority": {
      "default": "low",
      "enum": [
        "urgent",
        "high",
        "medium",
        "low"
      ],
      "title": "Priority",
      "type": "string"
    },
    "prompt": {
      "anyOf": [
        {
          "pattern": "^[A-Za-z0-9][A-Za-z0-9_-]*$",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Prompt"
    },
    "title": {
      "minLength": 1,
      "title": "Title",
      "type": "string"
    },
    "type": {
      "default": "chore",
      "enum": [
        "feature",
        "chore",
        "bug",
        "onboard"
      ],
      "title": "Type",
      "type": "string"
    },
    "workflow": {
      "minLength": 1,
      "title": "Workflow",
      "type": "string"
    }
  },
  "required": [
    "title",
    "cron",
    "workflow"
  ],
  "title": "ScheduleConfig",
  "type": "object"
}
```

## The step protocol of `Script` steps

What a `Script` step's command is given and may return: its input file and result file, by environment.

```json
{
  "context": {
    "$defs": {
      "TaskContext": {
        "description": "The run's task, as a step sees it: the same fields every agent session's task block shows.",
        "properties": {
          "acceptance_criteria": {
            "items": {
              "type": "string"
            },
            "title": "Acceptance Criteria",
            "type": "array"
          },
          "body": {
            "default": "",
            "title": "Body",
            "type": "string"
          },
          "key": {
            "title": "Key",
            "type": "string"
          },
          "labels": {
            "items": {
              "type": "string"
            },
            "title": "Labels",
            "type": "array"
          },
          "title": {
            "title": "Title",
            "type": "string"
          }
        },
        "required": [
          "key",
          "title"
        ],
        "title": "TaskContext",
        "type": "object"
      }
    },
    "description": "The run a `Script` step is part of, in the file `FACT_CONTEXT` names.\n\nThe framework gives it to every step: a step's input holds only its own parameters.",
    "properties": {
      "attempt": {
        "title": "Attempt",
        "type": "integer"
      },
      "dry": {
        "default": false,
        "title": "Dry",
        "type": "boolean"
      },
      "project": {
        "title": "Project",
        "type": "string"
      },
      "run_id": {
        "title": "Run Id",
        "type": "string"
      },
      "stage_id": {
        "title": "Stage Id",
        "type": "string"
      },
      "task": {
        "$ref": "#/$defs/TaskContext"
      }
    },
    "required": [
      "run_id",
      "stage_id",
      "attempt",
      "project",
      "task"
    ],
    "title": "RunContext",
    "type": "object"
  },
  "env": [
    "FACT_INPUT",
    "FACT_CONTEXT",
    "FACT_RESULT",
    "FACT_EVENTS"
  ],
  "events": {
    "notify": {
      "description": "A notification a step asks fact to send a person (a `Script`'s `notify` event).",
      "properties": {
        "body": {
          "default": "",
          "title": "Body",
          "type": "string"
        },
        "link": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Link"
        },
        "title": {
          "maxLength": 300,
          "minLength": 1,
          "title": "Title",
          "type": "string"
        }
      },
      "required": [
        "title"
      ],
      "title": "StepNotice",
      "type": "object"
    },
    "output": {
      "$defs": {
        "OutputType": {
          "description": "What a run's step recorded the run produced (`fact.core.types.RunOutput`).",
          "enum": [
            "change_set",
            "deployment",
            "tasks",
            "proposal",
            "project",
            "session",
            "result",
            "scores",
            "action",
            "report"
          ],
          "title": "OutputType",
          "type": "string"
        }
      },
      "description": "One thing a run produced, recorded by the step that made it.\n\nUnique by `key` within the run, recorded again when it changes (a change set's `state`). `pushed` says its work is\noff the workspace (pushed, published), so the workspace may go.",
      "properties": {
        "data": {
          "additionalProperties": true,
          "title": "Data",
          "type": "object"
        },
        "key": {
          "maxLength": 100,
          "title": "Key",
          "type": "string"
        },
        "output_type": {
          "$ref": "#/$defs/OutputType"
        },
        "pushed": {
          "default": true,
          "title": "Pushed",
          "type": "boolean"
        },
        "state": {
          "anyOf": [
            {
              "maxLength": 20,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "State"
        },
        "url": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Url"
        }
      },
      "required": [
        "output_type",
        "key"
      ],
      "title": "RunOutput",
      "type": "object"
    },
    "progress": {
      "type": "string"
    }
  },
  "exit_codes": {
    "needs_human": 2,
    "passed": 0
  }
}
```

## The sandbox contract

The build arguments a sandbox's `Dockerfile` gets, and what its image must have.

```json
{
  "build_args": [
    "FACT_STOCK_IMAGE"
  ],
  "image_requires": [
    "a /workspace the user fact can write",
    "the claude CLI on PATH, when the claude-code harness runs in it",
    "the codex CLI on PATH, when the codex harness runs in it",
    "the pi CLI on PATH, when the pi harness runs in it",
    "the program git",
    "the program git-lfs",
    "the user fact (uid 1000)"
  ]
}
```
