"""
Classify, a component of the run: route a change set whose CI is green to `auto_merge` or `human_review`.

`classify_signals` raises the rules' signals from the PRs' files on GitHub, a read-only agent session (`.fact/prompts/classify.md`) rates risk, door
and security, `fact.sdk.classification.decide` combines them, and `label_change_set` puts `fact:auto-merge` or
`fact:needs-review` on each PR and a `## Review` section in its description; that step's outputs hold the
classification. Signals that cannot be read, or a session with no valid answer, route to `human_review`.
`route_to_review` relabels a change set `fact:needs-review` when fact does not merge it after all (auto-merge off for
the step, GitHub refused the merge, or a CI job waits for a person to approve its deployment), adding why to its
reasons, and keeping everything else the change set was classified with. A `ChangeSet`'s `classifier` is asked the same
questions just before the session (`fact.sdk.classifier`): its answer is kept in the classification, once the route is
decided. The rules (`ClassifyRules`, the `ChangeSet` step's
`classify`) give `classify_signals` its globs and say whether an ambiguous spec forces a review.

`ClassifySteps` uses the run's `input`, `assumptions`, `spec_ambiguous`, `change_set`, `agents.session`,
`next_attempt`, `human.note_outcome` and `activity`.
"""

from collections.abc import Sequence
from typing import Any

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import CLASSIFY_SIGNALS, LABEL_CHANGE_SET
    from fact.core.change_set_inputs import ClassifySignalsInput, LabelChangeSetInput
    from fact.core.classification import Classification, ClassifyRules, ClassifySignal
    from fact.core.enums import StepOutcome
    from fact.core.harness_spec import Harness
    from fact.core.types import PRRef
    from fact.sdk.classification import ClassifyAnswer, classify_context, decide, parse_classify
    from fact.sdk.classifier import ask_classifier
    from fact.sdk.component import Component
    from fact.sdk.review import Review
    from fact.sdk.run_machine import HarnessChooser
    from fact.sdk.script import Script

CLASSIFY_STAGE = "classify"
LABEL_STAGE = "label_prs"


class ClassifySteps(Component):
    async def classify(  # noqa: PLR0913 - what to classify, and the session's options, each a keyword
        self,
        prs: Sequence[PRRef],
        review: Review | None = None,
        *,
        rules: ClassifyRules | None = None,
        prompt: str = "classify",
        stage_id: str = CLASSIFY_STAGE,
        harness: Harness | HarnessChooser | None = None,
        classifier: Script[Any, Any] | None = None,
        concerns: Sequence[str] = (),
    ) -> Classification:
        """
        Classify the open change set from the rules' signals and one read-only session, then label its PRs.

        `harness` is the session's (a `ChangeSet` call's); None, the workflow's. `classifier` is asked the same
        questions, and its answer only kept beside the session's. `concerns` are reasons for a person's review found
        before (an unmet criterion): whatever the session answers, they are among the classification's.
        """
        rules = rules or ClassifyRules()
        signals, problems = await self._classify_signals(prs, rules)
        run = self.run
        context = classify_context(review, signals, run.assumptions, spec_ambiguous=run.spec_ambiguous)
        compared = await ask_classifier(run, classifier, prs) if classifier is not None else None
        answer: ClassifyAnswer | str
        try:
            step = await run.agents.session(
                stage_id, prompt, context, pr_text=False, ask=False, writes=False, harness=harness
            )
            answer = parse_classify(step)
        except ActivityError as exc:  # timed out, interrupted twice, or the step could not start
            answer = f"the classify session failed: {exc.cause or exc}"
        forced = run.spec_ambiguous and rules.review_spec_ambiguous  # else only the session weighs it
        classification = decide(signals, answer, spec_ambiguous=forced, problems=[*concerns, *problems])
        classification = classification.model_copy(update={"classifier": compared})  # the route is decided without it
        workflow.logger.info("classified %s: %s", classification.route, "; ".join(classification.reasons))
        await self.label_change_set(prs, classification)
        return classification

    async def route_to_review(self, prs: Sequence[PRRef], classification: Classification, *why: str) -> Classification:
        """Send a change set fact will not merge to `human_review` after all: relabel its PRs, `why` added."""
        reasons = [*classification.reasons, *why]
        review = classification.model_copy(update={"route": "human_review", "reasons": reasons})
        await self.label_change_set(prs, review)
        return review

    async def _classify_signals(
        self, prs: Sequence[PRRef], rules: ClassifyRules
    ) -> tuple[list[ClassifySignal], list[str]]:
        """
        Raise the rules' signals from the PRs' files as GitHub lists them, never from the workspace.

        Signals that cannot be read raise `review_before_merge` when the rules list such paths: a change set whose
        files are unknown may touch one, so it waits for a person even under `merge_all`.
        """
        run = self.run.input
        spec = ClassifySignalsInput(
            run_id=run.run_id,
            project=run.project,
            task_key=run.task.key,
            prs=list(prs),
            schema_paths=rules.schema_paths,
            api_paths=rules.api_paths,
            always_review_paths=rules.always_review_paths,
            review_before_merge_paths=rules.review_before_merge_paths,
        )
        try:
            return await self.run.activity(CLASSIFY_SIGNALS, spec, list[ClassifySignal]), []
        except ActivityError as exc:
            unknown = [ClassifySignal(name="review_before_merge")] if rules.review_before_merge_paths else []
            return unknown, [f"the rules' signals could not be read: {exc.cause or exc}"]

    async def label_change_set(
        self, prs: Sequence[PRRef], classification: Classification, stage_id: str = LABEL_STAGE
    ) -> None:
        """Label each PR with its route and re-render its description with `## Review`; later pushes keep it."""
        run = self.run
        if run.change_set is None:
            msg = "no change set: call `open_change_set` first"
            raise RuntimeError(msg)
        update = {
            "classification": classification,
            "assumptions": list(run.assumptions),
            "spec_ambiguous": run.spec_ambiguous,
        }
        run.change_set = run.change_set.model_copy(update=update)
        spec = LabelChangeSetInput(
            run_id=run.input.run_id,
            change_set=run.change_set,
            prs=list(prs),
            stage_id=stage_id,
            attempt=run.next_attempt(stage_id),
        )
        await run.activity(LABEL_CHANGE_SET, spec, type(None))
        run.human.note_outcome(stage_id, spec.attempt, StepOutcome.PASSED)
