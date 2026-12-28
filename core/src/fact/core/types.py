"""
Types that cross the Temporal boundary: tasks, workspaces, step and run inputs and results.

Models are small and JSON-serializable. Large data (logs, transcripts, diffs) never lives in them: they carry an
`ArtifactRef` into the artifact store instead. Workflow authors import what they need from `fact.sdk`, never from here.
"""

from datetime import datetime, timedelta
from typing import Any, Literal, get_args

from fact.core.classification import ClassifyPaths
from fact.core.conversation import RunInstruction
from fact.core.enums import OutputType, RunOutcome, StartedBy, StepOutcome
from fact.core.experiments import RunExperiments
from fact.core.payload_text import limit_text
from fact.core.pools import DEFAULT_POOL, JOB_DEADLINE_MARGIN
from fact.core.run_end import RunEnd
from fact.core.step_defaults import StepDefaultsConfig
from pydantic import BaseModel, ConfigDict, Field, field_validator

ArtifactRef = str  # key in the artifact store
TaskType = Literal["feature", "chore", "bug"]
Complexity = Literal["trivial", "standard", "complex"]
COMPLEXITIES: tuple[Complexity, ...] = get_args(Complexity)
# the work types a `type:*` label may name (an `incident` runs as a bug: `github_fields.TYPE_ALIASES`)
WorkType = Literal["feature", "bug", "chore", "incident"]
WORK_TYPES: tuple[WorkType, ...] = get_args(WorkType)
EPIC_TYPE = "epic"  # `type:epic`: a parent, for people; never a work type, never read
# `type:human`: a human task, only a person can do it (`docs/spec/planning.md`, Human tasks); never a work type, never
# ready whatever else it carries
HUMAN_TYPE = "human"
Priority = Literal["urgent", "high", "medium", "low"]  # highest first
PRIORITIES: tuple[Priority, ...] = ("urgent", "high", "medium", "low")

SUMMARY_MAX_BYTES = 2048


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class Task(_Model):
    key: str  # such as "gh:owner/repo#12"
    id: str
    title: str
    body: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list)
    type: TaskType = "feature"
    complexity: Complexity = "standard"
    priority: Priority = "medium"
    labels: list[str] = Field(default_factory=list)  # every label the task carries, `fact:*` ones too, in their order
    depends_on: list[str] = Field(default_factory=list)
    needs_human: bool = False  # an issue carrying `fact:needs-human`: held until a person releases it


class RepoCheckout(_Model):
    full_name: str  # GitHub "owner/repo"
    default_branch: str
    branch: str
    role: str = ""  # shown in WORKSPACE.md, such as "backend"
    base_sha: str | None = None  # a dry run's: the commit its clone starts at, with nothing after it (`RunInput.dry`)
    # a scoring run's: the scored runs' commits its clone holds too; its base, when none, is the default branch's head
    results: list[str] | None = None


class WorkspaceSpec(_Model):
    run_id: str
    task_key: str
    repos: list[RepoCheckout]
    sandbox: str | None = None  # the workflow's sandbox (`.fact/sandboxes/<name>/`); None: its version's pool default
    sandbox_args: list[str] = Field(default_factory=list)  # the workflow's extra `docker run` arguments
    # a light workspace: each repository a worktree of the runner's repository cache, after a fetch, never a fresh
    # clone; prepared past the pool's cap (`past_cap_queue`), since a person waits on it
    light: bool = False
    # a chat's light workspace (planning, AI edit): a session folder in its pool's shared light sandbox, deleted at
    # every end of its run (`fact.core.light_sandbox`)
    chat: bool = False
    dry: bool = False  # a dry run's: each repository cut at its `base_sha`, no remote, no GitHub token (`RunInput.dry`)


class BranchHead(_Model):
    """
    The commit a task branch (or its PR) points at, as read, and who made it.

    `author` is the commit's author as its source reports it (GitHub's login, else the git author's name), read only
    when the commit may not be the run's own; empty when not read.
    """

    repo: str  # GitHub "owner/repo"
    branch: str
    sha: str
    author: str = ""


class WorkspaceHandle(_Model):
    run_id: str
    root: str
    task_queue: str  # its runner machine's `runner-<pool>-<machine id>`: every step on the workspace is sent there
    repos: dict[str, str] = Field(default_factory=dict)  # full name -> worktree path
    # full name -> the branch checked out: always the requested task branch (a task has one active run at a time)
    branches: dict[str, str] = Field(default_factory=dict)
    # full names whose branch, as prepared, lacks its default branch's head: a resumed branch `main` moved past
    behind_base: list[str] = Field(default_factory=list)
    # full name -> the remote task branch's head as prepared (`origin/<branch>`), absent when not pushed yet
    remote_heads: dict[str, BranchHead] = Field(default_factory=dict)
    # when the runner's job started, on a `github` pool (its job's limit counts from it); None elsewhere
    job_started_at: datetime | None = None
    # on `docker`, a chat's: the pool's shared light container its session folder (`root`) is in; None: the run's own
    container: str | None = None
    # how long its container took to start, when preparing it started one (`docker`): an interactive turn's timings
    container_start_ms: int | None = None
    dry: bool = False  # a dry run's workspace: its commands get no GitHub token (`WorkspaceSpec.dry`)


