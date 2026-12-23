"""
A planning proposal: the tasks a planning run proposes to create and the edits to existing ones (`planning.md`).

The planning agent answers it as structured output; a person reviews it in the planning view and Apply has fact write it
through the task source (the `apply_proposal` control activity, `fact.core.tasks.proposals`), so the agent never holds
a tracker write token. A task to create is named within the proposal by its `ref`, which its sub-issues' `parent` and
its dependents' `depends_on` use; they may name an existing task by its key instead. `ready` marks a task whose plan is
complete (`fact:ready`, status Todo), `idea` one not planned yet (`fact:idea` alone, no status set), else it is planned
(`fact:planned`, status Backlog); a task is never both ready and an idea. `human` marks a human task, a step only a
person can take (`type:human` and `fact:needs-human`, status Todo): never ready, an idea, nor given a work type or a
complexity.

A planning session on a tracker task (its *subject*) says what becomes of it in `subject` (`SubjectFate`,
`docs/spec/planning-sessions.md`, A plan): it stays as it is, goes on with the proposal's `answer` given in the same
click, waits for the tasks created (it depends on them, its hold released), is updated (an edit of its key marking it
planned or ready) or is replaced (closed as not planned with a comment linking the tasks created).
`subject_refusal` refuses a proposal whose subject does not fit, or that would leave an idea one; a session on an
internal task (a session task) needs none.

`answer` (`TaskAnswer`) is the answer the chat proposes for its task (`docs/spec/planning-sessions.md`, An answer):
Reschedule with instructions for its next run, Done or Drop. Alone, with nothing to commit, the person sends it through
the routes the task's card uses; with a plan, it goes with `goes_on` (or carries the instructions of a task that
`waits`), and the commit gives it.
"""

import graphlib
from datetime import datetime
from typing import Annotated

from fact.core.plan_subjects import AnswerAction, SubjectFate, TaskAnswer
from fact.core.tasks.base import is_internal, parse_key
from fact.core.types import COMPLEXITIES, EPIC_TYPE, HUMAN_TYPE, WORK_TYPES, Priority
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

REF_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"


class ProposedTask(BaseModel):
    """A task to create. `labels` are its other labels (type, complexity); `ready`, `idea` and `priority` add theirs."""

    model_config = ConfigDict(frozen=True)

    ref: str = Field(pattern=REF_PATTERN, max_length=64, description="Names the task within the proposal.")
    title: str = Field(min_length=1, max_length=256, description="A conventional commit subject.")
    body: str = Field(default="", description="Markdown, the plan: every section but the acceptance criteria.")
    acceptance_criteria: list[str] = Field(default_factory=list, description="Each one checkable, one per item.")
    labels: list[str] = Field(default_factory=list, description="Its type:* and complexity:* (type:epic on a parent).")
    priority: Priority | None = Field(default=None, description="Left out: medium.")  # None: no `priority:*` label
    parent: str | None = Field(default=None, description="The ref of its parent in the proposal, or an existing key.")
    depends_on: list[str] = Field(
        default_factory=list, description="Refs or keys of the tasks it cannot be done before: only true needs."
    )
    ready: bool = Field(default=False, description="True when its plan is complete (fact:ready), else planned.")
    idea: bool = Field(
        default=False, description="True for an idea not planned yet (fact:idea, no status); never with ready."
    )
    human: bool = Field(
        default=False,
        description=(
            "True for a step only a person can take (a setting, an account, a secret, a manual check): fact never runs "
            "it, the person closes it with Done. Never with ready or idea, and no type:* or complexity:* label."
        ),
    )

    @model_validator(mode="after")
    def _ready_or_idea(self) -> ProposedTask:
        if self.ready and self.idea:
            msg = f"task {self.ref!r} cannot be both ready and an idea"
            raise ValueError(msg)
        if self.human and (self.ready or self.idea):
            msg = f"task {self.ref!r} is a task for a person (human): it is never ready nor an idea"
            raise ValueError(msg)
        if self.human and (named := [n for n in self.labels if _work_label(n)]):
            msg = f"task {self.ref!r} is a task for a person (human): it takes no {', '.join(named)}"
            raise ValueError(msg)
        return self


def _work_label(name: str) -> bool:
    """Whether the label gives a task work an agent does: a `type:*` (but `type:human`) or a `complexity:*`."""
    lower = name.strip().lower()
    return (lower.startswith("type:") and lower != f"type:{HUMAN_TYPE}") or lower.startswith("complexity:")


