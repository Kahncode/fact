"""
The `ChangeSet` step type: from the reviewed change to its PRs, through CI, to the merge or a person's review.

```python
class Standard(Workflow):
    ship = ChangeSet(ci_fix=Agent("Fix CI", prompt="fix_ci"), max_ci_fixes=2, on_green="merge", rework=implement)

    async def steps(self) -> None:
        ...
        await self.ship(review=review)  # the change set output
```

A call opens the change set and runs the framework's path to its end (`fact.sdk.change_set_flow`): the CI loop with
`ci_fix` sessions, the base merged only when GitHub says a PR conflicts or a merge is refused as out of date, the
head-SHA guard, then merge or wait for review. It returns the change set output (`RunOutput`, `merged` or `closed`);
a loop out of attempts ends the run `needs_human`. Its slots, each replaceable by a callable of the same shape:

- `describe` (`describe_from_template`): the PR's title and body. The default fills the project's
  `.fact/templates/pr_body.md` (or the default template) from the run's data and its agents' answers; a project
  replaces it for any other logic. Whatever the body, the framework adds its footer (`## Review` once classified, the
  marker, the task's issue and the run link), and the lifecycle posts the cost comment.
- `open` (`push_and_open`): push the branch and open or update the PRs with the description.
- `ci_fix` (an `Agent`, by default stage `fix_ci`, or a callable): one fix session with the failing jobs as its
  context; it returns whether the fix passed. At most `max_ci_fixes` per CI loop.
- `merge` (`merge_directly`): merge the PRs, each only at the head CI passed on (the head-SHA guard).

`on_green="merge"` classifies the change set once CI is green and merges one routed `auto_merge` in a project whose
`auto_merge` is on; anything else, and every change set with `on_green="wait"`, waits for review. A review asking for
changes that its `review_reply` session decides to `implement` runs the workflow's `rework(context)` (the chain from
`rework`, the stage the manifest loops back to), then pushes and loops CI again.
"""

from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any, Literal

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        DESCRIBE_CHANGE_SET,
        CriterionResult,
        DescribeChangeSetInput,
        MergeResult,
        PRDescription,
    )
    from fact.core.enums import StepKind
    from fact.core.types import PRRef, RunOutput
    from fact.sdk.base_sync import RESOLVE_STAGE, SYNC_STAGE
    from fact.sdk.change_set import first_repo
    from fact.sdk.change_set_flow import MAX_BASE_SYNCS, ChangeSetFlow
    from fact.sdk.classify import CLASSIFY_STAGE, LABEL_STAGE
    from fact.sdk.pull_requests import CI_STAGE, FIX_CI_STAGE, OPEN_PR_STAGE
    from fact.sdk.review import Review
    from fact.sdk.review_wait import REVIEW_REPLY_STAGE, REVIEW_STAGE
    from fact.sdk.stages import ManifestStage, Stage
    from fact.sdk.steps import Agent, Step

if TYPE_CHECKING:
    from fact.sdk.run import Run

OnGreen = Literal["merge", "wait"]
DescribeSlot = Callable[["ChangeSet", "Run"], Awaitable[PRDescription]]
OpenSlot = Callable[["ChangeSet", "Run", PRDescription], Awaitable[list[PRRef]]]
CIFixSlot = Callable[["ChangeSet", "Run", str], Awaitable[bool]]
MergeSlot = Callable[["ChangeSet", "Run", list[PRRef]], Awaitable[MergeResult]]


async def describe_from_template(change_set: ChangeSet, run: Run) -> PRDescription:  # noqa: ARG001 - the slot's shape
    """Fill the project's PR template from the run's data and its agents' answers (the default `describe` slot)."""
    title, summary = run.pull_requests.pr_text()
    spec = DescribeChangeSetInput(
        run_id=run.input.run_id,
        handle=await run.workspace(),
        home_repo=run.input.home_repo,
        repo=first_repo(run.input),
        task=run.input.task,
        title=title,
        summary=summary,
        check_results=list(run.check_results),
        criteria=list(run.criteria),
        assumptions=list(run.assumptions),
        spec_ambiguous=run.spec_ambiguous,
    )
    return await run.activity(DESCRIBE_CHANGE_SET, spec, PRDescription)


