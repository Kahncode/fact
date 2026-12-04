"""
The step limits every run starts from; a project's `step_defaults` in `.fact/project.yaml` overrides any value.

A run carries its project's overrides (`RunInput.step_defaults`); `resolve` fills in the values it leaves out.
`HARNESS` is the harness of an agent session whose step and workflow name none (`fact.sdk.harness`).
"""

from fact.core.step_defaults import AgentStepDefaults, ShellStepDefaults, StepDefaultsConfig
from fact.sdk.harnesses import claude_code

HARNESS = claude_code()  # Claude Code on its default model, signed in with `secret("CLAUDE_CODE_OAUTH_TOKEN")`

SECONDS_PER_MINUTE = 60

# permission_mode unset: the runner pool's default. Claude Code's "auto" on `local` (checks on, a classifier decides,
# nobody is prompted), "bypassPermissions" on `docker` (checks off: the container is the boundary).
SDK_STEP_DEFAULTS = StepDefaultsConfig(
    agent=AgentStepDefaults(timeout_minutes=60.0, max_turns=300),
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
