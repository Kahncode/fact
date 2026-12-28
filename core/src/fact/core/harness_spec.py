"""
A harness as a value: what an agent step runs its session with (`docs/spec/harnesses.md`, Harnesses).

A project chooses each agent step's harness in its code (`fact.sdk.harness`, `fact.sdk.claude_code`): the command to
run in the sandbox by the harness protocol (`fact.core.harness_protocol`), its environment, its arguments, its model,
its tools in the harness's own names and the capabilities it declares (`resume`, `live_session`, `steer`,
`instructions`, `prepare`). The value travels as data on
`AgentStepInput`: an environment value that is a secret is a `Secret`, its name only, filled by the runner from the
environment its pool supplies when it starts that command (`fact.worker.secrets`); its value is never in a payload.
What it signs in with is declared apart (`sign_ins`): the ways it can, of which the machine needs one.

A command starting with `fact-harness` is one of the harnesses fact ships: the runner runs it from the run's own
factory version (`fact.core.fact_harness`). Any other command runs as it is, from the sandbox's PATH.
"""

from pathlib import PurePosixPath

from fact.core.sandbox_contract import HARNESS_CLIS
from pydantic import BaseModel, ConfigDict, Field

FACT_HARNESS = "fact-harness"  # the command of the harnesses fact ships: `fact-harness <name>`
RESUME = "resume"  # the capability of a harness that can resume a session it started
# the capability of a harness that keeps an interactive session's agent alive between turns (`fact.core.live_sessions`)
LIVE_SESSION = "live_session"
# the capability of a harness that takes a person's instruction into the session that is running
# (`fact.core.harness_protocol.STEERING_ENV`)
STEER = "steer"
# the capability of a harness that puts the request's instructions in its agent's system prompt, so an interactive
# step's message goes as the whole prompt (`fact.core.harness_protocol.HarnessRequest.instructions`)
INSTRUCTIONS = "instructions"
# the capability of a harness that starts a live session's agent ahead of its first turn, for a chat prepared while the
# person types (`fact.core.harness_protocol.HarnessRequest.prepare`, `fact.core.prepared_sessions`)
PREPARE = "prepare"
ENV_NAME = r"^[A-Za-z_][A-Za-z0-9_]*$"  # an environment variable's name
LOGIN_FILE = (
    r"^[A-Za-z0-9][A-Za-z0-9_-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$"  # `<folder>/<file>`, never a path out of its home
)
# the protocol's variable naming the machine's login file that signs the session in, which the agent's CLI refreshes in
# place and every session shares; set only when the harness declares one (`LoginFile`) and the machine holds it
LOGIN_ENV = "FACT_HARNESS_LOGIN"
# the login file of each harness fact ships that has one, in the runner home (`fact.core.runner_home`)
HARNESS_LOGINS: dict[str, str] = {"codex": "codex/auth.json"}
ICON_NAME = r"^[a-z][a-z0-9-]*$"  # a harness's icon, which the UI draws by name (an unknown one: its generic icon)


class Secret(BaseModel):
    """A secret by its name: the runner fills it from its pool's environment (`.env`, the project's Actions secrets)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    secret: str = Field(pattern=ENV_NAME)


class LoginFile(BaseModel):
    """
    A login a harness's CLI keeps in a file of the runner home and refreshes itself, such as `codex/auth.json`.

    It has a folder of its own, which holds the CLI's lock beside it (`fact.core.runner_home.login_files`).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    login_file: str = Field(pattern=LOGIN_FILE)


class Harness(BaseModel):
    """
    One harness value: `command` (an argument list) run in the sandbox by the harness protocol, with `environment`.

    `arguments` are added to the agent CLI's own, `model` is the model it asks for (None: its default), `provider` who
    serves it, recorded and shown on the step (None: nothing said; it changes nothing the harness runs), `tools` are the
    only tools its sessions get (empty: every tool), and `capabilities` what it declares it can do (`resume`). `label`
    and `icon` say how a chat's model picker shows it ("Claude Code", `claude`); None: its name, and a generic icon.
    `sign_ins` are the ways it can sign in, the preferred (a subscription) first: a session uses the first the machine
    holds, a secret given in the variable of its name; empty, its `environment` holds all it needs.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    command: tuple[str, ...] = Field(min_length=1)
    environment: dict[str, str | Secret] = Field(default_factory=dict)
    arguments: tuple[str, ...] = ()
    model: str | None = None
    provider: str | None = Field(default=None, min_length=1, max_length=100)
    tools: tuple[str, ...] = ()
    capabilities: frozenset[str] = frozenset()
    label: str | None = None
    icon: str | None = Field(default=None, pattern=ICON_NAME)
    sign_ins: tuple[Secret | LoginFile, ...] = ()

    @property
    def name(self) -> str:
        """Its name in the step's record: `fact-harness <name>`'s name, else the command's program."""
        if self.command[0] == FACT_HARNESS and len(self.command) > 1:
            return self.command[1]
        return PurePosixPath(self.command[0].replace("\\", "/")).name

    @property
    def cli(self) -> str:
        """The program a machine needs to run it: the agent's CLI of a harness fact ships, else its command's own."""
        if self.command[0] == FACT_HARNESS and len(self.command) > 1:
            return HARNESS_CLIS.get(self.command[1], self.command[1])
        return self.command[0]

    @property
    def shown_as(self) -> str:
        """How a person sees it: its label, else its name."""
        return self.label or self.name

    def same_harness(self, other: Harness) -> bool:
        """Whether `other` runs the same harness command, so it can resume this one's session (another model, maybe)."""
        return self.command == other.command

    def can(self, capability: str) -> bool:
        return capability in self.capabilities

    def secret_names(self) -> list[str]:
        """Return the secrets it needs, by name, sorted: its environment's, and of its sign-ins the first secret."""
        sign_in = [s.secret for s in self.sign_ins if isinstance(s, Secret)][:1]  # what a machine with none is told
        return sorted({v.secret for v in self.environment.values() if isinstance(v, Secret)} | set(sign_in))