async def push_and_open(change_set: ChangeSet, run: Run, description: PRDescription) -> list[PRRef]:  # noqa: ARG001
    """Push the branch, then open or update the PR with `description` (the default `open` slot)."""
    return await run.pull_requests.push(description)


async def fix_ci_with_agent(change_set: ChangeSet, run: Run, context: str) -> bool:
    """Run a fresh session at the `ci_fix` agent's stage with the failing jobs (the default `ci_fix` slot)."""
    fix = change_set.ci_fix
    if not isinstance(fix, Agent):
        return False
    return (await fix.session(run, context, pr_text=False)).passed


async def merge_directly(change_set: ChangeSet, run: Run, prs: list[PRRef]) -> MergeResult:  # noqa: ARG001
    """Merge the PRs with the project's `merge_method`, each only at its pushed head (the default `merge` slot)."""
    return await run.pull_requests.merge_change_set(prs, run.input.merge_method)


class ChangeSet(Step):
    """The change set's whole path, from its PRs to the merge; its stages are the framework's."""

    needs_workspace = True
    asks = True  # its fix and resolve sessions may ask a person

    def __init__(  # noqa: PLR0913 - the step's options and its slots, each a keyword
        self,
        label: str = "Change set",
        *,
        ci_fix: Agent[Any] | CIFixSlot | None = None,
        max_ci_fixes: int = 2,
        on_green: OnGreen = "merge",
        rework: Stage | None = None,
        max_base_syncs: int = MAX_BASE_SYNCS,
        describe: DescribeSlot | None = None,
        open: OpenSlot | None = None,  # noqa: A002 - the slot's name
        merge: MergeSlot | None = None,
    ) -> None:
        super().__init__(label, StepKind.GITHUB)
        self.ci_fix: Agent[Any] | CIFixSlot = ci_fix or Agent("Fix CI", prompt=FIX_CI_STAGE)
        self.max_ci_fixes = max_ci_fixes
        self.on_green = on_green
        self.rework = rework
        self.max_base_syncs = max_base_syncs
        self.describe_slot: DescribeSlot = describe or describe_from_template
        self.open_slot: OpenSlot = open or push_and_open
        self.ci_fix_slot: CIFixSlot = fix_ci_with_agent if isinstance(self.ci_fix, Agent) else self.ci_fix
        self.merge_slot: MergeSlot = merge or merge_directly

    def entries(self) -> list[ManifestStage]:
        """Return the change set's stages, the `ci_fix` agent's among them unless the workflow declares it itself."""
        fix = self.ci_fix if isinstance(self.ci_fix, Agent) else None
        own_fix = fix is not None and fix.name_if_unnamed(FIX_CI_STAGE)  # an inline agent takes the stage `fix_ci`
        github, agent = StepKind.GITHUB, StepKind.AGENT
        entries = [
            ManifestStage(OPEN_PR_STAGE, "Open PR", github),
            ManifestStage(CI_STAGE, "Wait for CI", github, fix.id if fix is not None else None),
        ]
        if own_fix and fix is not None:
            entries.append(ManifestStage(fix.id, fix.label, agent, OPEN_PR_STAGE))
        if self.on_green == "merge":
            entries += [
                ManifestStage(CLASSIFY_STAGE, "Classify", agent),
                ManifestStage(LABEL_STAGE, "Label PRs", github),
            ]
        rework = self.rework.id if self.rework is not None else None
        return [
            *entries,
            ManifestStage(SYNC_STAGE, "Merge base branch", StepKind.SHELL),
            ManifestStage(RESOLVE_STAGE, "Resolve conflicts", agent, SYNC_STAGE),
            ManifestStage(REVIEW_STAGE, "Wait for review", StepKind.GATE),
            ManifestStage(REVIEW_REPLY_STAGE, "Reply to review", agent, rework),
        ]

    async def run_on(
        self, run: Run, *, review: Review | None = None, criteria: Sequence[CriterionResult] | None = None
    ) -> RunOutput:
        """
        Open the change set and take it to its end; return its output.

        `review` (the review session's answer) gives the PR its criteria as reviewed and the classify session its
        result; `criteria` alone replaces the criteria.
        """
        if review is not None:
            run.criteria = list(review.criteria)
        if criteria is not None:
            run.criteria = list(criteria)
        return await ChangeSetFlow(self, run, review).ship()
