# The SDK reference

Every public name of `fact.sdk` at fact 0.41.1: the only names a workflow, a hook or a scorer may import from fact
(`from fact.sdk import Agent, Workflow, workflow`). A signature is the one fact's SDK snapshot records; a class lists
its public members. The schemas of the config files are in [The config](config.md).

## `Agent`

```python
class Agent(label: str, *, prompt: str | None = None, answer: type[A] | None = None, required: bool = True, then: Step | None = None, pr_text: bool = True, ask: bool = True, writes: bool = True, paths: Sequence[str] | None = None, needs_change: bool = False, harness: Harness | HarnessChooser | None = None, description: str | None = None, folded: bool = False, hidden_until_started: bool = False) -> None
```

An agent session on `.fact/prompts/<prompt>.md`.

The prompt is the workflow file's `prompt` for its stage, else `prompt`, else the stage's id.

Members:

- `asks`: `attribute: bool`
- `call`: `async def (self, run: Run, *args: Any, **kwargs: Any) -> Any`. Run the step; a runner configuration error a slot of it raises waits for a person's fix, then it runs again.
- `entries`: `def (self) -> list[ManifestStage]`. Return its stage: with `then`, an alternative path returning there, unless it is folded.
- `entry_id`: `property -> str`
- `id`: `property -> str`
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_resume`: `property -> bool`
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `parse`: `def (self, step: StepResult) -> AgentResult[A]`. Parse a passed step's answer; one that does not parse makes the step `failed_error`. A superseded one has none.
- `place`: `attribute: StagePlace`
- `prompt`: `property -> str`
- `run_on`: `async def (self, run: Run, context: str = '', *, required: bool | None = None, harness: Harness | HarnessChooser | None = None) -> AgentResult[A]`. Run the step: one session, then `then` if it passed. `required` overrides the declaration's.
- `session`: `async def (self, run: Run, context: str = '', *, prompt: str | None = None, pr_text: bool | None = None, required: bool = True, supersede_on_base_merge: bool = False, hand_back: HandBack | None = None, harness: Harness | HarnessChooser | None = None) -> AgentResult[A]`. Run one session at this stage (with `prompt` instead of the step's, for a fix) and parse its answer.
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
class ApplyResult(*, created: dict[str, str] = <factory>, edited: list[str] = <factory>, dropped_labels: dict[str, list[str]] = <factory>, replaced: str | None = None, closed: list[str] = <factory>, opened: list[str] | None = None) -> None
```

What an Apply wrote: each proposed task's key by ref (created now or found from an earlier try), the keys edited and closed.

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

## `ChangeDescription`

```python
class ChangeDescription(*, title: typing.Annotated[str, StringConstraints(strip_whitespace=True, to_upper=None, to_lower=None, strict=None, min_length=1, max_length=None, pattern=None, ascii_only=None), StringConstraints(strip_whitespace=None, to_upper=None, to_lower=None, strict=None, min_length=None, max_length=256, pattern=None, ascii_only=None)], summary: typing.Annotated[str, StringConstraints(strip_whitespace=True, to_upper=None, to_lower=None, strict=None, min_length=1, max_length=None, pattern=None, ascii_only=None)], assumptions: list[str], criteria: list[fact.core.activity_inputs.CriterionResult]) -> None
```

What a `ChangeSet`'s `redescribe` session answers about the final change; it replaces what the PR said.

## `ChangeSet`

```python
class ChangeSet(label: str = 'Change set', *, ci_fix: Agent[Any] | CIFixSlot | None = None, max_ci_fixes: int = 2, on_green: OnGreen = 'merge', rework: Stage | None = None, max_base_syncs: int = 2, max_approved_syncs: int = 5, merge_method: MergeMethod = 'squash', auto_merge: bool = True, classify: ClassifyRules | None = None, describe: DescribeSlot | None = None, open: OpenSlot | None = None, merge: MergeSlot | None = None, classifier: Script[Any, Any] | None = None, redescribe: Agent[Any] | None = None, descriptions: Mapping[str, str] | None = None) -> None
```

The change set's whole path, from its PRs to the merge; its stages are the framework's.

Members:

- `asks`: `attribute: bool`
- `call`: `async def (self, run: Run, *args: Any, **kwargs: Any) -> Any`. Run the step; a runner configuration error a slot of it raises waits for a person's fix, then it runs again.
- `classify_on`: `def (self, run: Run) -> ClassifyRules`. Return the rules classify runs by: the step's `classify`, the project's `classify:` paths added to its own.
- `entries`: `def (self) -> list[ManifestStage]`. Return the change set's stages, the `ci_fix` agent's among them unless the workflow declares it itself.
- `entry_id`: `property -> str`
- `id`: `property -> str`
- `max_ci_fixes_on`: `def (self, run: Run) -> int`. Return the CI fix limit: the workflow file's `max_fixes` for stage `wait_for_ci`, else `max_ci_fixes`.
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `place`: `attribute: StagePlace`
- `run_on`: `async def (self, run: Run, *, review: Review | None = None, criteria: Sequence[CriterionResult] | None = None, harness: Harness | HarnessChooser | None = None) -> RunOutput | None`. Open the change set and take it to its end; return its output.
- `shares_stages`: `attribute: bool`

## `ChangeSetFacts`