class TaskEdit(BaseModel):
    """
    Changes to an existing task: only the fields set change.

    `body` replaces the person's text; `acceptance_criteria` replaces the body's `Acceptance criteria` section; `parent`
    and `depends_on` add a parent link and blocked-by links, never remove one.
    """

    model_config = ConfigDict(frozen=True)

    key: str
    title: str | None = Field(default=None, min_length=1, max_length=256)
    body: str | None = None
    acceptance_criteria: list[str] | None = None
    add_labels: list[str] = Field(default_factory=list)
    remove_labels: list[str] = Field(default_factory=list)
    priority: Priority | None = None
    parent: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    ready: bool | None = None  # True: `fact:ready` and Todo; False: `fact:planned` and Backlog; None: unchanged


class Proposal(BaseModel):
    """The tasks to create and the edits to existing ones; every ref it names is one of its tasks, with no cycle."""

    model_config = ConfigDict(frozen=True)

    create: list[ProposedTask] = Field(default_factory=list)
    edit: list[TaskEdit] = Field(default_factory=list)
    subject: SubjectFate | None = Field(
        default=None,
        description=(
            "On a tracker task, what the commit does with it: stays (nothing), goes_on (gives `answer`), waits (it "
            "depends on the tasks created, its hold released), updated (an edit of its key marks it planned or ready) "
            "or replaced (closed as not planned, linking the tasks created). Left out on a session task."
        ),
    )
    answer: TaskAnswer | None = Field(
        default=None,
        description=(
            "The answer for the task agreed in the conversation: alone, the person sends it; with a plan, it goes "
            "with subject goes_on, or gives a task that waits the instructions for its next run (reschedule)."
        ),
    )
    commit_title: str | None = Field(
        default=None,
        pattern=r"^\S[^\r\n]*$",
        max_length=256,
        description=(
            "A planning session only: the subject of the commit that lands the spec, and its PR's title. One line, a "
            "conventional commit subject saying what was decided: `docs(spec): a daily budget holds its project`. "
            "Required once the session changed the spec."
        ),
    )
    decisions: list[Annotated[str, Field(pattern=r"^\S[^\r\n]*$", max_length=500)]] = Field(
        default_factory=list,
        description=(
            "A planning session only: what was decided, one line each, the body of the commit that lands the spec and "
            "of its PR: `A daily budget is per project, not per pool`."
        ),
    )

    @field_validator("decisions", mode="before")
    @classmethod
    def _no_decisions(cls, value: object) -> object:
        # an agent's answer that leaves `decisions` out reads as null (`Agent.parse`), as a report's always does
        return [] if value is None else value

    @model_validator(mode="after")
    def _references(self) -> Proposal:
        refs = [task.ref for task in self.create]
        if len(set(refs)) != len(refs):
            msg = "each task to create needs its own ref"
            raise ValueError(msg)
        for task in self.create:
            for name in [*([task.parent] if task.parent else []), *task.depends_on]:
                _check_reference(name, refs)
        for edit in self.edit:
            parse_key(edit.key)
            for name in [*([edit.parent] if edit.parent else []), *edit.depends_on]:
                _check_reference(name, refs)
        self.ordered()  # raises on a cycle
        return self

    def ordered(self) -> list[ProposedTask]:
        """Return the tasks to create, each after its parent and dependencies of the proposal, else in list order."""
        by_ref = {task.ref: task for task in self.create}
        graph = graphlib.TopologicalSorter[str]()
        for task in self.create:
            graph.add(task.ref, *[r for r in [task.parent, *task.depends_on] if r in by_ref])
        try:
            graph.prepare()
        except graphlib.CycleError as exc:
            msg = f"the proposal's parents and dependencies form a cycle: {exc.args[1]}"
            raise ValueError(msg) from exc
        position = {ref: i for i, ref in enumerate(by_ref)}
        ordered: list[ProposedTask] = []
        while graph.is_active():
            ready = sorted(graph.get_ready(), key=position.__getitem__)
            ordered.extend(by_ref[ref] for ref in ready)
            graph.done(*ready)
        return ordered


