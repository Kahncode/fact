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
  replaces it for any other logic, with a callable or with a `Script` (`describe=Script(..., input=ChangeSetFacts,
  output=PRDescription)`: its input the run's facts, its result the title and body; inline, its stage is
  `describe`). Whatever the body, the framework adds its footer (`## Review` once classified, the
  marker, the task's issue and the run link).
- `open` (`push_and_open`): push the branch and open or update the PRs with the description.
- `ci_fix` (an `Agent`, by default stage `fix_ci`, or a callable): one fix session with the failing jobs as its
  context; it returns whether the fix passed. At most `max_ci_fixes` per CI loop; a fix during which the branch took the
  base (a question answered across a fresh workspace's catch-up) is not counted, and CI is read on the new head.
- `merge` (`merge_directly`): merge the PRs with the step's `merge_method`, each only at the head CI passed on (the
  head-SHA guard).

`redescribe` (none by default) is an `Agent` describing the change again once CI is green, before classify, and after a
rework: `redescribe=Agent("Describe the change", prompt="describe_change", answer=ChangeDescription, pr_text=False,
ask=False, writes=False)`, inline its stage is `describe_change`. From the final diff it answers the title, the summary,
the assumptions that still hold and each criterion's verdict, which `describe` then fills the open PRs with. A
criterion it finds unmet waits for a person under any `on_green` (`fact.sdk.redescribe`). It changes no file: a session
that did is undone and its answer dropped.

How it merges and classifies are the step's own arguments: `merge_method` (`squash`, `merge` or `rebase`, default
`squash`), `auto_merge` (default on: fact merges a change set routed `auto_merge` itself) and `classify`
(`ClassifyRules`: the path globs `classify_signals` matches, and whether an ambiguous spec forces a review). The
project's own `classify:` paths in `.fact/project.yaml` (`RunInput.classify`) are added to the step's (`classify_on`),
so a workflow shared by several projects needs no paths of its own.

`classifier` (none by default) is a `Script` asking a decision model what the classify session is asked, beside each
classification: `classifier=Script(..., output=ClassifierAnswer, workspace=False)`, its input a `ClassifierInput`,
inline its stage is `classifier`. The PR's `## Review` compares the two. It decides nothing, and without an answer the
run goes on (`fact.sdk.classifier`).

`on_green="merge"` classifies the change set once CI is green and merges one routed `auto_merge` when the step's
`auto_merge` is on; anything else, and every change set with `on_green="wait"`, waits for review. `on_green="merge_all"` classifies too but merges
any change set as an auto-merge, and one classify would have sent to review gets a PR comment mentioning the repository
owner with the reasons, to review after the merge. A review asking for
changes that its `review_reply` session decides to `implement` runs the workflow's `rework(context)` (the chain from
`rework`, the stage the manifest loops back to), then pushes and loops CI again; a Comment review gets a reply-only
round (the same session, deciding only `reply`), and the PR waits again. An approval holds through fact's own pushes:
an approved PR is synced with its base (at most `max_approved_syncs` times) and fixed for CI without a new approval.

A call's `harness` (`await self.ship(review=review, harness=codex())`) runs every agent session that call starts on
it, over each agent's own: the `ci_fix`, `redescribe`, classify, `review_reply` and conflict resolve sessions, and the fixes of the
checks a base merge runs again. The `rework` it calls is workflow code and passes its own; a slot of your own is too.
Nothing is kept on the declaration: the next call starts from the declared harnesses again.