```python
class ChangeSetFacts(*, repo: <class 'fact.core.types.RepoCheckout'>, task: <class 'fact.core.types.Task'>, title: <class 'str'>, summary: <class 'str'>, check_results: list[fact.core.activity_inputs.CheckResult] = <factory>, criteria: list[fact.core.activity_inputs.CriterionResult] = <factory>, assumptions: list[str] = <factory>, spec_ambiguous: <class 'bool'> = False) -> None
```

What a PR description is written from: the run's data and what its agents answered (a `describe` input).

## `Checks`

```python
class Checks(checks: Sequence[Check] = (), *, fix: Agent[Any] | FixSlot | None = None, max_fixes: int = 3, fix_prompt: str = 'fix_checks', run: RunSlot | None = None, on_exhausted: ExhaustedSlot | None = None, script: Script[Any, Any] | None = None, needs_change: bool = True, descriptions: Mapping[str, str] | None = None, folded: bool = False, hidden_until_started: bool = False) -> None
```

Lint, test or any other `.fact/repo.yaml` check, each its own stage, looped with fix sessions at the `fix` stage.

Members:

- `asks`: `attribute: bool`
- `call`: `async def (self, run: Run, *args: Any, **kwargs: Any) -> Any`. Run the step; a runner configuration error a slot of it raises waits for a person's fix, then it runs again.
- `entries`: `def (self) -> list[ManifestStage]`. Return a stage per check and the framework's `fact_check`; a `Script`'s is the declaration's own.
- `entry_id`: `property -> str`
- `failed_stage`: `def (self, failures: Sequence[Failure]) -> str`. Return the stage of the first failure: its check's (`lint`, or `lint (repo)` with several repositories).
- `fix_prompt_on`: `def (self, run: Run) -> str`. Return the fix prompt: the workflow file's `prompt` for this stage, else the declaration's.
- `id`: `property -> str`
- `max_fixes_on`: `def (self, run: Run) -> int`. Return the fix limit: the workflow file's `max_fixes` for this stage, else the declaration's.
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `place`: `attribute: StagePlace`
- `run_on`: `async def (self, run: Run, *, harness: Harness | HarnessChooser | None = None) -> list[CheckResult]`. Loop until every check passes, and return their results; a person who ends the loop ends the run.
- `shares_stages`: `attribute: bool`

## `ClassifierAnswer`

```python
class ClassifierAnswer(*, model: <class 'str'> = '', risk: typing.Literal['high', 'low'] | None = None, risk_confidence: typing.Annotated[float, FieldInfo(annotation=NoneType, required=True, metadata=[Ge(ge=0), Le(le=1), AllowInfNan(allow_inf_nan=False)])] | None = None, door: typing.Literal['one_way', 'two_way'] | None = None, door_confidence: typing.Annotated[float, FieldInfo(annotation=NoneType, required=True, metadata=[Ge(ge=0), Le(le=1), AllowInfNan(allow_inf_nan=False)])] | None = None, security_concern: bool | None = None, security_confidence: typing.Annotated[float, FieldInfo(annotation=NoneType, required=True, metadata=[Ge(ge=0), Le(le=1), AllowInfNan(allow_inf_nan=False)])] | None = None, no_answer: <class 'str'> = '') -> None
```

What a classifier model answered about a change set, or why it gave no answer.

Either `no_answer` says why there is none, or every question has its answer and that answer's probability.

## `ClassifierInput`

```python
class ClassifierInput(*, repos: list[fact.core.classification.ClassifierRepo]) -> None
```

What a `ChangeSet`'s classifier gets as its input; the task is in its run context (`FACT_CONTEXT`).

## `ClassifyRules`

```python
class ClassifyRules(*, schema_paths: list[str] = <factory>, api_paths: list[str] = <factory>, always_review_paths: list[str] = <factory>, review_spec_ambiguous: <class 'bool'> = True, review_before_merge_paths: list[str] = <factory>) -> None
```

A `ChangeSet`'s classify rules.

Path globs (repository-relative, `**` spans folders) whose change raises a signal with no LLM, and whether an
ambiguous spec forces a review. A change to `review_before_merge_paths` is never merged before a person reviews
it, whatever the step's `on_green`.

## `ComparisonData`

```python
class ComparisonData(*, project: <class 'str'>, comparison: <class 'int'>, experiment: str | None = None, description: <class 'str'> = '', declared: <class 'bool'> = True, setups: list[fact.core.setups.NamedSetup], reference: <class 'str'>, payloads: dict[str, dict[str, typing.Any]] = <factory>, ending: <class 'str'>, end_reason: str | None = None, runs_each: <class 'int'>, too_few_runs: <class 'bool'> = False, machines: dict[str, str] = <factory>, scorers: list[str] = <factory>, unscored: dict[str, int] = <factory>, results: list[fact.core.comparison_data.ArmResult] = <factory>, tasks: list[fact.core.comparison_data.TaskResults] = <factory>, runs: list[fact.core.experiment_stats.ArmRun] = <factory>, transcripts: list[fact.core.experiment_stats.TranscriptSample] = <factory>) -> None
```

Everything a comparison's analysis reads.

## `ComparisonReport`

```python
class ComparisonReport(*, next_step: typing.Literal['ship', 'try_live', 'run_more', 'drop'] | None = None, best_setup: <class 'str'>, summary: typing.Annotated[str, MinLen(min_length=1)], ranking: typing.Annotated[list[fact.core.comparison_data.RankedSetup], MinLen(min_length=1)], report: typing.Annotated[str, MinLen(min_length=1)]) -> None
```

