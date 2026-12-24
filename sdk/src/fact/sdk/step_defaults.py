"""
The step limits every run starts from; a project's `step_defaults` in `.fact/project.yaml` overrides any value.

A run carries its project's overrides (`RunInput.step_defaults`); `resolve` fills in the values it leaves out.
`HARNESS` is the harness of an agent session whose step and workflow name none (`fact.sdk.harness`).
"""

from datetime import timedelta

from fact.core.activity_specs import LIMIT_MARGIN
from fact.core.step_defaults import AgentStepDefaults, ShellStepDefaults, StepDefaultsConfig
from fact.core.step_limits import SECONDS_PER_MINUTE
from fact.sdk.harnesses import claude_code

HARNESS = claude_code()  # Claude Code on its default model, signed in with `secret("CLAUDE_CODE_OAUTH_TOKEN")`

# permission_mode unset: the runner pool's default. Claude Code's "auto" on `local` (checks on, a classifier decides,
# nobody is prompted), "bypassPermissions" on `docker` (checks off: the container is the boundary).
SDK_STEP_DEFAULTS = StepDefaultsConfig(
    agent=AgentStepDefaults(timeout_minutes=60.0, max_turns=300, max_continuations=3),
    shell=ShellStepDefaults(timeout_minutes=15.0),
)


def resolve(project: StepDefaultsConfig) -> StepDefaultsConfig:
    """Return the SDK's defaults with every value the project sets replaced by it; all but `permission_mode` are set."""
    return project.over(SDK_STEP_DEFAULTS)


def timeout_s(limits: AgentStepDefaults | ShellStepDefaults) -> float:
    """Return the step's timeout in seconds, from a resolved config."""
    if limits.timeout_minutes is None:
        msg = "step limits are not resolved: timeout_minutes is unset"
        raise ValueError(msg)
    return limits.timeout_minutes * SECONDS_PER_MINUTE


def activity_duration(limits: AgentStepDefaults | ShellStepDefaults) -> timedelta:
    """Return the activity's timeout: the step's limit, which the worker enforces, plus the margin to stop cleanly."""
    return timedelta(seconds=timeout_s(limits)) + LIMIT_MARGIN