class Usage(_Model):
    """
    What a harness returned a session used; a `cost_usd` neither reported nor estimated (Codex's) is None, unknown.

    `tokens_in` is every prompt token (fresh input plus cache writes and cache reads); the cache counts are part of
    it. `partial` marks a session cut short before its final report: its tokens are those of the messages received.
    `turns` (model calls over the whole session) and `peak_context_tokens` (the input of its largest turn) are None
    for steps that ran no agent session.
    """

    tokens_in: int = 0
    tokens_out: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float | None = None
    partial: bool = False
    turns: int | None = None
    peak_context_tokens: int | None = None


class StepResult(_Model):
    outcome: StepOutcome
    summary: str = Field(default="")
    outputs: dict[str, Any] = Field(default_factory=dict)
    step_id: str | None = None  # the step's row, to correct it; None when it could not be created
    log_ref: ArtifactRef | None = None
    transcript_ref: ArtifactRef | None = None
    usage: Usage = Field(default_factory=Usage)
    session_id: str | None = None  # agent steps: the harness session, to resume it
    final_message: str = ""  # agent steps that answered: the agent's final text (a turn's reply without `reply`)

    @field_validator("summary")
    @classmethod
    def _summary_fits(cls, v: str) -> str:
        if len(v.encode("utf-8")) > SUMMARY_MAX_BYTES:
            msg = f"summary is over {SUMMARY_MAX_BYTES} bytes; cut it with limit_text"
            raise ValueError(msg)
        return v


STAGE_NAME = r"^[a-z][a-z0-9_]*$"  # a stage id
PROMPT_NAME = r"^[A-Za-z0-9][A-Za-z0-9_-]*$"  # `.fact/prompts/<name>.md`