An analysis run's `report` output on a comparison: the setups ranked, and one next step.

## `ExperimentData`

```python
class ExperimentData(*, project: <class 'str'>, experiment: <class 'str'>, description: <class 'str'> = '', declared: <class 'bool'> = True, variants: dict[str, float] = <factory>, scorers: list[str] = <factory>, arms: list[fact.core.experiment_stats.ArmSummary] = <factory>, runs: list[fact.core.experiment_stats.ArmRun] = <factory>, transcripts: list[fact.core.experiment_stats.TranscriptSample] = <factory>, unscored: dict[str, int] = <factory>) -> None
```

Everything an analysis reads: the experiment's declaration, its arms, its exposed runs and sampled transcripts.

## `ExperimentReport`

```python
class ExperimentReport(*, recommendation: typing.Literal['continue', 'ship', 'drop'], confidence: typing.Literal['directional', 'moderate', 'strong'], summary: typing.Annotated[str, MinLen(min_length=1)], report: typing.Annotated[str, MinLen(min_length=1)]) -> None
```

An analysis run's `report` output: what changed, how sure it is and what it recommends.

## `GateDecision`

An enum: `APPROVE` (`'approve'`), `REJECT` (`'reject'`)

Enum where members are also (and must be) strings

## `Harness`

```python
class Harness(*, command: typing.Annotated[tuple[str, ...], MinLen(min_length=1)], environment: dict[str, str | fact.core.harness_spec.Secret] = <factory>, arguments: tuple[str, ...] = (), model: str | None = None, provider: typing.Annotated[str | None, MinLen(min_length=1), MaxLen(max_length=100)] = None, tools: tuple[str, ...] = (), capabilities: frozenset[str] = frozenset(), label: str | None = None, icon: typing.Annotated[str | None, _PydanticGeneralMetadata(pattern='^[a-z][a-z0-9-]*$')] = None, sign_ins: tuple[fact.core.harness_spec.Secret | fact.core.harness_spec.LoginFile, ...] = ()) -> None
```

One harness value: `command` (an argument list) run in the sandbox by the harness protocol, with `environment`.

`arguments` are added to the agent CLI's own, `model` is the model it asks for (None: its default), `provider` who
serves it, recorded and shown on the step (None: nothing said; it changes nothing the harness runs), `tools` are the
only tools its sessions get (empty: every tool), and `capabilities` what it declares it can do (`resume`). `label`
and `icon` say how a chat's model picker shows it ("Claude Code", `claude`); None: its name, and a generic icon.
`sign_ins` are the ways it can sign in, the preferred (a subscription) first: a session uses the first the machine
holds, a secret given in the variable of its name; empty, its `environment` holds all it needs.

Members:

- `can`: `def (self, capability: str) -> bool`
- `cli`: `property -> str`
- `name`: `property -> str`
- `same_harness`: `def (self, other: Harness) -> bool`. Whether `other` runs the same harness command, so it can resume this one's session (another model, maybe).
- `secret_names`: `def (self) -> list[str]`. Return the secrets it needs, by name, sorted: its environment's, and of its sign-ins the first secret.
- `shown_as`: `property -> str`

## `HarnessChooser`

```python
class HarnessChooser(*args, **kwargs)
```

An async function of the run that returns the harness of the session about to start (`harness=`).

## `Interactive`

```python
class Interactive(label: str, *, prompt: str | None = None, output: type[O] | None = None, writes: bool = True, harness: Harness | HarnessChooser | None = None, paths: Sequence[str] | None = None, chat_paths: bool = False, check: Script[Any, Any] | None = None, commit_label: str = 'Commit plan', choices: Mapping[str, Harness] | None = None, discusses_first: bool = False, description: str | None = None, folded: bool = False, hidden_until_started: bool = False) -> None
```

A conversation between a person and an agent on `.fact/prompts/<prompt>.md`, until the person finishes it.

Each turn resumes the same session, so its harness (`harness`, else the workflow's) must declare `resume`. It may be
`first_usable([...])`, each of which must: the chat stays on the one it started on while its machine can use it.

`paths` limits what its turns may change, as `Agent(paths=...)` does: a turn that changed another path has its
clones restored to their heads at the turn's start and pushes nothing, and the person and the agent are told.
`chat_paths` limits them to what a chat may change instead: the project's planning paths, and `.fact/**` of its home,
which its commit opens as a PR of its own (`fact.sdk.interactive_fact`).
`check`, a `Script` the workflow declares as a stage too, runs after each turn (its checkpoint done): whether it
passed is on the session's status, and a commit is refused until the last one passed (instead of the agent saying
its plan is complete). With `chat_paths` it runs after a turn that changed `.fact/` alone, and a commit needs both.
`commit_label` names the commit to the person (`Commit plan`, an editing session's `Open PR`).

`discusses_first`: the chat starts as a discussion, whose turns may change no file at all (one that did is undone and
pushes nothing), with no check and no commit, and may end as one. The person's `change` (an ending of the chat's,
`fact.core.gates.SessionActionType.CHANGE`) makes `paths`, `check` and the commit hold from its own turn on.

`choices` offers the person several harnesses by name, the first the default, instead of one `harness`
(`fact.sdk.interactive_choices`): each must declare `resume`.

Members:

- `asks`: `attribute: bool`
- `call`: `async def (self, run: Run, *args: Any, **kwargs: Any) -> Any`. Run the step; a runner configuration error a slot of it raises waits for a person's fix, then it runs again.
- `entries`: `def (self) -> list[ManifestStage]`. Return the manifest entries this declaration adds.
- `entry_id`: `property -> str`
- `id`: `property -> str`
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_resume`: `attribute: bool`
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `place`: `attribute: StagePlace`
- `prompt`: `property -> str`
- `run_on`: `async def (self, run: Run, context: str = '', *, apply: Apply[O] | None = None, commit: Commit[O] | None = None) -> O | None`. Converse until Finish (or `commit`, a planning session's); return the last output. Apply runs `apply`.
- `shares_stages`: `attribute: bool`

## `MissingSecretError`

```python
class MissingSecretError(names: Iterable[str], needed_by: str = 'a step') -> None
```

A step needs secrets the machine does not hold: their names, never a value, and `needed_by`, what needs them.

Members:

- `add_note`: `attribute: method_descriptor`. Add a note to the exception
- `args`: `attribute: getset_descriptor`
- `with_traceback`: `attribute: method_descriptor`. Set self.__traceback__ to tb and return self.

## `NotificationChat`

```python
class NotificationChat(*, label: typing.Annotated[str, MinLen(min_length=1), MaxLen(max_length=40)], message: typing.Annotated[str, MinLen(min_length=1), MaxLen(max_length=16000)]) -> None
```

A chat a notification offers to start: its button's name, and the first message, sent with the click.

The message is sent as the person's own: write in it keys and fixed words, never text an agent wrote.

## `PRDescription`

```python
class PRDescription(*, title: <class 'str'>, body: <class 'str'>) -> None
```

A PR's title and body, as the `describe` slot wrote them; the framework adds its footer to the body.

## `Proposal`

```python
class Proposal(*, create: list[fact.core.proposal.ProposedTask] = <factory>, edit: list[fact.core.proposal.TaskEdit] = <factory>, subject: fact.core.plan_subjects.SubjectFate | None = None, answer: fact.core.plan_subjects.TaskAnswer | None = None, commit_title: typing.Annotated[str | None, MaxLen(max_length=256), _PydanticGeneralMetadata(pattern='^\\S[^\\r\\n]*$')] = None, decisions: list[typing.Annotated[str, FieldInfo(annotation=NoneType, required=True, metadata=[MaxLen(max_length=500), _PydanticGeneralMetadata(pattern='^\\S[^\\r\\n]*$')])]] = <factory>, gate_answer: fact.core.gates.ProposedAnswer | None = None, close: list[fact.core.plan_closes.TaskClose] = <factory>, fact_pr: fact.core.fact_pr.FactPR | None = None, ending: fact.core.results_endings.ProposedEnding | None = None) -> None
```

The tasks to create, edit and close; every ref it names is one of its tasks, with no cycle.

Members:

- `has_plan`: `property -> bool`
- `ordered`: `def (self) -> list[ProposedTask]`. Return the tasks to create, each after its parent and dependencies of the proposal, else in list order.

## `ProposedAnswer`

```python
class ProposedAnswer(*, decision: <enum 'GateDecision'>, instructions: typing.Annotated[str, MaxLen(max_length=4000)] = '') -> None
```

The answer a gate's chat proposes: its decision and the instructions for the run.

The person edits it and sends it as their own answer, its instructions the answer's note (`GateAnswer.note`), or
commits it with the plan it goes with (`Proposal.gate_answer`).

## `RefusedCredentialError`

```python
class RefusedCredentialError(harness: str, detail: str) -> None
```

The provider refused the credential `harness` signed in with, or found none; `detail` is what it said.

Members:

- `add_note`: `attribute: method_descriptor`. Add a note to the exception
- `args`: `attribute: getset_descriptor`
- `with_traceback`: `attribute: method_descriptor`. Set self.__traceback__ to tb and return self.

## `ResultsAnswer`

```python
class ResultsAnswer(*, ending: fact.core.results_endings.ProposedEnding | None = None, title: str | None = None, body: <class 'str'> = '') -> None
```

What a results chat's agent answers beside its reply: the ending it proposes, then the PR of its change.

Members:

- `commit_refusal`: `def (self) -> str | None`. Say why Open PR cannot take it; None when it can.

## `Review`

```python
class Review(*, criteria: list[fact.core.activity_inputs.CriterionResult] = <factory>, findings: list[fact.sdk.review.Finding] = <factory>) -> None
```

What the review session answered: each acceptance criterion met or not, and its findings.

Members:

- `blocking`: `property -> list[Finding]`
- `needs_changes`: `property -> bool`
- `unmet`: `property -> list[CriterionResult]`

## `RunMachine`

```python
class RunMachine()
```

A run, as a harness chooser gets it: it asks the machine that holds the run's workspace what it has.

`run.input` is the run's input, its `task` included.

Members:

- `can_use_harness`: `async def (self, harness: Harness) -> bool`. Whether the machine can run `harness`: its CLI is installed and one of its sign-ins is there.
- `has_secret`: `async def (self, name: str) -> bool`. Whether the machine holds the secret `name`: in its pool's env file, the runner's `.env` or its environment.

## `RunOutcome`

An enum: `SUCCEEDED` (`'succeeded'`), `NOTHING_TO_DO` (`'nothing_to_do'`), `FAILED` (`'failed'`), `NEEDS_HUMAN` (`'needs_human'`), `STOPPED` (`'stopped'`)

How a run ended, whatever its workflow; what it produced is in its outputs (`OutputType`).

## `RunResult`

```python
class RunResult(*, outcome: <enum 'RunOutcome'>, prs: list[fact.core.types.PRRef] = <factory>, summary: <class 'str'> = '', outputs: list[fact.core.types.RunOutput] = <factory>, end: fact.core.run_end.RunEnd | None = None) -> None
```

How a run ended: a generic outcome, the outputs its steps recorded, and a summary (cut to fit a payload).

`end` says, as data, which stage ended a `needs_human` run and how (`RunEnd`), when the framework's loop knows.

## `RunnerConfigurationError`

```python
class RunnerConfigurationError(message: str = '') -> None
```

The machine a run is on is not set up for the work it was given, such as a deploy key it lacks.

Raise it, or a subclass of your own, from a workflow. fact pauses the run's pool until a person resumes it, tells the
project's admins the message once, and then runs `steps()` again from its start (or the step whose slot raised it), on
the project's next pool that can take the run or on this one once resumed, so check what the machine needs before the work that needs it. The run does not fail and its task is not held. The message
says what is missing and how to fix it, never a secret's value; fact adds the machine's name.

Members:

- `add_note`: `attribute: method_descriptor`. Add a note to the exception
- `args`: `attribute: getset_descriptor`
- `with_traceback`: `attribute: method_descriptor`. Set self.__traceback__ to tb and return self.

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

- `analysed_comparison`: `async def (self) -> ComparisonData | None`. Read the comparison the analysis task names (fact's built-in `analyze`); None when it names an experiment.
- `analysed_experiment`: `async def (self) -> ExperimentData`. Read the experiment the analysis task names (fact's built-in `analyze`): its exposed runs per arm, transcripts.
- `answer_gate`: `def (self, answer: GateAnswer) -> None`. Answer an open gate: approve or reject, with a note. The validator refuses any other gate id.
- `checkout`: `async def (self, target: ScoreTarget) -> CheckedOut`. Put the workspace at `target`'s result, set up once for the batch; return each repository's head and base.
- `commit_plan`: `async def (self, proposal: Proposal) -> ApplyResult | str`. Commit a planning session's plan: `await self.chat(commit=self.commit_plan)` (`fact.sdk.planning`).
- `commit_pr`: `async def (self, description: PRDescription) -> str`. Commit an editing session by opening its work branch as a PR: `await self.edit(commit=self.commit_pr)`.
- `experiment`: `async def (self, name: str) -> Assignment | None`. Return the run's variant of experiment `name` (its name and payload), or None for the default.
- `fact_docs`: `attribute: ClassVar[bool]`
- `fact_run`: `attribute: cached_property`
- `fact_steps`: `async def (self) -> RunResult | None`. Read the targets, run `steps()` and write the scores it returned (the framework's, never overridden).
- `gate`: `async def (self, stage: Stage | str, details: dict[str, Any] | None = None, *, approve: str | None = None, decline: str | None = None) -> GateAnswer`. Open a gate at `stage`, a choice for a person, and wait for their answer (`fact.sdk.human`).
- `github_event`: `def (self, event: GitHubEvent) -> None`. Wake a wait on the event's PR or issue (a webhook delivery): it reads GitHub now (`fact.sdk.wakes`).
- `harness`: `attribute: ClassVar[Harness | HarnessChooser | None]`
- `input`: `property -> RunInput`
- `instruct`: `def (self, instruction: SteeringInstruction) -> None`. Take a person's instruction: the running agent session gets it where its harness can, else the next one.
- `light_workspace`: `attribute: ClassVar[bool]`
- `manifest`: `classmethod () -> list[dict[str, Any]]`. Return the stage manifest as plain data.
- `merged_by_fact`: `property -> bool`
- `nothing_to_change`: `property -> str | None`
- `notify`: `async def (self, title: str, body: str = '', *, link: str | None = None, severity: NoticeSeverity = 'info', icon: NotificationIcon | None = None, chat: NotificationChat | None = None) -> None`. Tell a person something worth telling: a notification in the project's Inbox, until it is read.
- `notify_end`: `attribute: ClassVar[bool]`
- `planning`: `attribute: ClassVar[bool]`
- `prs`: `property -> list[PRRef]`
- `record_report`: `async def (self, report: ExperimentReport | ComparisonReport) -> None`. Record an experiment's or a comparison's report as the run's `report` output (fact's built-in `analyze`).
- `rework`: `async def (self, context: str) -> Review | None`. Rework the change as a review asked (`context`, from its `review_reply` session), before `ChangeSet` pushes it.
- `sandbox`: `attribute: ClassVar[str | None]`
- `sandbox_args`: `attribute: ClassVar[tuple[str, ...]]`
- `scorer_spec`: `attribute: ClassVar[ScorerSpec | None]`
- `send_message`: `def (self, action: SessionAction) -> SessionAck`. Act in the interactive step the run is in: send, edit, commit, apply or finish (`fact.sdk.interactive`).
- `slot_granted`: `def (self, pool: GrantedPool) -> None`. `start_next` gave the run, asking for a slot, one of `pool`'s: it goes on there (`fact.sdk.slots`).
- `stage_manifest`: `attribute: tuple`
- `started_by_person`: `property -> bool`
- `status`: `def (self) -> WorkflowStatus`
- `steps`: `async def (self) -> dict[str, Scores]`. Score `self.targets`: return the scores of each run scored, by run id.
- `targets`: `property -> list[ScoreTarget]`
- `task_name`: `property -> str`
- `write_results`: `async def (self) -> None`. Write the runs a results chat is about, and their transcripts, in its workspace (fact's built-in `results`).
- `write_tasks`: `async def (self, proposal: Proposal) -> ApplyResult`. Write a proposal's tasks through the project's task source.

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
class Script(label: str, *, run: Sequence[str], input: type[I] | None = None, output: type[O] | None = None, max_duration: timedelta | str | None = None, workspace: bool = True, writes: bool = True, external: bool = False, dry: DrySetting = None, env: Mapping[str, str | Secret] | None = None, description: str | None = None, folded: bool = False, hidden_until_started: bool = False) -> None
```

