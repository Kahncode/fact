"""
Standard: from a task to a PR, then through review to the merge (`docs/spec/standard-workflow.md`).

Implement (the workspace is prepared and set up for it); loop lint (which fixes what it can) and test, each its own
stage, with fix sessions; review against the acceptance criteria, `address` if it asks for changes; `learn`; then
`ship`, the `ChangeSet` step (`fact.sdk.change_set_step`), which marks the task done, opens the PR (its description filled from
`.fact/templates/pr_body.md`, else the default template), loops CI with `fix_ci` sessions, merging the base only when
GitHub says the PR conflicts or is out of date, and once CI is green describes the change again from its final diff
(`redescribe`), updates the PR and classifies the change set (by `ship`'s `classify` rules and the project's `classify:` paths): one routed `auto_merge` is merged by fact with `ship`'s `merge_method` while `ship`'s `auto_merge` is on, and
the run ends `succeeded`, its change set output `merged`.
Otherwise the PRs are labeled `fact:needs-review`, `prs_ready` is sent and each PR follows GitHub's review flow: an
approval merges it once CI is green on its head, whatever `auto_merge` says (it holds through fact's own pushes, which
fact notes on the merged PR); a review requesting changes gets a `review_reply` session whose replies fact posts, and whose `implement`
runs `rework`, the chain again from implement on the same PR (described again once CI is green, never classified again), while `reply` changes nothing;
then the reviewer is asked again. A Comment review gets the same session, whose only decision is `reply`: its replies
are posted, nothing changes, no review is asked again and the PR waits again. The run ends once every PR is merged or closed: it ends `succeeded`, its change set
output `merged` if all were merged, else `closed`. Checks out of fixes ask a person at the `needs_human` gate (approve
tries again, reject ends the run `needs_human`); base sync and CI out of attempts end the run `needs_human`, with no
gate. An agent that is blocked with a `question` asks it on the task (`fact.sdk.asking`): a person's answer resumes
it, and one who stops it ends the run `needs_human`, like an agent blocked without a question; one that errors ends it
`failed`. Every agent step but `learn` is required: one that does not pass ends the run (`fact.sdk.steps`); a `learn`
that does not pass leaves the docs as they were. The PR title and summary come from `implement`, then from an `address`
whose change alters what the PR does (one that answers none keeps the earlier text), until
`redescribe` replaces them; `learn` only updates the docs, limited to `docs/**` and `**/*.md` (`Agent(paths=...)`): one that changes any other path is restored, pushes nothing and
fails. A run whose implement changed nothing (a design or an investigation, delivered as a follow-up) runs no check,
`review`, `address`, `learn` or `ship` (`needs_change`, `fact.sdk.changes`): it pushes nothing, opens no PR and ends
once its follow-ups are filed. The framework runs the lifecycle around `steps()`: the start and end,
task reporting, stop, teardown, and the notifications no workflow may forget (`fact.sdk.lifecycle`). The workflow sends
its own at two ends (`_tell`): nothing to change, and a change fact merged for the person who started the run.

The `coder` experiment (`.fact/project.yaml`) writes the code on another harness, Codex on the model its variant's
payload names (`codex_sol`, `codex_astra`) or Pi (`pi`). That harness runs implement, the checks' fixes, address
and every session of `ship` (its CI fixes, `redescribe` and classify among them), in `rework` too; review and learn
stay on the workflow's. The default, and every project that does not declare `coder` (one extending
`stock`), runs every step on the workflow's harness, as without it.

The workflow's harness is chosen before each session from what the machine that runs it has (`OPUS_OR_ASTRA`): Claude
Code on Opus when its CLI and a sign-in are there, else Codex on Astra. It is the class's, so the framework's own
sessions (a question's answer, a conflict's resolve, the follow-ups' dedupe) follow the machine too.

A run without a `coder` variant compares that default with the provider's other model: `sonnet_coder` on Claude Code and
`sol_coder` on Codex for a trivial or standard run, `sonnet_coder_complex` and `sol_coder_complex` for a complex one, so
none counts another's runs. The variant (`sonnet`, `sol`) runs implement, the checks' fixes and address, in `rework` too.
The experiment is read as each of those sessions starts, once its machine is known (`_provider_coder`): a run is exposed
to those of a provider only when that one writes its code, and one that moves to a pool of the other provider goes on
with that one's variant or default. Every session of `ship` stays on the workflow's harness with review and learn: a
harness given to its call would move classify too.

`ship`'s classifier (`_classifier.py`) asks a decision model on OpenRouter, the classify session's questions about the
same change. The PR's `## Review` compares the two, and a change both ask a review for waits for a person. Without
`OPENROUTER_API_KEY` on the runner, or without a valid answer, the section says why there is none
(`fact.sdk.classifier`).
"""

import json

from fact.sdk import (
    Agent,
    ChangeDescription,
    ChangeSet,
    Checks,
    ClassifierAnswer,
    ClassifierInput,
    ClassifyRules,
    Harness,
    HarnessChooser,
    Review,
    RunMachine,
    RunResult,
    Script,
    Workflow,
    codex,
    pi,
    review_context,
    secret,
    workflow,
)

from ._classifier import ASK_CLASSIFIER, CLASSIFIER
from ._harnesses import OPUS, OPUS_OR_ASTRA, SOL, SONNET

