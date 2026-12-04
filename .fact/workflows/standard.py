"""
Standard: from a task to a PR, then through review to the merge (`docs/spec/07-reference-workflow.md`).

Implement (the workspace is prepared and set up for it); loop lint and test with fix sessions; review against the acceptance criteria, `address` if it asks for changes; `learn`; then `ship`, the
`ChangeSet` step (`fact.sdk.change_set_step`), which marks the task done, opens the PR (its description filled from
`.fact/templates/pr_body.md`, else the default template), loops CI with `fix_ci` sessions, merging the base only when
GitHub says the PR conflicts or is out of date, and once CI is green classifies the change set (by `ship`'s `classify`
rules): one routed `auto_merge` is merged by fact with `ship`'s `merge_method` while `ship`'s `auto_merge` is on, and
the run ends `merged` with no notification.
Otherwise the PRs are labeled `fact:needs-review`, `prs_ready` is sent and each PR follows GitHub's review flow: an
approval on its head merges it once CI is green there, whatever `auto_merge` says (a push on the way needs a new
approval); a review requesting changes gets a `review_reply` session whose replies fact posts, and whose `implement`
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
task reporting, stop, teardown, the run-end notifications and the cost comment (`fact.sdk.lifecycle`).
"""

from fact.sdk import (
    Agent,
    ChangeSet,
    Checks,
    ClassifyRules,
    Review,
    RunResult,
    Workflow,
    claude_code,
    review_context,
    workflow,
)

MAX_FIX_ATTEMPTS = 3
MAX_CI_FIX_ATTEMPTS = 2


@workflow("standard")
class Standard(Workflow):
    sandbox = "python"  # .fact/sandboxes/python/: Python 3.15, uv, Node, Claude Code and Chromium for Playwright
    harness = claude_code(model="opus")  # every agent step, review included: opus for now, `claude_code()` is sonnet

    implement = Agent("Implement")
    checks = Checks("Lint and test", ["lint", "test"], fix=implement, max_fixes=MAX_FIX_ATTEMPTS)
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
        # The paths that hand out secrets or run on the host always ask for a review
        # (`docs/spec/14-dogfooding-and-safety.md`, Until 1.0, fact's own work merges itself): under `merge_all` such a
        # change set still merges, and these paths are among the reasons of its after-merge comment; at 1.0 `merge_all`
        # becomes `merge` and they wait for a person first. The paths CI's deploy runs with the production secrets wait
        # for a person even now (`review_before_merge_paths`, decided 3 Dec 2026, #516). Schema and API changes go
        # through the classify session like any other code before 1.0 (no backwards compatibility).
        classify=ClassifyRules(
            always_review_paths=[
                ".fact/workflows/**",
                "factory/.fact/workflows/**",
                "worker/**",
                "sdk/**",
                "core/**",
            ],
            review_before_merge_paths=[
                ".github/**",
                ".railway/**",
                "docker/**",
                "deploy/**",
                "scripts/railway_config.py",
                "scripts/railway_deploy.py",
                "scripts/deploy_changes.py",
            ],
            review_spec_ambiguous=False,
        ),
    )

    async def steps(self) -> RunResult | None:
        review = await self._implemented()
        await self.learn()
        await self.ship(review=review)
        return None

    async def rework(self, context: str) -> Review:
        """Run the chain again from implement, with the review that asked for changes as its steering."""
        review = await self._implemented(context)
        await self.learn()
        return review

    async def _implemented(self, context: str = "") -> Review:
        """Implement (with `context`), loop the checks, review and address it; return the review."""
        await self.implement(context)
        await self.checks()
        review = (await self.review()).answer
        if review is not None and review.needs_changes:  # one round in v0; `address` loops the checks again
            await self.address(review_context(review))
        return review or Review()
