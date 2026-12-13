"""
The inputs of the factory's activities and the literals they carry: small, frozen and JSON-serializable.

Re-exported by `fact.core.activity_contract`, which names the activities and declares how each one runs.
"""

from datetime import datetime
from typing import Any, Literal

from fact.core.conversation import StepInstruction
from fact.core.enums import (
    NotificationSeverity,
    NotificationType,
    RunOutcome,
    StepExecutor,
    StepOutcome,
)
from fact.core.gates import GateDecision
from fact.core.harness_spec import Harness
from fact.core.run_end import RunEnd
from fact.core.turn_timings import TurnTimings
from fact.core.types import (
    MergeMethod,
    PRRef,
    RepoCheckout,
    RunOutput,
    Task,
    WorkspaceHandle,
)
from pydantic import BaseModel, ConfigDict, Field

# `fact_check` is the framework's: `fact.sdk.check` on the home repository's `.fact/`, added when the change touches it
Check = Literal["lint", "test", "build", "setup", "fact_check"]
# a change in a run that the task's source hears of through `report_status` (`fact.core.tasks.events`)
TaskEvent = Literal[
    "run_started",
    "gate_opened",
    "gate_answered",
    "prs_opened",
    "merged",
    "completed",
    "closed",
    "stopped",
    "needs_human",
    "pr_opened",
    "nothing_to_do",
]
# how `merge_change_set` ended: `out_of_date` when GitHub refused because the branch conflicts with or is behind its
# base (`mergeable_state` `dirty` or `behind`), which a merge of the base fixes; `refused` for anything else
MergeResult = Literal["merged", "out_of_date", "refused"]


class _Input(BaseModel):
    model_config = ConfigDict(frozen=True)


class AgentStepInput(_Input):
    run_id: str
    stage_id: str
    attempt: int
    handle: WorkspaceHandle
    task: Task
    prompt_name: str  # `.fact/prompts/<prompt_name>.md` in the home repository
    context: str = ""  # `$context` in the prompt, such as failing check output
    # what the session runs with (`fact.sdk.harness`): its command, environment (secrets by name, never their values),
    # arguments, model, tools and capabilities, the step's own, else its workflow's, else the SDK's default
    harness: Harness
    max_turns: int | None = None  # None: the harness's own limit
    permission_mode: str | None = None  # None: the harness's default
    home_repo: str | None = None  # full name in `handle.repos` holding `.fact/`; None: the first repository
    resume_session_id: str | None = None  # resume this session with the resume prompt; `context` says why
    handoff_ref: str | None = None  # artifact key of the task's last run's handoff note, in the task block
    writes: bool = True  # False: a branch head the session moved is a warning on its step (`Agent(writes=False)`)
    # with `resume_session_id`: `context` is the resumed session's prompt as is (a person's message in an interactive
    # step), not the resume prompt
    message: bool = False
    # properties added to the prompt's answer schema, as its `.schema.json` would (an interactive step's `reply` and
    # `output`): `{"properties": {...}, "required": [...], "$defs": {...}}`
    output_schema: dict[str, Any] | None = None
    # when the person's message was taken (workflow time): the step logs how long it took to its first answer
    message_at: datetime | None = None
    # an interactive turn on a harness declaring `live_session`: keep the agent alive this long after the turn (the
    # step's `idle_stop`), for the next turn to reach (`HarnessRequest.keep_alive_s`); None: a batch session
    keep_alive_s: float | None = None
    # the prompt and its schema come from the factory project's `.fact/prompts/` in the worker's own checkout, never
    # from the workspace: a run of the factory project works on another project's repository
    factory_prompts: bool = False
    # the session takes a person's instructions while it runs (a harness declaring `steer`, never an interactive
    # turn): the runner gives the harness `FACT_HARNESS_STEERING`, which `deliver_steering` appends to
    steering: bool = False
    # every instruction a person gave that this session gets in its context (`fact.core.conversation`), oldest first:
    # the step records them on its row (`steps.instructions`)
    instructions: list[StepInstruction] = Field(default_factory=list)


class DeliverSteeringInput(_Input):
    """A person's instruction for the running session of agent step `stage_id` at `attempt` (`deliver_steering`)."""

    run_id: str
    handle: WorkspaceHandle
    stage_id: str
    attempt: int
    steering_id: str
    text: str  # the user message the session gets, as it is


