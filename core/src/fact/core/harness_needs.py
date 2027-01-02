"""
Which harnesses a run needs and which its project's pools have (`docs/spec/runner-pools.md`, A run goes to a pool that has its harnesses).

The worker reports, with each version it loads, what each of its workflows needs (`WorkflowNeeds`,
`fact.worker.version_needs`): for each agent session, the harnesses it can use, of which it runs on one. A session whose
harness only the project's own code chooses states nothing and is left out. The API keeps them per version
(`fact.core.version_models.VersionNeeds`), and `fact.core.pool_choice` gives a run only a pool that fits them.

A harness is paused as it signs in, by its key (`HarnessOption.key`, `fact.core.harness_pauses`).
"""

from collections.abc import Iterable

from fact.core.capacity import RunnerSeen
from pydantic import BaseModel, ConfigDict, Field

MAX_OPTIONS = 20  # harnesses of one session, and choices of one chat
MAX_KEY_CHARS = 500  # of a `harness_key`
MAX_SESSIONS = 100  # of one workflow


def harness_key(name: str, own_secrets: Iterable[str] | None = None) -> str:
    """
    Return what tells a harness, as it signs in, from every other: what a usage limit pauses (`HarnessPause`).

    Its name when it uses the sign-ins fact ships (`own_secrets` None), else the name and the secrets its value
    references: `claude-code`, `claude-code:ANTHROPIC_API_KEY`, `claude-code:ZAI_API_KEY`.
    """
    return name if own_secrets is None else f"{name}:{'+'.join(sorted(set(own_secrets)))}"


class HarnessOption(BaseModel):
    """One harness a session can use, as far as a machine's heartbeat can tell whether it has it."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(max_length=100)  # `Harness.name`, as `RunnerSeen.harness_sign_ins` names it
    label: str = Field(max_length=100)  # how a person sees it: "Claude Code"
    signs_in: bool = True  # with the sign-ins fact ships it with; False: with its `secrets` alone
    secrets: tuple[str, ...] = ()  # the secrets its environment references, by name, sorted
    # it pays with its `secrets` though a heartbeat tells of its sign-in (`signs_in`): Pi, on its provider's key
    own_account: bool = False

    @property
    def key(self) -> str:
        """Its `harness_key`: two options of one key share an account, so its usage limit pauses both."""
        return harness_key(self.name, self.secrets if self.own_account or not self.signs_in else None)

    def had_by(self, runner: RunnerSeen) -> bool:
        """Whether the runner's machine can sign in to it."""
        signed_in = not self.signs_in or runner.harness_sign_ins.get(self.name, "missing") != "missing"
        return signed_in and not set(self.secrets) & set(runner.secrets_missing)

    def __str__(self) -> str:
        """Name it for a person, with the secrets it needs beside a sign-in: "Claude Code (ZAI_API_KEY)"."""
        return f"{self.label} ({', '.join(self.secrets)})" if self.secrets else self.label


type SessionNeed = tuple[HarnessOption, ...]  # the harnesses one session can use: a pool has the session with any
type Needs = tuple[SessionNeed, ...]  # what a run needs: a pool fits with one harness for each; empty: any pool


class WorkflowNeeds(BaseModel):
    """What a workflow's runs need: each distinct session's harnesses, and by name those a chat's person picks among."""

    model_config = ConfigDict(frozen=True)

    workflow: str = Field(max_length=100)
    sessions: Needs = Field(default=(), max_length=MAX_SESSIONS)
    # its first step offering choices, by choice; one whose harness states nothing is left out
    choices: dict[str, HarnessOption] = Field(default_factory=dict, max_length=MAX_OPTIONS)

    def of(self, choice: str | None = None) -> Needs:
        """Return what a run needs whose chat runs on `choice` (None: it offers none)."""
        option = self.choices.get(choice) if choice is not None else None
        return self.sessions if option is None else (*self.sessions, (option,))
