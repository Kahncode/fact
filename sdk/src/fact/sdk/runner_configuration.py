"""
Runner configuration errors: a machine of the run's pool is not set up for the work it was given.

Only a person can fix one, so it is no failure of the task: the run's pool is paused until a person resumes it, the run
waits without slot or workspace for the next pool that can take it, and what raised it runs again
(`PoolHoldSteps.wait_until_configured`, `docs/spec/runner-pools.md`, A runner configuration error pauses its pool). A chat, whose person is there, is told
instead and never waits.

fact makes its own from how an agent session ended (`configuration_error`) and from a `Script` naming a secret the
machine lacks (`script_configuration_error`). A project's workflow raises
`RunnerConfigurationError`, or a subclass of its own, for anything else its steps need from the machine: raised in a
step (a slot of `Checks` or `ChangeSet`), that step runs again after the wait; raised in `steps()`, `steps()` does.
"""

from collections.abc import Iterable

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.harness_protocol import MISSING_SECRETS_OUTPUT, SESSION_END_OUTPUT
    from fact.core.types import StepResult

CONFIGURE = "run `fact runner configure` on the machine"
ON_GITHUB = "on GitHub runners, set it in the repository's Actions secrets"


class RunnerConfigurationError(Exception):
    """
    The machine a run is on is not set up for the work it was given, such as a deploy key it lacks.

    Raise it, or a subclass of your own, from a workflow. fact pauses the run's pool until a person resumes it, tells the
    project's admins the message once, and then runs `steps()` again from its start (or the step whose slot raised it), on
    the project's next pool that can take the run or on this one once resumed, so check what the machine needs before the work that needs it. The run does not fail and its task is not held. The message
    says what is missing and how to fix it, never a secret's value; fact adds the machine's name.
    """

    def __init__(self, message: str = "") -> None:
        super().__init__(message)


class MissingSecretError(RunnerConfigurationError):
    """A step needs secrets the machine does not hold: their names, never a value, and `needed_by`, what needs them."""

    def __init__(self, names: Iterable[str], needed_by: str = "a step") -> None:
        self.names = sorted(names)
        self.needed_by = needed_by
        super().__init__(
            f"{needed_by} needs {', '.join(self.names)}, which is not set there: {CONFIGURE} or add it to the runner's `.env`, or {ON_GITHUB}"
        )


class RefusedCredentialError(RunnerConfigurationError):
    """The provider refused the credential `harness` signed in with, or found none; `detail` is what it said."""

    def __init__(self, harness: str, detail: str) -> None:
        self.harness = harness
        super().__init__(f"harness {harness} could not sign in: {CONFIGURE}, or {ON_GITHUB}. {detail}")


def configuration_error(result: StepResult, harness: str) -> RunnerConfigurationError | None:
    """Return the runner configuration error a session on `harness` ended with (`credential_error`), else None."""
    if result.outputs.get(SESSION_END_OUTPUT) != "credential_error":
        return None
    names = result.outputs.get(MISSING_SECRETS_OUTPUT)
    if isinstance(names, list) and names:
        return MissingSecretError([str(name) for name in names], f"harness {harness}")
    return RefusedCredentialError(harness, result.summary)


def script_configuration_error(result: StepResult, stage_id: str) -> MissingSecretError | None:
    """Return the runner configuration error of a `Script` step whose command never started for want of a secret."""
    names = result.outputs.get(MISSING_SECRETS_OUTPUT)
    if isinstance(names, list) and names:
        return MissingSecretError([str(name) for name in names], f"step {stage_id}")
    return None