class SteeringDeliveredInput(_Input):
    """Which instructions the session of agent step `stage_id` at `attempt` took (`steering_delivered`)."""

    run_id: str
    handle: WorkspaceHandle
    stage_id: str
    attempt: int


class StepInstructionsInput(_Input):
    """
    Every instruction an agent step's session received, its context's and those delivered while it ran, oldest first.

    The workflow records them on the step's row (`steps.instructions`) once the step ended, replacing the ones the step
    recorded at its start (`AgentStepInput.instructions`). `step_id` is the row (`StepResult.outputs["step_id"]`).
    """

    run_id: str
    step_id: str
    instructions: list[StepInstruction]


class ShellStepInput(_Input):
    run_id: str
    stage_id: str
    attempt: int
    handle: WorkspaceHandle
    repo: str  # full name, a key of `handle.repos`
    check: Check
    timeout_s: float = 900.0  # for the whole check, all commands together


class ScriptStepInput(_Input):
    """
    A project `Script` step: run `argv` in the runner by the step protocol (`worker/README.md`, Step protocol).

    `repo` is the clone it runs in (a key of `handle.repos`); None runs it without a checkout, in the step's own
    folder of the workspace. `input` is the step's input as JSON data, written to the file `FACT_INPUT` names.
    `project` and `task` are the run's, filled by the SDK and never by the workflow: with the run, stage and attempt
    they make the run context the worker writes to the file `FACT_CONTEXT` names (`fact.core.step_protocol`).
    """

    run_id: str
    stage_id: str
    attempt: int
    project: str
    task: Task
    handle: WorkspaceHandle
    argv: list[str] = Field(min_length=1)
    input: dict[str, Any] = Field(default_factory=dict)
    repo: str | None = None
    timeout_s: float = 900.0
    wants_result: bool = True  # the step declares an output: a pass without a result in `FACT_RESULT` fails
    name: str | None = None  # the step's name in the UI: its label
    writes: bool = True  # False: a branch head the script moved is a warning on its step (`Script(writes=False)`)


class StepOutcomeInput(_Input):
    """
    The workflow corrects what a step activity reported, after the step ended.

    A `Script` whose result does not match its output, or the tasks an Apply filed (`outputs.tasks`). `step_id` is the step's row (`StepResult.outputs["step_id"]`); `outputs` replace the row's, `error` saying why.
    Without `outcome` the row keeps its own. An interactive turn's `timings` join the outputs (`outputs.timings`) and
    are logged as one `interactive_turn_timing` event with the run's `project` (`fact.core.turn_timings`).
    """

    run_id: str
    step_id: str
    outcome: StepOutcome | None = None
    outputs: dict[str, Any] = Field(default_factory=dict)
    timings: TurnTimings | None = None
    project: str | None = None  # the run's, for the timing event


class StepNotice(_Input):
    """A notification a step asks fact to send a person (a `Script`'s `notify` event)."""

    title: str = Field(min_length=1, max_length=300)
    body: str = ""
    link: str | None = None


class CheckResult(_Input):
    """One check the run passed or failed, such as `lint` or `test`, for the PR description."""

    name: str
    outcome: StepOutcome
    summary: str = ""


class CriterionResult(_Input):
    """One acceptance criterion as the review session judged it, with its evidence, for the PR description."""

    text: str
    met: bool
    evidence: str = ""


class PushBranchInput(_Input):
    run_id: str
    handle: WorkspaceHandle
    repo: str  # full name, a key of `handle.repos`
    branch: str  # the branch the workspace checked out (`WorkspaceHandle.branches`); the only one this pushes
    default_branch: str  # never pushed
    attempt: int = 1  # of stage `push`: a CI fix or a review round pushes again as the next attempt