A run without a change (`fact.sdk.changes`: no commit ahead of the base, a clean working tree) ships nothing: the call
pushes nothing, opens no PR, runs none of the stages above and returns None. A dry run (`fact.sdk.dry_runs`) stops
after `describe`: the change, ready to open as a PR, is its `result` output, with no push, PR, CI or review.
"""

from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any, Literal

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import DESCRIBE_CHANGE_SET
    from fact.core.activity_inputs import CriterionResult
    from fact.core.change_set_inputs import ChangeSetFacts, DescribeChangeSetInput, MergeResult, PRDescription
    from fact.core.classification import ClassifyRules, with_project_paths
    from fact.core.enums import StagePlace, StepExecutor
    from fact.core.harness_spec import Harness
    from fact.core.types import MergeMethod, PRRef, RunOutput
    from fact.sdk.base_sync import RESOLVE_STAGE, SYNC_STAGE
    from fact.sdk.change_set import first_repo
    from fact.sdk.change_set_ci import fix_ci_with_agent
    from fact.sdk.change_set_flow import MAX_APPROVED_SYNCS, MAX_BASE_SYNCS, ChangeSetFlow
    from fact.sdk.changes import skips_without_change
    from fact.sdk.ci_reruns import RERUN_STAGE
    from fact.sdk.classifier import CLASSIFIER_STAGE, checked_classifier
    from fact.sdk.classify import CLASSIFY_STAGE, LABEL_STAGE
    from fact.sdk.pull_requests import CI_STAGE, FIX_CI_STAGE, OPEN_PR_STAGE
    from fact.sdk.redescribe import REDESCRIBE_STAGE, checked_redescribe
    from fact.sdk.review import Review
    from fact.sdk.review_wait import REVIEW_REPLY_STAGE, REVIEW_STAGE
    from fact.sdk.run_machine import HarnessChooser
    from fact.sdk.script import Script
    from fact.sdk.stages import ManifestStage, Stage
    from fact.sdk.step_harnesses import call_harness
    from fact.sdk.steps import Agent, Step

if TYPE_CHECKING:
    from fact.sdk.run import Run

# what to do once CI is green: `merge` an `auto_merge` change set (else wait for review), `merge_all` (every one,
# telling the repository owner on the PR when classify asked for a review), or `wait` for review
OnGreen = Literal["merge", "merge_all", "wait"]
DescribeFn = Callable[["ChangeSet", "Run"], Awaitable[PRDescription]]
DescribeSlot = DescribeFn | Script[Any, Any]  # a `Script` runs with the change set's facts as its input
OpenSlot = Callable[["ChangeSet", "Run", PRDescription], Awaitable[list[PRRef]]]
CIFixSlot = Callable[["ChangeSet", "Run", str], Awaitable[bool]]
MergeSlot = Callable[["ChangeSet", "Run", list[PRRef]], Awaitable[MergeResult]]
DESCRIBE_STAGE = "describe"  # the stage of a `Script` filling the `describe` slot, unless it is declared itself


def change_set_facts(run: Run) -> ChangeSetFacts:
    """Return what the PR description is written from: the run's data and what its agents answered."""
    title, summary = run.pull_requests.pr_text()
    return ChangeSetFacts(
        repo=first_repo(run.input),
        task=run.input.task,
        title=title,
        summary=summary,
        check_results=list(run.check_results),
        criteria=list(run.criteria),
        assumptions=list(run.assumptions),
        spec_ambiguous=run.spec_ambiguous,
    )


async def describe_from_template(change_set: ChangeSet, run: Run) -> PRDescription:  # noqa: ARG001 - the slot's shape
    """Fill the project's PR template from the run's data and its agents' answers (the default `describe` slot)."""
    facts = change_set_facts(run)
    handle = await run.workspace()
    spec = DescribeChangeSetInput(run_id=run.input.run_id, handle=handle, home_repo=run.input.home_repo, **dict(facts))
    return await run.activity(DESCRIBE_CHANGE_SET, spec, PRDescription)


def describe_with_script(script: Script[Any, Any]) -> DescribeFn:
    """Return a `describe` slot running `script`: its input the change set's facts, its result the PR's text."""

    async def describe(change_set: ChangeSet, run: Run) -> PRDescription:  # noqa: ARG001 - the slot's shape
        result = await script.run_on(run, change_set_facts(run).model_dump(mode="json"))
        if result is None:
            msg = f"the describe script {script.id!r} declares no output: give it `output=PRDescription`"
            raise TypeError(msg)
        return PRDescription.model_validate(result.model_dump())

    return describe


async def push_and_open(change_set: ChangeSet, run: Run, description: PRDescription) -> list[PRRef]:  # noqa: ARG001
    """Push the branch, then open or update the PR with `description` (the default `open` slot)."""
    return await run.pull_requests.push(description)


