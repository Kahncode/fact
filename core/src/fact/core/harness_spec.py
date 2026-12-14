"""
A harness as a value: what an agent step runs its session with (`docs/spec/09-runners-and-harnesses.md`, Harnesses).

A project chooses each agent step's harness in its code (`fact.sdk.harness`, `fact.sdk.claude_code`): the command to
run in the sandbox by the harness protocol (`fact.core.harness_protocol`), its environment, its arguments, its model,
its tools in the harness's own names and the capabilities it declares (`resume`, `live_session`, `steer`). The value travels as data on
`AgentStepInput`: an environment value that is a secret is a `Secret`, its name only, filled by the runner from the
environment its pool supplies when it starts that command (`fact.worker.secrets`); its value is never in a payload.

A command starting with `fact-harness` is one of the harnesses fact ships: the runner runs it from the run's own
factory version (`fact.core.fact_harness`). Any other command runs as it is, from the sandbox's PATH.
"""

from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, model_validator

FACT_HARNESS = "fact-harness"  # the command of the harnesses fact ships: `fact-harness <name>`
RESUME = "resume"  # the capability of a harness that can resume a session it started
# the capability of a harness that keeps an interactive session's agent alive between turns (`fact.core.live_sessions`)
LIVE_SESSION = "live_session"
# the capability of a harness that takes a person's instruction into the session that is running
# (`fact.core.harness_protocol.STEERING_ENV`)
STEER = "steer"
ENV_NAME = r"^[A-Za-z_][A-Za-z0-9_]*$"  # an environment variable's name


class Secret(BaseModel):
    """A secret by its name: the runner fills it from its pool's environment (`.env`, the project's Actions secrets)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    secret: str = Field(pattern=ENV_NAME)


class Harness(BaseModel):
    """
    One harness value: `command` (an argument list) run in the sandbox by the harness protocol, with `environment`.

    `arguments` are added to the agent CLI's own, `model` is the model it asks for (None: its default), `tools` are the
    only tools its sessions get (empty: every tool), and `capabilities` what it declares it can do (`resume`).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    command: tuple[str, ...] = Field(min_length=1)
    environment: dict[str, str | Secret] = Field(default_factory=dict)
    arguments: tuple[str, ...] = ()
    model: str | None = None
    tools: tuple[str, ...] = ()
    capabilities: frozenset[str] = frozenset()

    @property
    def name(self) -> str:
        """Its name in the step's record: `fact-harness <name>`'s name, else the command's program."""
        if self.command[0] == FACT_HARNESS and len(self.command) > 1:
            return self.command[1]
        return PurePosixPath(self.command[0].replace("\\", "/")).name

    def can(self, capability: str) -> bool:
        return capability in self.capabilities

    def secret_names(self) -> list[str]:
        """Return the secrets its environment references, by name, sorted."""
        return sorted({v.secret for v in self.environment.values() if isinstance(v, Secret)})


CLAUDE_COMMAND = (FACT_HARNESS, "claude-code")


class AgentHarnesses(BaseModel):
    """Instance replacements for Claude Code declarations in factory and project workflows."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    default: Harness
    restricted: Harness | None = None  # tools for onboarding and configuration edits
    read_only: Harness | None = None  # tools for factory analysis, which may only read

    @model_validator(mode="after")
    def _check_profiles(self) -> AgentHarnesses:
        for name, profile in (
            ("default", self.default),
            ("restricted", self.restricted),
            ("read_only", self.read_only),
        ):
            if profile is not None and not profile.can(RESUME):
                msg = f"{name} must support resume for interactive steps and agent questions"
                raise ValueError(msg)
        for name, profile in (("restricted", self.restricted), ("read_only", self.read_only)):
            effective = profile or self.default
            if effective.command != CLAUDE_COMMAND and (profile is None or not profile.tools):
                msg = f"{name} needs an explicit tool allowlist when replacing Claude Code's restricted sessions"
                raise ValueError(msg)
        return self

    def choose(self, declared: Harness) -> Harness:
        """Reuse Claude Code's tool restrictions with the same adapter; otherwise use the matching tool profile."""
        if declared.command != CLAUDE_COMMAND:
            return declared
        if not declared.tools:
            return self.default
        can_edit = any(tool in ("Edit", "Write") or tool.startswith("Bash(") for tool in declared.tools)
        profile = (self.restricted if can_edit else self.read_only) or self.default
        if profile.command == CLAUDE_COMMAND and not profile.tools:
            return profile.model_copy(update={"tools": declared.tools})
        return profile