class CheckpointInput(_Input):
    """
    Push each repository's task branch that has commits the run has not pushed (`fact.worker.activities.checkpoint`).

    `repos` are the run's repositories (each pushed on the branch `handle.branches` names, never its default branch);
    `pushed_heads` every commit the run pushed so far. `attempt` is the attempt of stage `checkpoint` it records,
    when it pushes anything.

    `planning`: a planning run's checkpoint instead, which first commits what the clones hold, then pushes each work
    branch as above and records what it changes against the default branch (`outputs.changes`); nothing reaches the
    default branch before the session's commit (`LandPlanInput`).

    `allowed_paths`: the checkpoint of a step limited to these paths (`Agent(paths=...)`, globs matched whole,
    `fact.core.project_config.path_allowed`): before any push, a commit since `since` (full name -> the clone's head
    at the step's start) or an uncommitted or untracked file touching another path restores every clone to its head
    in `since` and pushes nothing (`CheckpointResult.outside`). Empty: no limit. With `planning` too (an AI edit's
    session, `.fact/**`): checked before the clones' changes are committed.

    `read_only`: the checkpoint of a step that may change no path at all (a `converse` session): as `allowed_paths`
    with none allowed, so any commit since `since` or any change to the clone's files is refused. With
    `since_trees` (full name -> the tree of the clone's files at the step's start, `worktree_states`) only what
    changed since that tree counts, and a refused clone gets those files back after its reset, so changes another
    step left uncommitted before it are kept. Not with `planning`.

    `wip`: the checkpoint of a step that ended without passing (`failed_error`, a stop, an interruption), this the
    message of the commit it first makes in each clone holding uncommitted work (tracked changes and untracked files
    `.gitignore` does not exclude), so that work is pushed too: `wip: <stage> #<attempt> ended <outcome>, uncommitted
    work`. Empty: commit nothing (a step that passed). Ignored with a limit (`allowed_paths`, `read_only`) or
    `planning`, and in a clone whose merge or rebase is stopped or whose head is not on its task branch.
    """

    run_id: str
    handle: WorkspaceHandle
    repos: list[RepoCheckout]
    pushed_heads: list[str] = Field(default_factory=list)
    attempt: int = 1
    planning: bool = False
    allowed_paths: list[str] = Field(default_factory=list)
    read_only: bool = False
    since: dict[str, str] = Field(default_factory=dict)
    since_trees: dict[str, str] = Field(default_factory=dict)
    wip: str = ""

    @property
    def limited(self) -> bool:
        """Whether the step's paths are limited: some paths only (`allowed_paths`), or none (`read_only`)."""
        return self.read_only or bool(self.allowed_paths)


class CheckpointResult(_Input):
    """
    What a checkpoint did: `pushed` (full name -> the commit pushed), empty when no repository had new commits.

    `recorded`: it recorded a `checkpoint` step. `foreign`: a repository's push was refused as not a fast-forward, the
    remote branch holding a commit this run did not push; it says which. `secret`: a repository's commits hold a secret
    the runner holds, so fact refused to push them (`fact.worker.push_check`); it says where, never the value. Either
    ends the run `needs_human`. `warning`: another push failure, after the
    retries, which leaves the run going. `dirty`: the repositories whose clone holds changes no commit has (staged,
    unstaged or untracked), which a teardown would lose. `wip`: the repositories whose pushed head (full name -> its
    SHA) is a commit of the uncommitted work `CheckpointInput.wip` asked for.

    A planning checkpoint only: `conflict` says which repository still has the merge of a commit (`land_plan`)
    stopped on a conflict in its clone, for the agent to resolve (nothing of that repository was pushed).

    With `allowed_paths` or `read_only`: `outside` lists, per repository, the paths outside them the step touched; non-empty, every
    clone was restored to its head at the step's start, nothing was pushed and `refused` says so.
    """

    pushed: dict[str, str] = Field(default_factory=dict)
    recorded: bool = False
    foreign: str | None = None
    secret: str | None = None
    warning: str | None = None
    refused: str | None = None
    conflict: str | None = None
    dirty: list[str] = Field(default_factory=list)
    outside: dict[str, list[str]] = Field(default_factory=dict)
    wip: dict[str, str] = Field(default_factory=dict)


class LandPlanInput(_Input):
    """
    Push a planning session's work branches for its commit's PRs: the first part of its commit (`land_plan`).

    Every clone of `repos` commits what it holds, fetches its default branch and merges it into the work branch
    (`handle.branches`); a conflict pushes nothing of any repository. Then each work branch that adds something to its
    default branch is pushed, fast-forward only, never forced; one that adds nothing is deleted on the remote. What
    the work changes is checked later, from GitHub's list of its PR's files (`open_plan_pr`), never here.
    `attempt` is the attempt of stage `land` it records.
    """

    run_id: str
    handle: WorkspaceHandle
    repos: list[RepoCheckout]
    attempt: int = 1


