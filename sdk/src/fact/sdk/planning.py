"""
A planning session's commit (`docs/spec/planning-sessions.md`, Proposal and commit): the one time it writes anything.

Until it, a planning run's spec work lives on its work branch (`fact/plan/<...>`, its own, pushed at checkpoints) and its
proposal on the run (the `proposal` output). **Commit plan** is one operation, in order:

1. **Land** the spec through a PR per repository whose work adds something, like any change (`fact.sdk.plan_land`):
   push the work branch with the default branch merged in, open its PR and check GitHub's list of its files against
   the planning paths, then squash-merge it as soon as GitHub's own rules allow it, as one commit under the proposal's
   `commit_title` (required once the spec changed: there is no default) and its `decisions`, followed by the PR's
   link and the tasks (`fact.core.plan_message`).
2. **Write the tasks** (`apply_proposal`, a control activity): parents first, idempotent by marker; then the tasks it
   closes, each with its reason (`fact.core.plan_closes`); then what the
   proposal's `subject` says of the session's own tracker task (it stays, goes on with the `answer`, waits for the
   tasks created, is updated or is replaced: `fact.core.plan_subjects`). `fact.core.subject_refusal` refuses,
   before anything lands, a subject that does not fit, such as one leaving an idea an idea. A gate's chat's plan is
   about the gated run's task (`RunInput.plan_task`), and going on answers its gate (`gate_answer`).
3. The tasks become the run's `tasks` output, and the interactive step returns, so the run ends `succeeded`.

Before 1, the commit refuses a proposal that edits a task a run has started, or replaces or makes wait one whose run
is working, not waiting at a gate (`fact.core.started_tasks`): `read_started_tasks` (control) reads fact's own runs on those tasks, and nothing
lands. `apply_proposal` checks again before its first write, since a task may start while the spec lands; refused
then, it writes nothing, and committing again once the edits are removed writes the rest. The component keeps when
the run first began writing tasks (`writing_since`, workflow state, so it survives a worker restart) and both checks
ignore a run created since, which the commit's own writes may have started: a write that failed halfway is finished
by the retry or the next commit rather than refused. A write refused on its first attempt wrote nothing, so it forgets
that time; one refused on a retry (a run started on a task to close) may have written some tasks, so it keeps it.

fact never pushes a default branch: it changes only through the PR, so it can carry a ruleset no installation token
bypasses (`docs/spec/security.md`, Security strategy). Each part is a step of the running action, in the session's
status and the run's `action` output (`fact.sdk.action_steps`): `land`, `open_pr`, `merge`, `tasks`; Open PR's are
`save` and `open_pr`. A failure in 1 or 2 raises `CommitError`, which
the interactive step says in the conversation and leaves the session open: committing again retries, a spec already
merged adds nothing (so no PR is opened again), and tasks already written are found by their marker. `PlanningSteps`
uses the run's `input`, `workspace`, `activity`, `next_attempt`, `raise_if_stopped`, `pushed_heads`, `pushed`,
`wakes`, `actions` and `lifecycle`.

A chat may change its home's `.fact/` too (`Interactive(chat_paths=True)`; `docs/spec/planning-sessions.md`, A plan with
a `.fact/` change). The same commit then ends with one more step, `fact_pr`: the work branch, left with that change
alone, opens as a PR under the proposal's `fact_pr`, which a person merges; the change set is `open`. Before anything
lands, the commit saves what the clones hold and refuses a `.fact/` that is not the one its check passed on. With no
spec change and no plan it opens the PR alone, as AI edit does. A PR that could not be opened leaves `left`, the
proposal without what was written: the session takes it as its own, so committing again, from a resumed draft too, only
opens the PR.

An editing session commits differently (AI edit, `open_pr`): its work branch becomes a PR that a person reviews and
merges on GitHub. fact checks nothing on it and never merges it; the run ends `succeeded` with its change set `open`.
It uses the run's `checkpoints` and `pull_requests` too.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import APPLY_PROPOSAL, READ_STARTED_TASKS
    from fact.core.change_set_inputs import PRDescription
    from fact.core.proposal import ApplyProposalInput, ApplyResult, Proposal
    from fact.core.started_tasks import (
        STARTED_TASK_ERROR,
        CheckedTasks,
        started_input,
        started_refusal,
    )
    from fact.core.subject_refusal import subject_refusal
    from fact.core.tasks.github_fields import is_human_task, label_state
    from fact.core.types import PRRef, RepoCheckout
    from fact.sdk.commit_error import CommitError
    from fact.sdk.component import Component
    from fact.sdk.plan_land import COMMIT_STEPS, PlanLanding

if TYPE_CHECKING:
    from fact.sdk.run import Run

OPEN_PR_STEPS = (("save", "Save the changes"), ("open_pr", "Open the PR"))
FACT_PR_STEP = ("fact_pr", "Open the .fact/ PR")  # a plan's last step, with a `.fact/` change


@dataclass(frozen=True)
class FactChange:
    """A chat's `.fact/` change at its commit: the home that holds it, and the one its check passed on ("" none)."""

    home: RepoCheckout
    checked: str  # `CheckpointResult.fact_tree`


class PlanningSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.committed_by = ""  # who pressed the last commit (`fact.sdk.interactive`), named on each task it closes
        self.writing_since: datetime | None = None  # when the run first began writing tasks (module docstring)
        self.fact: FactChange | None = None  # set as the commit of a chat that may change `.fact/` starts
        self.left: Proposal | None = None  # what is left to commit once the plan was written and its PR not opened

    async def open_pr(self, description: PRDescription) -> str:
        """
        Open a session's work branch as a PR (AI edit's Open PR): checkpoint, push, open it; never merge it.

        The checkpoint pushes what the clones hold; `pull_requests.push` pushes the work branch again, opens its PR with
        `description` (or updates the one open already: a later session on the same branch) and records the change
        set `open`. Nothing on GitHub is checked or waited on: a person reviews the PR. A checkpoint that pushed
        nothing new for a reason (a conflict, a path outside the limit) or a push or PR GitHub refuses raises
        `CommitError`, and the session stays open. Returns what to tell the person.
        """
        run = self.run
        actions = run.actions
        await actions.start("Open PR", OPEN_PR_STEPS)
        try:
            async with actions.step("save"):
                await self._save()
            prs = await self._open("open_pr", description)
        except Exception:
            await actions.end()
            raise
        await actions.end()
        links = ", ".join(pr.url for pr in prs)
        return f"Opened the PR: {links}. Review and merge it on GitHub; fact never merges it."

    async def _open(self, step_id: str, description: PRDescription) -> list[PRRef]:
        """Open the work branch's PR, as the action's step `step_id`."""
        actions = self.run.actions
        async with actions.step(step_id):
            prs = await self._push(description)
            await actions.add_prs(prs)
            await actions.done(step_id, ", ".join(f"opened #{pr.number}" for pr in prs), prs[0].url if prs else None)
        return prs

    async def _save(self) -> None:
        """
        Checkpoint the session's work; `CommitError` when it pushed nothing for a reason (a conflict, a path).

        A chat's `.fact/` must still be the one its check passed on.
        """
        checkpoints = self.run.checkpoints
        if not await checkpoints.checkpoint() and (problem := checkpoints.conflict or checkpoints.refused):
            msg = f"the work branch was not pushed: {problem}"
            raise CommitError(msg, conflict=checkpoints.conflict is not None)
        if self.fact is not None and checkpoints.fact_tree not in {None, self.fact.checked}:
            msg = "`.fact/` changed since it was last checked, so nothing was committed: send a message to have it checked"
            raise CommitError(msg)

    async def _push(self, description: PRDescription) -> list[PRRef]:
        fact = self.fact
        try:
            if fact is not None:  # its task's fate is the plan's, never this PR's
                return await self.run.pull_requests.push(description, fact.home, closes=False)
            return await self.run.pull_requests.push(description)
        except ActivityError as exc:
            self.run.raise_if_stopped()
            msg = f"the PR was not opened: {exc.cause or exc}. Try again to open it."
            raise CommitError(msg) from exc

    async def commit(self, proposal: Proposal) -> ApplyResult | str:
        """
        Land the spec, write the tasks, then open the `.fact/` change's PR (module docstring).

        `CommitError` when a part does not finish. With only a `.fact/` change it opens the PR (`open_pr`).
        """
        pr = _fact_text(proposal) if self.fact is not None and self.fact.checked else None
        if pr is not None and not proposal.has_plan and not self.run.checkpoints.work_files:
            return await self.open_pr(pr)
        task_key = self.run.input.plan_task or self.run.input.task.key
        problem = subject_refusal(proposal, task_key, idea=self._idea(), human=self._human(), gate=self._gate())
        if problem is not None:
            raise CommitError(problem)
        actions = self.run.actions
        await actions.start("Commit plan", (*COMMIT_STEPS, FACT_PR_STEP) if pr is not None else COMMIT_STEPS)
        try:
            async with actions.step("land"):
                if self.fact is not None:
                    await self._save()
                await self._refuse_started(proposal, task_key)
            await PlanLanding(self.run, proposal, self.fact.home.full_name if self.fact is not None else None).land()
            async with actions.step("tasks"):
                result = await self._write_tasks(proposal, task_key)
                await actions.done("tasks", _written(result))
            if pr is not None:
                self.left = Proposal(fact_pr=proposal.fact_pr)
                prs = await self._open(FACT_PR_STEP[0], pr)
                self.left = None
                result = result.model_copy(update={"opened": [pr.url for pr in prs]})
        except Exception:
            await actions.end()
            raise
        await actions.end()
        return result

    async def _write_tasks(self, proposal: Proposal, task_key: str) -> ApplyResult:
        try:
            return await self.write(proposal, task_key=task_key)
        except ActivityError as exc:
            self.run.raise_if_stopped()
            if (refusal := _started_refusal(exc)) is not None:
                written = "no task was written" if self.writing_since is None else "not every task was written"
                msg = f"the spec landed, but {written}: {refusal} Then commit again to write the rest."
            else:
                msg = f"the spec landed, but the tasks were not written: {exc.cause or exc}. Commit again to retry."
            raise CommitError(msg) from exc

    async def _refuse_started(self, proposal: Proposal, task_key: str) -> None:
        """Refuse, before anything lands, a proposal editing a started task, or ending or closing one its runs hold."""
        run = self.run
        spec = started_input(proposal, task_key, run.input.run_id, run.input.project)
        if not spec.keys:
            return
        try:
            started = await run.activity(READ_STARTED_TASKS, spec, CheckedTasks)
        except ActivityError as exc:
            run.raise_if_stopped()
            msg = f"which tasks a run has started could not be read, nothing landed: {exc.cause or exc}. Commit again."
            raise CommitError(msg) from exc
        problem = started_refusal(proposal, task_key, started, run.input.run_id, self.writing_since)
        if problem is not None:
            msg = f"nothing landed: {problem}"
            raise CommitError(msg)

    async def write(self, proposal: Proposal, *, task_key: str | None = None) -> ApplyResult:
        """
        Write `proposal` through the task source and record what it wrote: the run's `tasks` output and its step's.

        `task_key`: the planning session's own task (a gate's chat's: the gated run's), which the proposal's `subject`
        says what becomes of (`ApplyProposalInput`).
        """
        run = self.run
        if run.input.dry:  # writes no task: the proposal stays recorded on its step (`fact.sdk.dry_runs`)
            return ApplyResult()
        fresh = self.writing_since is None
        if fresh:
            self.writing_since = workflow.now()
        spec = ApplyProposalInput(
            run_id=run.input.run_id,
            project=run.input.project,
            proposal=proposal,
            task_key=task_key,
            author=self.committed_by,
            session_url=run.input.run_url or "",
            idea=task_key is not None and self._idea(),
            human=task_key is not None and self._human(),
            gate=task_key is not None and self._gate(),
            writing_since=self.writing_since,
        )
        try:
            result = await run.activity(APPLY_PROPOSAL, spec, ApplyResult)
        except ActivityError as exc:
            if fresh and _refused_at_once(exc):  # it wrote nothing: nothing of this run started since
                self.writing_since = None
            raise
        replaced = [result.replaced] if result.replaced else []
        await run.lifecycle.record_tasks(result.created, [*result.edited, *replaced], result.closed)
        await run.lifecycle.record_step_tasks(list(result.created.values()), [*result.edited, *replaced], result.closed)
        return result

    def _idea(self) -> bool:
        """Whether the session's task was an idea (`fact:idea`) when the run started: a commit never leaves it one."""
        return label_state(self.run.input.task.labels) == "idea"

    def _human(self) -> bool:
        """Whether the session's task is a human task (`type:human`): no run follows an answer to it."""
        return is_human_task(self.run.input.task.labels)

    def _gate(self) -> bool:
        """Whether the session is a gate's chat: its plan is about the gated run's task (`RunInput.plan_task`)."""
        return self.run.input.plan_task is not None


