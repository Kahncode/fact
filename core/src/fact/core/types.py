"""
Types that cross the Temporal boundary: tasks, workspaces, step and run inputs and results.

Models are small and JSON-serializable. Large data (logs, transcripts, diffs) never lives in them: they carry an
`ArtifactRef` into the artifact store instead. Workflow authors import these from `fact.sdk.types`.
"""

import re
from datetime import datetime, timedelta
from typing import Any, Literal, get_args

from fact.core.conversation import RunInstruction
from fact.core.enums import ChangeSetState, MergeReview, OutputType, RunOutcome, StartedBy, StepOutcome
from fact.core.experiments import RunExperiments
from fact.core.pools import DEFAULT_POOL, JOB_DEADLINE_MARGIN
from fact.core.run_end import RunEnd
from fact.core.step_defaults import StepDefaultsConfig
from pydantic import BaseModel, ConfigDict, Field, field_validator

ArtifactRef = str  # key in the artifact store
TaskType = Literal["feature", "chore", "bug", "onboard"]  # `onboard`: a project's onboarding (the factory's)
Complexity = Literal["trivial", "standard", "complex"]
COMPLEXITIES: tuple[Complexity, ...] = get_args(Complexity)
# the work types a `type:*` label may name (an `incident` runs as a bug: `github_fields.TYPE_ALIASES`)
WorkType = Literal["feature", "bug", "chore", "incident"]
WORK_TYPES: tuple[WorkType, ...] = get_args(WorkType)
EPIC_TYPE = "epic"  # `type:epic`: a parent, for people; never a work type, never read
Priority = Literal["urgent", "high", "medium", "low"]  # highest first
PRIORITIES: tuple[Priority, ...] = ("urgent", "high", "medium", "low")

SUMMARY_MAX_BYTES = 2048


def limit_text(s: str, max_bytes: int) -> str:
    """Cut `s` to at most `max_bytes` of UTF-8, on a character boundary. Use for any text that goes in a payload."""
    if max_bytes <= 0:
        return ""
    encoded = s.encode("utf-8")
    if len(encoded) <= max_bytes:
        return s
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


CUT_MARKER = "[fact cut this text"  # starts every notice `cut_text` adds, so a reader can tell a cut input


def cut_text(  # noqa: PLR0913 - the notice's parts, each a keyword
    s: str, max_bytes: int, *, tail: bool = False, whole: str = "", total: int | None = None, cut: str = ""
) -> str:
    """
    Cut `s` to at most `max_bytes` of UTF-8 (`tail`: keep its end), saying so in a notice inside the text.

    For text an agent is given: it is never cut silently, the agent reads the notice, and the agent step records a
    warning for each value carrying `CUT_MARKER`. `whole` says where the whole text is, when it is kept somewhere;
    `total` is the whole text's size in bytes when `s` is already only part of it (a command's last lines), and `cut`
    then says what of it was left out, when that is not simply its start or end (a CI log's lines away from the failure).
    """
    encoded = s.encode("utf-8")
    size = len(encoded) if total is None else total
    if size <= max_bytes:
        return s
    where = f"; the whole text is {whole}" if whole else ""

    def notice(kept: int) -> str:
        part = cut or f"its {'start' if tail else 'end'}"
        return f"{CUT_MARKER}: {part} is cut, {kept} of {size} bytes kept, the limit is {max_bytes}{where}]"

    budget = max(0, max_bytes - len(notice(max_bytes).encode("utf-8")) - 2)
    kept = (encoded[max(0, len(encoded) - budget) :] if tail else encoded[:budget]).decode("utf-8", errors="ignore")
    note = notice(len(kept.encode("utf-8")))
    return f"{note}\n\n{kept}" if tail else f"{kept}\n\n{note}"


# Untrusted text fact puts in a prompt (CI logs, check output) goes in one block, which the prompt calls data, never
# instructions (`docs/spec/14-dogfooding-and-safety.md`, Security strategy, layer 4).
UNTRUSTED_TAG = "untrusted-data"
UNTRUSTED_OPEN = f"<{UNTRUSTED_TAG}>"
UNTRUSTED_CLOSE = f"</{UNTRUSTED_TAG}>"
_DELIMITER = re.compile(rf"<(?=\s*/?\s*{UNTRUSTED_TAG})", re.IGNORECASE)  # anything that could open or close a block
_SOURCE_MAX_BYTES = 512


def _inert(text: str) -> str:
    """Escape every `<` that starts a block delimiter, in any case or spacing, so the text cannot end its block."""
    return _DELIMITER.sub("&lt;", text)


def untrusted_block(source: str, text: str, max_bytes: int | None = None, *, tail: bool = False) -> str:
    """
    Wrap untrusted `text` in the untrusted-data block, after a line saying where it came from (`source`).

    The text cannot end the block early: every delimiter in it, and in `source` (which may carry a CI job's name), is
    escaped. With `max_bytes`, the text is cut (`cut_text`, `tail`: keep its end) so the whole block fits; never cut
    the block itself afterwards, which would drop its closing delimiter.
    """
    origin = limit_text(" ".join(source.split()), _SOURCE_MAX_BYTES)
    head, foot = f"{UNTRUSTED_OPEN}\nsource: {_inert(origin)}\n\n", f"\n{UNTRUSTED_CLOSE}"
    body = _inert(text)
    if max_bytes is not None:
        body = cut_text(body, max(0, max_bytes - len(f"{head}{foot}".encode())), tail=tail)
    return f"{head}{body}{foot}"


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


