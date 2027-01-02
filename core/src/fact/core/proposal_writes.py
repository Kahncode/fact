"""What the write of a planning proposal (`fact.core.proposal`) is given and answers (`apply_proposal`, `fact.core.proposal_apply`)."""

from datetime import datetime

from fact.core.proposal import Proposal
from fact.core.types import COMPLEXITIES, EPIC_TYPE, HUMAN_TYPE, WORK_TYPES
from pydantic import BaseModel, ConfigDict, Field


class ApplyProposalInput(BaseModel):
    """
    Apply `proposal` to the project's task source; `run_id` (the planning run) marks what it creates.

    `task_key` is the planning session's own task, which the proposal's `subject` says what becomes of (`idea`: it is
    one, and must not stay one; `human`: it is a person's, which no run follows; `closed`: nothing becomes of it; `gate`: the session is a gate's
    chat, and the task its gated run's): replaced, it closes as not planned with a comment linking the tasks created; waits, it
    is blocked by them; replaced, waits and goes_on then end it through the API (`fact.api.routers.plan_endings`).
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    project: str  # the project whose `.fact/project.yaml` names the task source
    proposal: Proposal
    task_key: str | None = None
    author: str = ""  # who committed it, named in the comment on each task it closes
    session_url: str = ""  # the session's run page, linked there; empty without `ui.url`
    idea: bool = False  # `task_key` is an idea (`fact:idea`)
    human: bool = False  # `task_key` is a human task (`type:human`)
    closed: bool = False  # `task_key` was closed as the session started, and is left as it is
    gate: bool = False  # the session is a gate's chat, `task_key` the task whose run waits at the gate
    # when the commit began writing tasks: a run created since is one its own writes may have started, never counted
    # by the started-task check (`fact.core.started_tasks`)
    writing_since: datetime | None = None


class ApplyResult(BaseModel):
    """
    What applying a proposal wrote: each proposed task's key by ref (created now or found from an earlier try), the keys edited and closed.

    `dropped_labels` are, by task key, the labels the proposal gave a task, or an edit removed, that fact did not write:
    a `type:*` or `complexity:*` fact does not define, or one of fact's own (`fact:*`, `priority:*`), which only its
    fields (`ready`, `idea`, `human`, `priority`) or the factory itself set.
    """

    model_config = ConfigDict(frozen=True)

    created: dict[str, str] = Field(default_factory=dict)
    edited: list[str] = Field(default_factory=list)
    dropped_labels: dict[str, list[str]] = Field(default_factory=dict)
    replaced: str | None = None  # the session's task, closed as not planned in favour of the tasks created
    closed: list[str] = Field(default_factory=list)  # the proposal's `close`, one already closed too
    opened: list[str] | None = None  # the PR of the chat's `.fact/` change its commit opened, None without one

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