class StageSettings(_Model):
    """
    One stage's settings in a workflow file (`.fact/workflows/<name>.yaml`). Unset fields fall through to the code.

    `prompt` replaces the prompt the workflow code names (an `Agent`'s, or a `Checks` step's fix prompt); `max_fixes`
    replaces its fix limit (a `Checks` step's `max_fixes`; on `wait_for_ci`, the `ChangeSet` step's `max_ci_fixes`).
    A step's harness and model are its code's (`fact.sdk.harness`), never a setting here.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    prompt: str | None = Field(default=None, pattern=PROMPT_NAME)
    max_fixes: int | None = Field(default=None, ge=0)


class PRRef(_Model):
    repo: str
    number: int
    url: str
    head_sha: str


MergeMethod = Literal["squash", "merge", "rebase"]


class SavedSession(_Model):
    """
    An agent session a run saved to the artifact store when it ended: its id, the stage that ran it, and its run.

    A planning run records it as its `session` output when it stops (`fact.sdk.interactive`), and Resume planning hands
    it to the next run (`RunInput.resumed_session`), which restores the file (`artifacts.session_key(run_id,
    session_id)`) and resumes the session.
    """

    run_id: str
    stage_id: str
    session_id: str
    choice: str | None = None  # the step's choice it ran on (`Interactive(choices=...)`): the resumed draft's pick
    harness: str | None = None  # the harness that ran it (`Harness.name`), which alone can resume it


class RunInput(_Model):
    run_id: str
    project: str
    task: Task
    # its workflow is one of fact's built-in workflows (`edit`, `analyze`, `chat`), served apart from the project's own
    # (`docs/spec/project-config.md`, Built-in workflows): its prompts are fact's, never the workspace's
    built_in: bool = False
    repos: list[RepoCheckout] = Field(default_factory=list)
    complexity: Complexity = "standard"
    home_repo: str | None = None  # full name in `repos` holding `.fact/`; None: the first repository
    stages: dict[str, StageSettings] = Field(default_factory=dict)  # the workflow file's `stages`
    step_defaults: StepDefaultsConfig = Field(default_factory=StepDefaultsConfig)  # the project's overrides
    # the run's page in fact's UI (`fact.core.run_links`), linked from the PR, the task's comments and notifications;
    # "" without `ui.url`
    run_url: str = ""
    handoff_ref: str | None = None  # artifact key of the handoff note the task's last run left, if any
    # a planning run's: the branch the task's last run that was no planning run worked on, fetched to read, never written
    task_branch: str | None = None
    plan_task: str | None = None  # a gate's chat's: the gated run's task, which its plan is about; None: the run's own
    # a continued planning session's stored proposal: the `proposal` output of the task's last planning run, when it
    # ended uncommitted (abandoned, expired); its interactive step starts from it
    proposal: dict[str, Any] | None = None
    experiments: RunExperiments = Field(default_factory=dict)  # the variants the run got (`fact.core.experiments`)
    # the experiments its project declares, the defaults included: only these record an exposure (`self.experiment`)
    declared_experiments: list[str] = Field(default_factory=list)
    started_by: StartedBy = StartedBy.PERSON  # only a person's run notifies `run_finished`
    # a restart: its start only asked for a slot, so its first compute waits for the grant (`fact.sdk.slots`)
    starts_without_slot: bool = False
    # the key of the pool it starts on (`<project>/<pool>`), until a grant names another (`fact.sdk.slots`): its
    # runners poll `runner-<project>.<pool>` for the workspace. A run `starts_without_slot` runs on none before one
    runner_pool: str = DEFAULT_POOL
    # a `github` pool's runner workflow (`.github/workflows/<file>`): the run dispatches it and its job alone polls
    # `runner-github-<run_id>`; None: a pool whose runners poll `runner-<pool>`
    runner_workflow: str | None = None
    # a `github` pool's `job_deadline_margin`: this close to the job's limit the run starts no step and ends `needs_human`
    job_deadline_margin: timedelta = JOB_DEADLINE_MARGIN
    planning_paths: list[str] = Field(default_factory=list)  # the project's `planning.direct_paths`
    classify: ClassifyPaths = Field(default_factory=ClassifyPaths)  # the project's `classify:` paths
    reviewers: list[str] = Field(default_factory=list)  # the project's `reviewers`
    # a planning session's run ends `stopped` this long after its last reply without a message (`interactive.idle_stop`)
    idle_stop: timedelta = timedelta(minutes=30)
    # Resume planning: the agent session the task's last planning run saved as it stopped; the run restores and resumes
    # it, and falls back to a new session (the handoff and the stored proposal) when its file is missing
    resumed_session: SavedSession | None = None
    # a chat resumed by a person's message (`docs/spec/planning-sessions.md`, Drafts): its interactive step records it
    # in the conversation and makes it its first turn's prompt (the restored session's, or after a new session's
    # context)
    resume_message: RunInstruction | None = None
    # a chat's pick among its step's choices, sent with the message that starts it or resumes its draft
    # (`fact.core.chat_choices`); None: the draft's own, else the step's default
    choice: str | None = None
    # by choice name, why no runner pool of the project could run it as the run started: the workflow refuses a pick of
    # one (`fact.core.chat_choices.choice_refusal`)
    choices_off: dict[str, str] = Field(default_factory=dict)
    # what people said for this run on Done, Reschedule or Run now, oldest first: in every agent session's context
    instructions: list[RunInstruction] = Field(default_factory=list)
    # the start's own context for the workflow's first session, built by the API rather than said by a person: an AI
    # edit continuing its open PR gets the conversation, the PR and its review comments (`fact.api.ai_edit.continuation`)
    opening_context: str = ""
    changes_files: bool = False  # a chat that discusses first, whose person took an ending that changes files already
    # a dry run: it touches nothing outside the run and starts at each repository's `base_sha` (`fact.core.dry_run`)
    dry: bool = False
    scores_runs: list[str] = Field(default_factory=list)  # a scoring run's: the runs it scores (`fact.core.scorers`)


class RunOutput(_Model):
    """
    One thing a run produced, recorded by the step that made it.

    Unique by `key` within the run, recorded again when it changes (a change set's `state`). `pushed` says its work is
    off the workspace (pushed, published), so the workspace may go.
    """

    output_type: OutputType
    key: str = Field(max_length=100)  # such as `change_set`
    state: str | None = Field(default=None, max_length=20)  # such as a change set's `ChangeSetState`
    pushed: bool = True
    url: str | None = None  # where a person sees it, such as the first PR
    data: dict[str, Any] = Field(default_factory=dict)  # by output type: a change set's `prs`

    def change_set_prs(self) -> list[PRRef]:
        return [PRRef.model_validate(pr) for pr in self.data.get("prs", [])]


class RunResult(_Model):
    """
    How a run ended: a generic outcome, the outputs its steps recorded, and a summary (cut to fit a payload).

    `end` says, as data, which stage ended a `needs_human` run and how (`RunEnd`), when the framework's loop knows.
    """

    outcome: RunOutcome
    prs: list[PRRef] = Field(default_factory=list)  # the change set's PRs, if it has one
    summary: str = Field(default="")
    outputs: list[RunOutput] = Field(default_factory=list)
    end: RunEnd | None = None

    @field_validator("summary")
    @classmethod
    def _summary_fits(cls, v: str) -> str:
        return limit_text(v, SUMMARY_MAX_BYTES)
