"""
A `ChangeSet`'s classifier: a project's `Script` asking a decision model what the classify session is asked.

Classify runs it on the same change set just before its session (`fact.sdk.classify`), and the PR's `## Review` shows
both. Alone it decides nothing: a change set waits for a person when both ask for a review. It never fails the run: without a secret its `env` names on the run's machine it
is not started, and a script that fails, runs out of time or answers something invalid is a `ClassifierAnswer` saying
why there is none. It runs before the session rather than at once with it: a session may leave its machine (a paused
pool, a usage limit), which would take the workspace away from a script still running.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.classification import ClassifierAnswer, ClassifierInput, ClassifierRepo
    from fact.core.harness_spec import Secret
    from fact.core.payload_text import limit_text
    from fact.core.types import PRRef
    from fact.sdk.runner_configuration import MissingSecretError
    from fact.sdk.script import Script

if TYPE_CHECKING:
    from fact.sdk.run import Run

CLASSIFIER_STAGE = "classifier"  # the stage of a classifier declared inline, in the `ChangeSet`
REASON_MAX_BYTES = 500  # of a script's failure, in the PR; its step has the whole log


def checked_classifier(script: Script[Any, Any] | None) -> Script[Any, Any] | None:
    """Return `script`, refused when its answer could not be read or it could change what CI passed on."""
    if script is None:
        return None
    if not isinstance(script, Script) or script.output is not ClassifierAnswer:
        msg = "`classifier` is a `Script` with `output=ClassifierAnswer`"
        raise TypeError(msg)
    if script.writes:
        msg = "`classifier` only reads the change: give its `Script` `writes=False` or `workspace=False`"
        raise TypeError(msg)
    return script


async def ask_classifier(run: Run, script: Script[Any, Any], prs: Sequence[PRRef]) -> ClassifierAnswer:
    """Run the classifier on the PRs' heads; return its answer, or one saying why there is none."""
    try:
        handle = await run.workspace()
        for value in script.env.values():
            if isinstance(value, Secret) and not await run.has_secret(value.secret):
                return ClassifierAnswer(no_answer=f"the runner has no `{value.secret}`")
        branches = {r.full_name: r.default_branch for r in run.input.repos}
        repos = [
            ClassifierRepo(
                full_name=pr.repo, path=handle.repos[pr.repo], base=f"origin/{branches[pr.repo]}", head=pr.head_sha
            )
            for pr in prs
        ]
        answer, step = await script.step(run, ClassifierInput(repos=repos).model_dump(mode="json"))
    except ActivityError as exc:
        return _none(f"the classifier failed: {exc.cause or exc}")
    except MissingSecretError as exc:  # the run changed machine since it was asked
        return _none(str(exc))
    return answer or _none(f"the classifier failed: {step.summary}")


def _none(why: str) -> ClassifierAnswer:
    workflow.logger.warning("no classifier answer: %s", why)
    return ClassifierAnswer(no_answer=limit_text(why, REASON_MAX_BYTES))