class WorkspaceSpec(_Model):
    run_id: str
    task_key: str
    repos: list[RepoCheckout]
    sandbox: str | None = None  # the workflow's sandbox (`.fact/sandboxes/<name>/`); None: its version's pool default
    sandbox_args: list[str] = Field(default_factory=list)  # the workflow's extra `docker run` arguments
    shallow: bool = False  # clone each repository shallow and blobless (`--depth 1 --filter=blob:none`)
    # a light workspace: each repository a worktree of the runner's repository cache, after a fetch, never a fresh
    # clone; prepared past the pool's cap (`past_cap_queue`), since a person waits on it
    light: bool = False
    # a chat's light workspace (planning, AI edit): a session folder in its pool's shared light sandbox, deleted at
    # every end of its run (`fact.core.light_sandbox`)
    chat: bool = False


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
    # full name -> the branch checked out, which is the requested one or `<branch>-<n>` when another workspace holds it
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


class Usage(_Model):
    """
    What a harness reported a session used: never estimated, so a cost it did not report stays None.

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
    log_ref: ArtifactRef | None = None
    transcript_ref: ArtifactRef | None = None
    usage: Usage = Field(default_factory=Usage)
    session_id: str | None = None  # agent steps: the harness session, to resume it
    final_message: str = ""  # agent steps that answered: the agent's final text, an interactive turn's reply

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


class RunInput(_Model):
    run_id: str
    project: str
    task: Task
    # the project an internal task works on when not its own (`MirroredTask.subject`): `repos` are its repositories
    subject: str | None = None
    repos: list[RepoCheckout] = Field(default_factory=list)
    complexity: Complexity = "standard"
    home_repo: str | None = None  # full name in `repos` holding `.fact/`; None: the first repository
    stages: dict[str, StageSettings] = Field(default_factory=dict)  # the workflow file's `stages`
    step_defaults: StepDefaultsConfig = Field(default_factory=StepDefaultsConfig)  # the project's overrides
    run_url: str = ""  # where a person follows the run (the Temporal UI for now), linked from the PR
    handoff_ref: str | None = None  # artifact key of the handoff note the task's last run left, if any
    # a continued planning session's stored proposal: the `proposal` output of the task's last planning run, when it
    # ended uncommitted (abandoned, expired); its interactive step starts from it
    proposal: dict[str, Any] | None = None
    experiments: RunExperiments = Field(default_factory=dict)  # the variants the run got (`fact.core.experiments`)
    started_by: StartedBy = StartedBy.PERSON  # only a person's run notifies `run_finished`
    # the key of the pool it runs on (`<project>/<pool>`, its project's `runner_pool`, or an AI edit's subject's): its
    # runners poll `runner-<project>.<pool>` for the workspace
    runner_pool: str = DEFAULT_POOL
    # a `github` pool's runner workflow (`.github/workflows/<file>`): the run dispatches it and its job alone polls
    # `runner-github-<run_id>`; None: a pool whose runners poll `runner-<pool>`
    runner_workflow: str | None = None
    # a `github` pool's `job_deadline_margin`: this close to the job's limit the run starts no step and ends `needs_human`
    job_deadline_margin: timedelta = JOB_DEADLINE_MARGIN
    planning_paths: list[str] = Field(default_factory=list)  # the project's `planning.direct_paths`
    # a planning session's run ends `stopped` this long after its last reply without a message (`interactive.idle_stop`)
    idle_stop: timedelta = timedelta(minutes=30)
    # Resume planning: the agent session the task's last planning run saved as it stopped; the run restores and resumes
    # it, and falls back to a new session (the handoff and the stored proposal) when its file is missing
    resumed_session: SavedSession | None = None
    # what people said for this run on Done, Reschedule or Run now, oldest first: in every agent session's context
    instructions: list[RunInstruction] = Field(default_factory=list)
    # the start's own context for the workflow's first session, built by the API rather than said by a person: an AI
    # edit continuing its open PR gets the conversation, the PR and its review comments (`fact.api.ai_edit.continuation`)
    opening_context: str = ""
    # a project's onboarding run: New project's choices as stored on its task (`fact.core.onboarding.OnboardingChoices`,
    # which the `onboard` workflow parses); None for any other run
    onboarding_choices: dict[str, Any] | None = None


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


CHANGE_SET_KEY = "change_set"
MERGE_REVIEW_FIELD = "merge_review"  # a merged change set output's data: how it merged (`MergeReview`)
TASKS_KEY = "tasks"  # a planning run's output: what its Applies created (key by ref) and edited
PROPOSAL_KEY = "proposal"  # a planning session's output: its current proposal
DISCARDED = "discarded"  # Discard's stop reason, and the `proposal` output's state once it deleted the draft
SESSION_KEY = "session"  # a stopped planning run's output: the agent session it saved (`SavedSession`)


def change_set_output(prs: list[PRRef], state: ChangeSetState, *, merge_review: MergeReview | None = None) -> RunOutput:
    """
    Return the run's change set as an output: its PRs, at their latest pushed head, and its state.

    A merged change set also says how it merged (`merge_review`, in its data's `MERGE_REVIEW_FIELD`).
    """
    data: dict[str, Any] = {"prs": [pr.model_dump() for pr in prs]}
    if merge_review is not None:
        data[MERGE_REVIEW_FIELD] = merge_review.value
    return RunOutput(
        output_type=OutputType.CHANGE_SET,
        key=CHANGE_SET_KEY,
        state=state,
        url=prs[0].url if prs else None,
        data=data,
    )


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