A command of the project's repository, run in the run's runner by the step protocol.

`O` is what a call returns: the `output` model, None for a script that declares none.

Members:

- `asks`: `attribute: bool`
- `call`: `async def (self, run: Run, *args: Any, **kwargs: Any) -> Any`. Run the step; a runner configuration error a slot of it raises waits for a person's fix, then it runs again.
- `dry_output`: `def (self) -> O | None`. Return the output a dry run gets instead of running it (`dry=<output>`), validated against `output`.
- `entries`: `def (self) -> list[ManifestStage]`. Return the manifest entries this declaration adds.
- `entry_id`: `property -> str`
- `id`: `property -> str`
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `parse`: `def (self, step: StepResult) -> tuple[O | None, StepResult]`. Validate a passed step's result against `output`; one that does not match makes the step `failed_error`.
- `place`: `attribute: StagePlace`
- `run_on`: `async def (self, run: Run, value: I | dict[str, Any] | None = None) -> O`. Run the script on `value` (the `input` model) and return its result as the `output` model, None without one.
- `shares_stages`: `attribute: bool`
- `step`: `async def (self, run: Run, data: dict[str, Any]) -> tuple[O | None, StepResult]`. Run one attempt on `data` (the input as JSON data) and return its result, validated, with the step.

## `Secret`