def _fact_text(proposal: Proposal) -> PRDescription:
    """Return the `.fact/` PR's title and description; the session refuses a commit without them."""
    if proposal.fact_pr is None:
        msg = "the proposal has no title and description for the `.fact/` PR (fact_pr)"
        raise CommitError(msg)
    return PRDescription(title=proposal.fact_pr.title, body=proposal.fact_pr.body)


def _written(result: ApplyResult) -> str:
    """Say what the commit wrote: the keys created, edited and closed."""
    closed = [*result.closed, *([result.replaced] if result.replaced else [])]
    parts = [
        f"created {', '.join(result.created.values())}" if result.created else "",
        f"edited {', '.join(result.edited)}" if result.edited else "",
        f"closed {', '.join(closed)}" if closed else "",
    ]
    return "; ".join(p for p in parts if p) or "no task to write"


def _started_refusal(exc: ActivityError) -> str | None:
    """Return why Apply refused the proposal for a started task (`started_refusal`); else None."""
    refused = isinstance(exc.cause, ApplicationError) and exc.cause.type == STARTED_TASK_ERROR
    return exc.cause.message if refused else None


def _refused_at_once(exc: ActivityError) -> bool:
    """Whether Apply's first attempt was refused, so nothing was written: an attempt before a later one may have."""
    cause = exc.cause
    return isinstance(cause, ApplicationError) and cause.type == STARTED_TASK_ERROR and tuple(cause.details) == (1,)