async def merge_directly(change_set: ChangeSet, run: Run, prs: list[PRRef]) -> MergeResult:
    """Merge the PRs with the step's `merge_method`, each only at its pushed head (the default `merge` slot)."""
    return await run.pull_requests.merge_change_set(prs, change_set.merge_method)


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
        max_approved_syncs: int = MAX_APPROVED_SYNCS,
        merge_method: MergeMethod = "squash",
        auto_merge: bool = True,
        classify: ClassifyRules | None = None,
        describe: DescribeSlot | None = None,
        open: OpenSlot | None = None,  # noqa: A002 - the slot's name
        merge: MergeSlot | None = None,
        classifier: Script[Any, Any] | None = None,
        redescribe: Agent[Any] | None = None,
    ) -> None:
        super().__init__(label, StepExecutor.GITHUB)
        self.ci_fix: Agent[Any] | CIFixSlot = ci_fix or Agent("Fix CI", prompt=FIX_CI_STAGE)
        self.max_ci_fixes = max_ci_fixes
        self.on_green = on_green
        self.rework = rework
        self.max_base_syncs = max_base_syncs
        self.max_approved_syncs = max_approved_syncs
        self.merge_method: MergeMethod = merge_method
        self.auto_merge = auto_merge
        self.classify = classify or ClassifyRules()
        self.classifier = checked_classifier(classifier)
        self.redescribe = checked_redescribe(redescribe)
        self.describe_script = describe if isinstance(describe, Script) else None
        if isinstance(describe, Script):
            self.describe_slot: DescribeFn = describe_with_script(describe)
        else:
            self.describe_slot = describe or describe_from_template
        self.open_slot: OpenSlot = open or push_and_open
        self.ci_fix_slot: CIFixSlot = fix_ci_with_agent if isinstance(self.ci_fix, Agent) else self.ci_fix
        self.merge_slot: MergeSlot = merge or merge_directly

    def max_ci_fixes_on(self, run: Run) -> int:
        """Return the CI fix limit: the workflow file's `max_fixes` for stage `wait_for_ci`, else `max_ci_fixes`."""
        limit = run.stage(CI_STAGE).max_fixes
        return self.max_ci_fixes if limit is None else limit

    def classify_on(self, run: Run) -> ClassifyRules:
        """Return the rules classify runs by: the step's `classify`, the project's `classify:` paths added to its own."""
        return with_project_paths(self.classify, run.input.classify)

    def entries(self) -> list[ManifestStage]:
        """Return the change set's stages, the `ci_fix` agent's among them unless the workflow declares it itself."""
        alternative = StagePlace.ALTERNATIVE_PATH
        fix = self.ci_fix if isinstance(self.ci_fix, Agent) else None
        own_fix = fix is not None and fix.name_if_unnamed(FIX_CI_STAGE)  # an inline agent takes the stage `fix_ci`
        github, agent = StepExecutor.GITHUB, StepExecutor.AGENT
        script = self.describe_script
        own_script = script is not None and script.name_if_unnamed(DESCRIBE_STAGE)  # an inline one: `describe`
        entries = [*script.entries()] if own_script and script is not None else []
        entries += [
            ManifestStage(OPEN_PR_STAGE, "Open PR", github),
            ManifestStage(CI_STAGE, "Wait for CI", github, fix.id if fix is not None else None),
        ]
        if own_fix and fix is not None:
            entries.append(
                ManifestStage(
                    fix.id, fix.label, agent, OPEN_PR_STAGE, alternative, leaves_from=CI_STAGE, returns_to=OPEN_PR_STAGE
                )
            )
        # a fix's temporary cause re-runs the jobs
        entries.append(
            ManifestStage(
                RERUN_STAGE, "Re-run CI", github, None, alternative, leaves_from=CI_STAGE, returns_to=CI_STAGE
            )
        )
        if self.redescribe is not None and self.redescribe.name_if_unnamed(REDESCRIBE_STAGE):
            entries.append(ManifestStage(self.redescribe.id, self.redescribe.label, agent))
        if self.on_green != "wait":
            if self.classifier is not None and self.classifier.name_if_unnamed(CLASSIFIER_STAGE):
                entries += self.classifier.entries()
            entries += [
                ManifestStage(CLASSIFY_STAGE, "Classify", agent),
                ManifestStage(LABEL_STAGE, "Label PRs", github),
            ]
        rework = self.rework.entry_id if self.rework is not None else None
        return [
            *entries,
            ManifestStage(SYNC_STAGE, "Merge base branch", StepExecutor.SHELL),
            ManifestStage(
                RESOLVE_STAGE,
                "Resolve conflicts",
                agent,
                SYNC_STAGE,
                alternative,
                leaves_from=SYNC_STAGE,
                returns_to=SYNC_STAGE,
            ),
            ManifestStage(REVIEW_STAGE, "Wait for review", StepExecutor.GATE),
            # it goes back past the change set, to `rework`: no stage near it to return to
            ManifestStage(REVIEW_REPLY_STAGE, "Reply to review", agent, rework, alternative, leaves_from=REVIEW_STAGE),
        ]

    async def run_on(
        self,
        run: Run,
        *,
        review: Review | None = None,
        criteria: Sequence[CriterionResult] | None = None,
        harness: Harness | HarnessChooser | None = None,
    ) -> RunOutput | None:
        """
        Open the change set and take it to its end; return its output.

        `review` (the review session's answer) gives the PR its criteria as reviewed and the classify session its
        result; `criteria` alone replaces the criteria. `harness` is this call's, for every agent session it starts.
        A run without a change (`fact.sdk.changes`) has nothing to
        ship: no push, no remote branch and no PR, and it returns None. A dry run ends at the change described: its
        `result` output (`fact.sdk.dry_runs.ready`), with no push, PR, CI or review.
        """
        harness = call_harness(self, harness)
        if await skips_without_change(run, OPEN_PR_STAGE):
            return None
        if review is not None:
            run.criteria = list(review.criteria)
        if criteria is not None:
            run.criteria = list(criteria)
        if run.input.dry:  # a change ready to open as a PR: described, never pushed (`fact.sdk.dry_runs`)
            return await run.dry_runs.ready(await self.describe_slot(self, run))
        return await ChangeSetFlow(self, run, review, harness).ship()
