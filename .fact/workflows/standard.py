"""
Standard: from a task to a PR, then through review to the merge (`docs/spec/standard-workflow.md`).

Implement (the workspace is prepared and set up for it); loop lint (which fixes what it can) and test, each its own
stage, with fix sessions; review against the acceptance criteria, `address` if it asks for changes; `learn`; then
`ship`, the `ChangeSet` step (`fact.sdk.change_set_step`), which marks the task done, opens the PR (its description filled from
`.fact/templates/pr_body.md`, else the default template), loops CI with `fix_ci` sessions, merging the base only when
GitHub says the PR conflicts or is out of date, and once CI is green classifies the change set (by `ship`'s `classify`
rules and the project's `classify:` paths): one routed `auto_merge` is merged by fact with `ship`'s `merge_method` while `ship`'s `auto_merge` is on, and
the run ends `succeeded`, its change set output `merged`, with no notification.
Otherwise the PRs are labeled `fact:needs-review`, `prs_ready` is sent and each PR follows GitHub's review flow: an
approval merges it once CI is green on its head, whatever `auto_merge` says (it holds through fact's own pushes, which
fact notes on the merged PR); a review requesting changes gets a `review_reply` session whose replies fact posts, and whose `implement`
runs `rework`, the chain again from implement on the same PR (never classified again), while `reply` changes nothing;
then the reviewer is asked again. A Comment review gets the same session, whose only decision is `reply`: its replies
are posted, nothing changes, no review is asked again and the PR waits again. The run ends once every PR is merged or closed: it ends `succeeded`, its change set
output `merged` if all were merged, else `closed`. Checks out of fixes ask a person at the `needs_human` gate (approve
tries again, reject ends the run `needs_human`); base sync and CI out of attempts end the run `needs_human`, with no
gate. An agent that is blocked with a `question` asks it on the task (`fact.sdk.asking`): a person's answer resumes
it, and one who stops it ends the run `needs_human`, like an agent blocked without a question; one that errors ends it
`failed`. Every agent step but `learn` is required: one that does not pass ends the run (`fact.sdk.steps`); a `learn`
that does not pass leaves the docs as they were. The PR title and summary come from `implement`, then from an `address`
whose change alters what the PR does (one that answers none keeps the earlier text); `learn` only updates the docs,
limited to `docs/**` and `**/*.md` (`Agent(paths=...)`): one that changes any other path is restored, pushes nothing and
fails. A run whose implement changed nothing (a design or an investigation, delivered as a follow-up) runs no check,
`review`, `address`, `learn` or `ship` (`needs_change`, `fact.sdk.changes`): it pushes nothing, opens no PR and ends
once its follow-ups are filed. The framework runs the lifecycle around `steps()`: the start and end,
task reporting, stop, teardown, and the run-end notifications (`fact.sdk.lifecycle`).

The `coder` experiment (`.fact/project.yaml`) writes the code on another harness: its variant's harness runs
implement, the checks' fixes, address and every session of `ship` (its CI fixes among them), in `rework` too; review
and learn stay on the workflow's. The default, and every project that does not declare `coder` (one extending
`stock`), runs every step on the workflow's harness, as without it.

The workflow's harness is chosen before each session from what the machine that runs it has (`claude_or_codex`): Claude
Code when its CLI and a sign-in are there, else Codex. It is the class's, so the framework's own sessions (a question's
answer, a conflict's resolve, the follow-ups' dedupe) follow the machine too.
"""

from fact.sdk import (
    Agent,
    ChangeSet,
    Checks,
    ClassifyRules,
    Harness,
    Review,
    RunMachine,
    RunResult,
    Workflow,
    claude_code,
    codex,
    pi,
    review_context,
    workflow,
)

MAX_FIX_ATTEMPTS = 3
MAX_CI_FIX_ATTEMPTS = 2
CODER = "coder"  # the experiment on the harness that writes the code
# each `coder` variant's harness; the default runs on the workflow's
CODERS: dict[str, Harness] = {"codex": codex(), "pi": pi(provider="openrouter", model="z-ai/glm-5.4")}
CLAUDE_CODE = claude_code(model="opus")  # every agent step, review included: opus for now, `claude_code()` is sonnet
CODEX = codex()


async def claude_or_codex(run: RunMachine) -> Harness:
    """Return Claude Code when the session's machine can use it, else Codex."""
    return CLAUDE_CODE if await run.can_use_harness(CLAUDE_CODE) else CODEX


@workflow("standard")
class Standard(Workflow):
    harness = claude_or_codex

    implement = Agent("Implement")
    checks = Checks(["lint", "test"], fix=implement, max_fixes=MAX_FIX_ATTEMPTS)
    # the agent steps that read the change declare it: in a run without one (a design) they are skipped, as are the
    # checks and `ship`, and the run only files its follow-ups
    review = Agent("Review", answer=Review, pr_text=False, writes=False, needs_change=True)  # reads only: no checkpoint
    address = Agent(
        "Address review", prompt="address_review", then=checks, needs_change=True
    )  # its title and summary, if any, replace
    # the docs only: a change to another path is undone and fails the step, and one that does not pass ends no run
    learn = Agent("Learn", required=False, pr_text=False, paths=["docs/**", "**/*.md"], needs_change=True)
    ship = ChangeSet(
        ci_fix=Agent("Fix CI", prompt="fix_ci"),
        max_ci_fixes=MAX_CI_FIX_ATTEMPTS,
        on_green="merge_all",
        rework=implement,
        merge_method="squash",
        auto_merge=True,
        # fact's classify paths are its `.fact/project.yaml` `classify:` (added to these rules); before 1.0 an ambiguous
        # spec is weighed by the classify session alone
        classify=ClassifyRules(
            review_spec_ambiguous=False,
        ),
    )

    async def steps(self) -> RunResult | None:
        coder = await self._coder()
        review = await self._implemented(coder=coder)
        await self.learn()
        await self.ship(review=review, harness=coder)
        return None

    async def rework(self, context: str) -> Review:
        """Run the chain again from implement, with the review that asked for changes as its steering."""
        review = await self._implemented(context, coder=await self._coder())
        await self.learn()
        return review

    async def _coder(self) -> Harness | None:
        """Return the harness the run's `coder` variant writes the code on; None: the workflow's, as by default."""
        assignment = await self.experiment(CODER)  # the exposure is recorded once, on the first read
        return CODERS[assignment.variant] if assignment is not None else None

    async def _implemented(self, context: str = "", *, coder: Harness | None = None) -> Review:
        """Implement (with `context`) on `coder`, loop the checks, review and address it; return the review."""
        await self.implement(context, harness=coder)
        await self.checks(harness=coder)
        review = (await self.review()).answer
        if review is not None and review.needs_changes:  # one round in v0; `address` loops the checks again
            await self.address(review_context(review), harness=coder)
        return review or Review()