def subject_refusal(proposal: Proposal, task_key: str, *, idea: bool = False) -> str | None:
    """
    Say why committing `proposal` in a session on `task_key` does not fit what it says of that task; None when it fits.

    An internal task (a session task) is not in the tracker and needs nothing. A tracker task needs `subject`; only
    `updated` edits it, and must mark it planned or ready; `goes_on` needs the `answer`, `waits` and `replaced` a task
    created; an `answer` goes with `goes_on`, or as a Reschedule's instructions with `waits`. An `idea` is never left
    one: it is updated or replaced.
    """
    if is_internal(task_key):
        return None
    subject, answer = proposal.subject, proposal.answer
    if subject is None:
        return f"the proposal does not say what becomes of {task_key}: set subject"
    edits = [edit for edit in proposal.edit if edit.key == task_key]
    checks = [
        (
            idea and subject not in {SubjectFate.UPDATED, SubjectFate.REPLACED},
            f"{task_key} is an idea and never stays one: set subject to updated or replaced",
        ),
        (
            bool(edits) and subject != SubjectFate.UPDATED,
            f"the proposal edits {task_key} but its subject is {subject}: only updated edits it",
        ),
        (
            subject == SubjectFate.UPDATED and not any(edit.ready is not None for edit in edits),
            f"the proposal updates {task_key} but leaves it an idea: its edit must mark it planned or ready",
        ),
        (
            subject in {SubjectFate.WAITS, SubjectFate.REPLACED} and not proposal.create,
            f"{task_key} {subject} with no task created: create the tasks it is for",
        ),
        (
            subject == SubjectFate.GOES_ON and answer is None,
            f"{task_key} goes on, but the proposal gives no answer: set answer",
        ),
        (
            answer is not None and subject not in {SubjectFate.GOES_ON, SubjectFate.WAITS},
            f"the proposal answers {task_key} but its subject is {subject}: an answer goes with goes_on",
        ),
        (
            subject == SubjectFate.WAITS and answer is not None and answer.action != AnswerAction.RESCHEDULE,
            f"{task_key} waits for the new tasks: its answer can only be reschedule, with its instructions",
        ),
    ]
    return next((problem for failed, problem in checks if failed), None)


def _check_reference(name: str, refs: list[str]) -> None:
    """Check a parent or dependency names a task of the proposal by its ref, or an existing task by its key."""
    if name in refs:
        return
    try:
        parse_key(name)
    except ValueError:
        msg = f"{name!r} is neither a task of the proposal nor a task key"
        raise ValueError(msg) from None


class ApplyProposalInput(BaseModel):
    """
    Apply `proposal` to the project's task source; `run_id` (the planning run) marks what it creates.

    `notify` sends a `task_filed` notification per task created, for a run nobody watches (`report`); a person's Apply
    (a planning Commit plan, an interactive Apply) sends none. The `follow_ups` step always sends them, on its own.
    `task_key` is the planning session's own task, which the proposal's `subject` says what becomes of (`idea`: it is
    one, and must not stay one): replaced, it closes as not planned with a comment linking the tasks created; waits, it
    is blocked by them; replaced, waits and goes_on then end it through the API (`fact.api.routers.plan_endings`).
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    project: str  # the project whose `.fact/project.yaml` names the task source
    proposal: Proposal
    notify: bool = False
    task_key: str | None = None
    idea: bool = False  # `task_key` is an idea (`fact:idea`)
    # when the commit began writing tasks: a run created since is one its own writes may have started, never counted
    # by the started-task check (`fact.core.started_tasks`)
    writing_since: datetime | None = None


class ApplyResult(BaseModel):
    """
    What an Apply wrote: each proposed task's key by ref (created now or found from an earlier try), the keys edited.

    `dropped_labels` are, by task key, the labels the proposal gave a task, or an edit removed, that fact did not write:
    a `type:*` or `complexity:*` fact does not define, or one of fact's own (`fact:*`, `priority:*`), which only its
    fields (`ready`, `idea`, `human`, `priority`) or the factory itself set.
    """

    model_config = ConfigDict(frozen=True)

    created: dict[str, str] = Field(default_factory=dict)
    edited: list[str] = Field(default_factory=list)
    dropped_labels: dict[str, list[str]] = Field(default_factory=dict)
    replaced: str | None = None  # the session's task, closed as not planned in favour of the tasks created

    def dropped_text(self) -> str | None:
        """Say which labels were not written and why, for a person and the agent; None when none was dropped."""
        if not self.dropped_labels:
            return None
        tasks = "; ".join(f"{key}: {', '.join(labels)}" for key, labels in self.dropped_labels.items())
        return (
            f"Labels not written, since fact does not define them or sets them itself: {tasks}. "
            f"A task's type is one of {', '.join(f'type:{t}' for t in (*WORK_TYPES, EPIC_TYPE))}, its complexity one "
            f"of {', '.join(f'complexity:{c}' for c in COMPLEXITIES)}; a task for a person sets `human`, never "
            f"`type:{HUMAN_TYPE}`."
        )