```python
class Secret(*, secret: typing.Annotated[str, _PydanticGeneralMetadata(pattern='^[A-Za-z_][A-Za-z0-9_]*$')]) -> None
```

A secret by its name: the runner fills it from its pool's environment (`.env`, the project's Actions secrets).

## `Stage`

```python
class Stage(label: str, executor: StepExecutor, *, loops_to: Stage | str | None = None, id: str | None = None, description: str | None = None, folded: bool = False, hidden_until_started: bool = False) -> None
```

A stage declaration: a label, its executor and the stage it loops back to; its id is the attribute it is assigned to.

`needs_workspace`: the stage runs in the run's workspace, so the workspace's lifecycle stages come before the
first one that does; `needs_runner`: it runs in the run's runner without a checkout, so only the stages that
prepare the runner's workspace come before it. A library stage (in a `StageGroup`) passes its `id`. `description`:
one sentence saying what the step does.

`folded`: it is in no view, its steps belong to the step they follow; that step shows its warnings, and one that
ended the run by not passing shows as a step of its own. `hidden_until_started`: it shows only once it ran, as an
alternative path off the stage declared before it (with none before it at all, it is an ordinary stage).

Members:

- `asks`: `attribute: bool`
- `entries`: `def (self) -> list[ManifestStage]`. Return the manifest entries this declaration adds.
- `entry_id`: `property -> str`
- `id`: `property -> str`
- `name_if_unnamed`: `def (self, stage_id: str) -> bool`. Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it.
- `needs_runner`: `attribute: bool`
- `needs_workspace`: `attribute: bool`
- `place`: `attribute: StagePlace`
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
class TaskInfo(*, key: <class 'str'>, source: typing.Literal['github', 'internal'], title: <class 'str'>, body: <class 'str'> = '', labels: tuple[str, ...] = (), type: typing.Literal['feature', 'chore', 'bug'] = 'feature', complexity: typing.Literal['trivial', 'standard', 'complex'] = 'standard', priority: typing.Literal['urgent', 'high', 'medium', 'low'] = 'medium', state: typing.Literal['needs_human', 'running', 'idea', 'ready', 'blocked', 'planned', 'closed'] = 'ready', parent: str | None = None, trigger: typing.Literal['scheduler', 'manual', 'plan', 'restart'] = 'scheduler') -> None
```

What a project hook knows of a task: the `route` hook's input.

## `Workflow`

```python
class Workflow()
```

Base class for project workflows: the Temporal handlers, the run's state, gates, and the `rework` hook.

Members:

- `analysed_comparison`: `async def (self) -> ComparisonData | None`. Read the comparison the analysis task names (fact's built-in `analyze`); None when it names an experiment.
- `analysed_experiment`: `async def (self) -> ExperimentData`. Read the experiment the analysis task names (fact's built-in `analyze`): its exposed runs per arm, transcripts.
- `answer_gate`: `def (self, answer: GateAnswer) -> None`. Answer an open gate: approve or reject, with a note. The validator refuses any other gate id.
- `commit_plan`: `async def (self, proposal: Proposal) -> ApplyResult | str`. Commit a planning session's plan: `await self.chat(commit=self.commit_plan)` (`fact.sdk.planning`).
- `commit_pr`: `async def (self, description: PRDescription) -> str`. Commit an editing session by opening its work branch as a PR: `await self.edit(commit=self.commit_pr)`.
- `experiment`: `async def (self, name: str) -> Assignment | None`. Return the run's variant of experiment `name` (its name and payload), or None for the default.
- `fact_docs`: `attribute: ClassVar[bool]`
- `fact_run`: `attribute: cached_property`
- `fact_steps`: `async def (self) -> RunResult | None`. Run what the lifecycle runs: `steps()` (a scorer's also writes the scores it returns, `fact.sdk.scorers`).
- `gate`: `async def (self, stage: Stage | str, details: dict[str, Any] | None = None, *, approve: str | None = None, decline: str | None = None) -> GateAnswer`. Open a gate at `stage`, a choice for a person, and wait for their answer (`fact.sdk.human`).
- `github_event`: `def (self, event: GitHubEvent) -> None`. Wake a wait on the event's PR or issue (a webhook delivery): it reads GitHub now (`fact.sdk.wakes`).
- `harness`: `attribute: ClassVar[Harness | HarnessChooser | None]`
- `input`: `property -> RunInput`
- `instruct`: `def (self, instruction: SteeringInstruction) -> None`. Take a person's instruction: the running agent session gets it where its harness can, else the next one.
- `light_workspace`: `attribute: ClassVar[bool]`
- `manifest`: `classmethod () -> list[dict[str, Any]]`. Return the stage manifest as plain data.
- `merged_by_fact`: `property -> bool`
- `nothing_to_change`: `property -> str | None`
- `notify`: `async def (self, title: str, body: str = '', *, link: str | None = None, severity: NoticeSeverity = 'info', icon: NotificationIcon | None = None, chat: NotificationChat | None = None) -> None`. Tell a person something worth telling: a notification in the project's Inbox, until it is read.
- `notify_end`: `attribute: ClassVar[bool]`
- `planning`: `attribute: ClassVar[bool]`
- `prs`: `property -> list[PRRef]`
- `record_report`: `async def (self, report: ExperimentReport | ComparisonReport) -> None`. Record an experiment's or a comparison's report as the run's `report` output (fact's built-in `analyze`).
- `rework`: `async def (self, context: str) -> Review | None`. Rework the change as a review asked (`context`, from its `review_reply` session), before `ChangeSet` pushes it.
- `sandbox`: `attribute: ClassVar[str | None]`
- `sandbox_args`: `attribute: ClassVar[tuple[str, ...]]`
- `send_message`: `def (self, action: SessionAction) -> SessionAck`. Act in the interactive step the run is in: send, edit, commit, apply or finish (`fact.sdk.interactive`).
- `slot_granted`: `def (self, pool: GrantedPool) -> None`. `start_next` gave the run, asking for a slot, one of `pool`'s: it goes on there (`fact.sdk.slots`).
- `stage_manifest`: `attribute: ClassVar[tuple[ManifestStage, ...]]`
- `started_by_person`: `property -> bool`
- `status`: `def (self) -> WorkflowStatus`
- `steps`: `async def (self) -> RunResult | None`. Run the project's graph: return None once done, or a `RunResult` to end the run another way.
- `task_name`: `property -> str`
- `write_results`: `async def (self) -> None`. Write the runs a results chat is about, and their transcripts, in its workspace (fact's built-in `results`).
- `write_tasks`: `async def (self, proposal: Proposal) -> ApplyResult`. Write a proposal's tasks through the project's task source.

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
tool. It signs in with `secret("CLAUDE_CODE_OAUTH_TOKEN")`, a subscription, else `secret("ANTHROPIC_API_KEY")`; an
`env` setting either variable, or `ANTHROPIC_AUTH_TOKEN` (another endpoint's), signs in with that. It declares `resume`,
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
your own: `["-c", 'sandbox_mode="workspace-write"']`). It signs in with a ChatGPT plan's login, the runner home's
`codex/auth.json`, else `secret("CODEX_API_KEY")`; an `env` setting that variable signs in with it. A session it
saved resumes in a fresh workspace, so it declares `resume`.

## `comparison_context`

```python
def comparison_context(data: ComparisonData) -> str
```

Return what the analysis agent reads about the comparison, as markdown.

## `first_usable`

```python
def first_usable(harnesses: Iterable[Harness]) -> HarnessChooser
```

Return the chooser that takes, for each session, the first of `harnesses` its machine can use: Opus, else Codex.

A run of its workflow goes only to a runner pool that has one of them. On a machine that can use none, the session
starts on the first and ends with the runner configuration error that names what it lacks.

## `harness`

```python
def harness(*, command: Iterable[str], env: Mapping[str, str | Secret] | None = None, args: Iterable[str] = (), model: str | None = None, provider: str | None = None, tools: Iterable[str] = (), capabilities: Iterable[str] = (), label: str | None = None, icon: str | None = None, sign_ins: Iterable[Secret | LoginFile] = ()) -> Harness
```

Return a harness of your own: `command` runs in the sandbox by the harness protocol (`fact.core.harness_protocol`).

`provider` names who serves `model`, which the step records and shows beside it; the command is not told.

`label` and `icon` are how a chat's model picker shows it (`Interactive(choices=...)`): its name and a generic icon
when unset; `icon` names one the UI draws (`claude`, `openai`), an unknown name the generic one.

`capabilities` are what it declares it can do: `resume` lets an interactive step, a question's answer and a
retried session resume the session it started; `live_session` asks it to keep an interactive step's agent alive
between turns (`HarnessRequest.keep_alive_s`, `fact.core.live_sessions`); `steer` gives every other session a
person's instructions while it runs (`fact.core.harness_protocol.STEERING_ENV`); `prepare`, with `live_session`,
lets a chat start its agent while the person types (`HarnessRequest.prepare`).

`sign_ins` are the ways it can sign in, the preferred first: a session gets the first secret the machine holds, in
the variable of its name, and the others empty. A secret of `env` is always needed.

## `pi`

```python
def pi(*, provider: str | None = None, model: str | None = None, tools: Iterable[str] = (), args: Iterable[str] = (), env: Mapping[str, str | Secret] | None = None) -> Harness
```

Return Pi, the harness fact ships as `fact-harness pi`, on `provider`'s `model` (Pi's names: `openrouter`, ...).

With neither, it runs `openrouter/auto-code` on `openrouter`: OpenRouter's router for coding agents, which picks a
model for each request within the models and the cost tier set in the OpenRouter account. One without the other is a
`TypeError`.

`tools` are the only tools its sessions get, in Pi's names (`read`, `grep`, `find`, `ls`, `edit`, `write`, `bash`);
empty, Pi's defaults. `env` is added to its own: for a provider in `PI_PROVIDER_KEYS` the key Pi reads, as the
secret of the same name (`secret("OPENROUTER_API_KEY")`); any other provider's key goes in `env`. It declares
`resume` and `instructions` (appended to Pi's system prompt; a skill runs as `/skill:<name>`).

## `ranking_problem`

```python
def ranking_problem(report: ComparisonReport, data: ComparisonData) -> str | None
```

Return why the report does not fit what was compared; None when it ranks each setup once, consistently.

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

Return a reference to the secret `name` of the runner pool's environment, for a harness's or a `Script`'s `env`.

## `untrusted_block`

```python
def untrusted_block(source: str, text: str, max_bytes: int | None = None, *, tail: bool = False) -> str
```

Wrap untrusted `text` in the untrusted-data block, after a line saying where it came from (`source`).

The text cannot end the block early: every delimiter in it, and in `source` (which may carry a CI job's name), is
escaped. With `max_bytes`, the text is cut (`cut_text`, `tail`: keep its end) so the whole block fits; never cut
the block itself afterwards, which would drop its closing delimiter.

## `workflow`

```python
def workflow(name: str) -> Callable[[type[W]], type[W]]
```

Make a `FactWorkflow` subclass the workflow `name`: Temporal's `workflow.defn`, with the framework's run method.

The run method runs the lifecycle around the class's `steps()` (`fact.sdk.lifecycle`); a class defining its own
`run` is refused, as the framework owns the run.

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
      "$defs": {
        "NotificationChat": {
          "description": "A chat a notification offers to start: its button's name, and the first message, sent with the click.\n\nThe message is sent as the person's own: write in it keys and fixed words, never text an agent wrote.",
          "properties": {
            "label": {
              "maxLength": 40,
              "minLength": 1,
              "title": "Label",
              "type": "string"
            },
            "message": {
              "maxLength": 16000,
              "minLength": 1,
              "title": "Message",
              "type": "string"
            }
          },
          "required": [
            "label",
            "message"
          ],
          "title": "NotificationChat",
          "type": "object"
        },
        "NotificationSeverity": {
          "enum": [
            "info",
            "warning",
            "error"
          ],
          "title": "NotificationSeverity",
          "type": "string"
        }
      },
      "description": "A notification a workflow (`self.notify`) or a step of it (a `Script`'s `notify` event) sends a person.",
      "properties": {
        "body": {
          "default": "",
          "title": "Body",
          "type": "string"
        },
        "chat": {
          "anyOf": [
            {
              "$ref": "#/$defs/NotificationChat"
            },
            {
              "type": "null"
            }
          ],
          "default": null
        },
        "icon": {
          "anyOf": [
            {
              "enum": [
                "info",
                "warning",
                "error",
                "done",
                "pull_request",
                "tasks",
                "idea",
                "experiment",
                "cost",
                "time",
                "checks",
                "secret"
              ],
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Icon"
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
        "severity": {
          "$ref": "#/$defs/NotificationSeverity",
          "default": "info"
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
            "ending",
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
    },
    "usage": {
      "additionalProperties": false,
      "description": "What one call of a model used, as the script that made it reports it (a `usage` event).\n\n`tokens_in` is every prompt token, the cache counts part of it, as in `fact.core.types.Usage`. A call without a\n`cost_usd` has an unknown cost, never 0. A field it does not know is refused: a misspelled cost would be lost.",
      "properties": {
        "cache_read_tokens": {
          "default": 0,
          "minimum": 0,
          "title": "Cache Read Tokens",
          "type": "integer"
        },
        "cache_write_tokens": {
          "default": 0,
          "minimum": 0,
          "title": "Cache Write Tokens",
          "type": "integer"
        },
        "cost_usd": {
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
          "title": "Cost Usd"
        },
        "model": {
          "maxLength": 100,
          "minLength": 1,
          "title": "Model",
          "type": "string"
        },
        "tokens_in": {
          "minimum": 0,
          "title": "Tokens In",
          "type": "integer"
        },
        "tokens_out": {
          "default": 0,
          "minimum": 0,
          "title": "Tokens Out",
          "type": "integer"
        }
      },
      "required": [
        "model",
        "tokens_in"
      ],
      "title": "ModelCall",
      "type": "object"
    }
  },
  "exit_codes": {
    "needs_human": 2,
    "passed": 0
  }
}
```