MAX_FIX_ATTEMPTS = 3
MAX_CI_FIX_ATTEMPTS = 2
CODER = "coder"  # the experiment on the harness that writes the code
# its `pi` variant, on OpenRouter's router for coding agents; the others are Codex on their payload's model
PI = pi(provider="openrouter", model="openrouter/auto-code")
# each provider's experiment on its other model writing the code: of trivial and standard runs, then of complex ones
SONNET_CODERS = ("sonnet_coder", "sonnet_coder_complex")
SOL_CODERS = ("sol_coder", "sol_coder_complex")
PROVIDER_CODERS: dict[str, Harness] = {"sonnet": SONNET, "sol": SOL}  # their variants


@workflow("standard")
class Standard(Workflow):
    sandbox_args = ("--ulimit", "core=0")  # no memory dump of a crashed process in a clone
    harness = OPUS_OR_ASTRA  # every agent step, review included

    implement = Agent(
        "Implement", description="Writes the change the task asks for, and fixes what the checks after it find."
    )
    checks = Checks(["lint", "test"], fix=implement, max_fixes=MAX_FIX_ATTEMPTS)
    # the agent steps that read the change declare it: in a run without one (a design) they are skipped, as are the
    # checks and `ship`, and the run only files its follow-ups
    review = Agent(
        "Review",
        description="Reviews the change against the task's acceptance criteria.",
        answer=Review,
        pr_text=False,
        writes=False,  # reads only: no checkpoint
        needs_change=True,
    )
    address = Agent(  # its title and summary, if any, replace
        "Address review",
        description="Makes the changes Review asked for, when it asked for any.",
        prompt="address_review",
        then=checks,
        needs_change=True,
    )
    # the docs only: a change to another path is undone and fails the step, and one that does not pass ends no run
    learn = Agent(
        "Learn",
        description="Updates the docs with what this change taught.",
        required=False,
        pr_text=False,
        paths=["docs/**", "**/*.md"],
        needs_change=True,
    )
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
        # the PR's text and criteria again, from the final diff: reads only, asks no one
        redescribe=Agent(
            "Describe the change",
            prompt="describe_change",
            answer=ChangeDescription,
            pr_text=False,
            ask=False,
            writes=False,
        ),
        classifier=Script(
            "Classify (Jev)",
            description="Asks Jev, a decision model, whether the change needs a person's review. When it and the LLM"
            " both say yes, a person reviews it.",
            run=["python3", "-I", "-c", ASK_CLASSIFIER, json.dumps(CLASSIFIER)],
            input=ClassifierInput,
            output=ClassifierAnswer,
            workspace=False,  # it runs outside the clones, and reads them by path
            max_duration="3m",
            env={"OPENROUTER_API_KEY": secret("OPENROUTER_API_KEY")},
        ),
    )

    async def steps(self) -> RunResult | None:
        coder = await self._coder()
        review = await self._implemented(coder=coder or self._provider_coder)
        await self.learn()
        await self.ship(review=review, harness=coder)  # never the provider's: it would run classify too
        await self._tell()
        return None

    async def _tell(self) -> None:
        """Tell a person of the two good ends they may not expect (`docs/spec/standard-workflow.md`, What it tells)."""
        if (reason := self.nothing_to_change) is not None:
            await self.notify(f"{self.task_name}: nothing to change", reason, severity="warning")
        elif self.started_by_person and self.merged_by_fact:  # they asked for it, and nobody asked them to review it
            prs = self.prs
            merged = f"PR #{prs[0].number}" if len(prs) == 1 else f"{len(prs)} PRs"
            await self.notify(
                f"{self.task_name}: fact merged {merged}",
                "" if len(prs) == 1 else "\n".join(f"- {pr.url}" for pr in prs),
                link=prs[0].url,
            )

    async def rework(self, context: str) -> Review:
        """Run the chain again from implement, with the review that asked for changes as its steering."""
        review = await self._implemented(context, coder=await self._coder() or self._provider_coder)
        await self.learn()
        return review

    async def _coder(self) -> Harness | None:
        """Return the harness the run's `coder` variant writes the code on; None: the workflow's, as by default."""
        assignment = await self.experiment(CODER)  # the exposure is recorded once, on the first read
        if assignment is None:
            return None
        return PI if assignment.variant == "pi" else codex(model=assignment.payload["model"])

    async def _provider_coder(self, run: RunMachine) -> Harness:
        """Return what writes the code on the session's machine: its provider's default, or the run's variant of it."""
        default = await OPUS_OR_ASTRA(run)
        simple, hard = SONNET_CODERS if default == OPUS else SOL_CODERS
        assignment = await self.experiment(hard if self.input.complexity == "complex" else simple)
        return PROVIDER_CODERS[assignment.variant] if assignment is not None else default

    async def _implemented(self, context: str = "", *, coder: Harness | HarnessChooser) -> Review:
        """Implement (with `context`) on `coder`, loop the checks, review and address it; return the review."""
        await self.implement(context, harness=coder)
        await self.checks(harness=coder)
        review = (await self.review()).answer
        if review is not None and review.needs_changes:  # one round in v0; `address` loops the checks again
            await self.address(review_context(review), harness=coder)
        return review or Review()