class LandPlanResult(_Input):
    """
    What `land_plan` did: `pushed` (full name -> the work branch's head fact pushed), the repositories to open PRs in.

    `branches`: full name -> the work branch pushed. `conflict`: a merge stopped on a conflict, by repository and its
    files, left in progress for the agent; nothing was pushed. `problem` says what stopped it, for the conversation;
    None when the branches were pushed.
    """

    pushed: dict[str, str] = Field(default_factory=dict)
    branches: dict[str, str] = Field(default_factory=dict)
    conflict: dict[str, list[str]] = Field(default_factory=dict)
    problem: str | None = None


class OpenPlanPRInput(_Input):
    """
    Open (or reuse) the PR of a planning session's work branch and check its files (`open_plan_pr`, control zone).

    The PR's files are read from GitHub's list, never from the workspace: a path no glob of `planning_paths` matches
    (`fact.core.project_config.planning_path_allowed`) refuses it. The PR's head on GitHub must be `head_sha`, the
    commit `land_plan` pushed. `attempt` is the attempt of stage `plan_pr` it records.
    """

    run_id: str
    repo: str  # full name
    branch: str  # the work branch, the PR's head
    head_sha: str  # what `land_plan` pushed
    title: str
    body: str
    planning_paths: list[str] = Field(default_factory=list)
    attempt: int = 1


class OpenPlanPRResult(_Input):
    """The PR, at the head its files were checked at (`pr.head_sha`); `outside`: the files refused; `problem`: why."""

    pr: PRRef | None = None
    outside: list[str] = Field(default_factory=list)
    problem: str | None = None


class MergePlanPRInput(_Input):
    """
    Squash-merge a planning PR as one commit `title`, only at `pr.head_sha`, then delete its branch (`merge_plan_pr`).

    `attempt` is the attempt of stage `merge_plan` it records.
    """

    run_id: str
    pr: PRRef
    branch: str
    title: str
    attempt: int = 1


class MergePlanPRResult(_Input):
    """The commit the default branch got (`merged`), or why GitHub refused the merge (`problem`)."""

    merged: str | None = None
    problem: str | None = None


class WorkspaceChangedInput(_Input):
    """
    Whether the run has a change (`workspace_changed`), in any clone of `repos`.

    A commit not on `origin/<default_branch>` (the PR's base; a resumed branch's commits count) or an uncommitted or
    untracked file.
    """

    handle: WorkspaceHandle
    repos: list[RepoCheckout]


class BranchHeadsInput(_Input):
    """
    Read the commit each clone of the workspace has checked out (`branch_heads`): a step's start, to restore it.

    The same input reads the tree of each clone's files as they are (`worktree_states`): uncommitted and untracked
    files included, ignored ones aside; a read-only step's start.
    """

    handle: WorkspaceHandle


class PostCostCommentInput(_Input):
    run_id: str
    prs: list[PRRef]  # each gets the run's cost comment, created or updated in place


class MergeChangeSetInput(_Input):
    run_id: str
    prs: list[PRRef]  # merged in this order, each only at its `head_sha`
    method: MergeMethod = "squash"  # the `ChangeSet` step's `merge_method`


class FactDirChangedInput(_Input):
    """Whether the change in clone `repo` touches `.fact/`: since its merge base with `origin/<default_branch>`."""

    handle: WorkspaceHandle
    repo: str  # full name, a key of `handle.repos`
    default_branch: str = "main"


class SyncBaseInput(_Input):
    run_id: str
    handle: WorkspaceHandle
    repos: list[RepoCheckout]  # each worktree in `handle.repos` merges `origin/<default_branch>` into its branch
    stage_id: str = "sync_base"
    attempt: int = 1
    verify_only: bool = False  # after a resolve session: conclude its merge, but never start a new one


class ManifestEntry(_Input):
    """One stage of a workflow's manifest (`fact.sdk.stages.ManifestStage`), as the run records it."""

    id: str
    label: str
    executor: StepExecutor
    loops_to: str | None = None  # the stage a failure here loops back to


class RunStartedInput(_Input):
    run_id: str
    worker_version: str | None = (
        None  # `<factory SHA[:12]>+<config version>`, the build id the run is pinned to; None: unversioned
    )
    # the workflow's stage manifest (`Workflow.manifest()`), stored on the run so it keeps the graph of its version
    manifest: list[ManifestEntry] | None = None


class RunFinishedInput(_Input):
    run_id: str
    outcome: RunOutcome
    end: RunEnd | None = None  # which stage ended a `needs_human` run and how, when the framework's loop knows


class RecordOutputInput(_Input):
    """A step recorded what the run produced, or how it changed: stored by `run_id` and `output.key`."""

    run_id: str
    output: RunOutput


class RunSlotInput(_Input):
    """
    The run gives its pool slot back before a long wait (`ask` False), or asks for one once it has work again (True).

    The activity returns whether the run holds a slot now: asking, it may still hold the one it never gave back.
    """

    run_id: str
    ask: bool
    past_cap: bool = False  # asking, a person waits on the run: it gets a slot at once, past its pool's cap


class GateOpenedInput(_Input):
    """A gate opened: its step (executor `gate`) starts waiting, and so does the run unless it goes on (`waits`)."""

    run_id: str
    stage_id: str
    attempt: int
    gate_id: str
    stage: str  # the gate's stage id, such as `needs_human`
    details: dict[str, Any] = Field(default_factory=dict)
    opened_at: datetime  # workflow time, so the step's wall time is the wait
    waits: bool = True  # False: a gate opened beside the run's other stages, which go on (the run is not `waiting`)


class GateAnsweredInput(_Input):
    """A gate answered: its step ends with the decision and the wait, and the run runs again (if it `waits`)."""

    run_id: str
    step_id: str | None  # from `record_gate_opened`; None if that could not create the step
    stage_id: str
    attempt: int
    gate_id: str
    stage: str  # the gate's stage id, such as `needs_human`
    details: dict[str, Any] = Field(default_factory=dict)
    decision: GateDecision
    note: str = ""
    outcome: StepOutcome  # `passed` for approve, `needs_human` for reject
    opened_at: datetime
    answered_at: datetime
    wait_seconds: float  # human wait time: all of the step's wall time
    waits: bool = True  # False: the run did not wait on it (a gate beside its other stages), so it stays as it is


class NotifyInput(_Input):
    """A notification for a person; a second one with the same `dedupe_key` is the same notification."""

    run_id: str
    notification_type: NotificationType
    severity: NotificationSeverity | None = None  # None: the notification type's default (`DEFAULT_SEVERITY`)
    title: str = Field(max_length=300)
    body: str = ""
    link: str | None = None
    dedupe_key: str = Field(max_length=300)  # such as `<run id>:gate:<gate id>`: one per run state
    task_key: str | None = None  # the task it is about when not its run's, such as a task the run filed


class HandoffStep(_Input):
    """One agent step of a run, for its handoff note."""

    stage_id: str
    attempt: int
    outcome: StepOutcome
    summary: str = ""


class HandoffInput(_Input):
    """What a run leaves for the next run of its task at its end: written to the artifact store as `handoff_key`."""

    run_id: str
    task: Task
    outcome: RunOutcome = RunOutcome.STOPPED  # how the run ended
    summary: str = ""  # why: the `RunResult` summary, or the stop reason from the cancellation
    stage_id: str | None = None  # the last stage reached
    attempt: int | None = None
    steps: list[HandoffStep] = Field(default_factory=list)  # agent steps, in order
    prs: list[PRRef] = Field(default_factory=list)  # left open, for the next run to reuse
    pushed: dict[str, str] = Field(default_factory=dict)  # full name -> the last commit the run pushed there
    # full name -> that last commit when it is a step's uncommitted work, committed as WIP when the step did not pass
    wip: dict[str, str] = Field(default_factory=dict)


class ReportStatusInput(_Input):
    """A status change for the task's source: labels, comments, PR links or closing, as `fact.core.tasks.events`."""

    run_id: str
    project: str  # the project whose `.fact/project.yaml` names the task source
    task_key: str
    event: TaskEvent
    run_url: str = ""
    detail: str = ""  # what a gate needs from a person, or why the run ended
    prs: list[PRRef] = Field(default_factory=list)  # for `prs_opened`
    # what tells this event apart from another of the same event in the run (a gate's id), for its comment's marker
    event_key: str = ""


class ClassifySignalsInput(_Input):
    """The change set to classify: the files of each of its PRs, as GitHub lists them."""

    run_id: str
    project: str  # the project whose `.fact/project.yaml` (in its registered checkout) holds the task source
    task_key: str
    prs: list[PRRef]
    # the `ChangeSet` step's `classify` globs (`fact.core.classification.ClassifyRules`)
    schema_paths: list[str] = Field(default_factory=list)
    api_paths: list[str] = Field(default_factory=list)
    always_review_paths: list[str] = Field(default_factory=list)
    review_before_merge_paths: list[str] = Field(default_factory=list)
