"""The local factory's agent choice, shared by its API and Docker runner."""

from collections.abc import Mapping
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Annotated

from fact.core.harness_spec import FACT_HARNESS, RESUME, AgentHarnesses, Harness, Secret
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from fact.core.settings import Settings

PI_PRESET = "FACT_PI_PRESET"
OPENAI_KEY = "OPENAI_API_KEY"
SELECTION_FILE = "agent-selection.json"
READ_TOOLS = ("read", "grep", "find", "ls")
ProviderId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")]
CONFIGURED = "configured"
BUILT_INS = frozenset({CONFIGURED, "openai", "ollama"})


class AgentProfile(BaseModel):
    """A named adapter profile defined by the factory operator."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1)
    harnesses: AgentHarnesses


def _without_reserved_names(profiles: dict[str, AgentProfile]) -> dict[str, AgentProfile]:
    if reserved := sorted(profiles.keys() & BUILT_INS):
        msg = f"agent profile names reserved by fact: {', '.join(reserved)}"
        raise ValueError(msg)
    return profiles


AgentProfiles = Annotated[dict[ProviderId, AgentProfile], AfterValidator(_without_reserved_names)]


class AgentOption(BaseModel):
    """Display information for the panel without adapter arguments or credentials."""

    provider: str
    label: str
    default_model: str | None = None
    editable_model: bool = False


COMMON_OPTIONS = (
    AgentOption(provider=CONFIGURED, label="Instance configuration"),
    AgentOption(provider="openai", label="OpenAI (GPT)", default_model="gpt-5.4", editable_model=True),
    AgentOption(provider="ollama", label="Ollama (local)", default_model="qwen3.8:latest", editable_model=True),
)


class AgentSelection(BaseModel):
    """The provider and model selected by an admin for new runs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: ProviderId = CONFIGURED
    model: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}$")

    def harnesses(self, profiles: Mapping[str, AgentProfile] | None = None) -> AgentHarnesses | None:
        if self.provider not in {"openai", "ollama"}:
            profile = (profiles or {}).get(self.provider)
            return profile.harnesses if profile is not None else None
        local = self.provider == "ollama"
        env: dict[str, str | Secret] = {PI_PRESET: self.provider}
        if not local:
            env[OPENAI_KEY] = Secret(secret=OPENAI_KEY)
        default = Harness(
            command=(FACT_HARNESS, "pi"),
            model=self.model
            or next(option.default_model for option in COMMON_OPTIONS if option.provider == self.provider),
            arguments=("--provider", self.provider),
            environment=env,
            capabilities=frozenset({RESUME}),
        )
        return AgentHarnesses(
            default=default,
            restricted=default.model_copy(update={"tools": (*READ_TOOLS, "edit", "write")}),
            read_only=default.model_copy(update={"tools": READ_TOOLS}),
        )


def read_selection(data_dir: Path) -> AgentSelection:
    try:
        return AgentSelection.model_validate_json((data_dir / SELECTION_FILE).read_bytes())
    except FileNotFoundError:
        return AgentSelection()


def save_selection(data_dir: Path, selection: AgentSelection) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=data_dir, delete=False) as pending:
        path = Path(pending.name)
        pending.write(selection.model_dump_json().encode())
    try:
        path.replace(data_dir / SELECTION_FILE)
    finally:
        path.unlink(missing_ok=True)


def selected_agent_harnesses(settings: Settings) -> AgentHarnesses | None:
    """Resolve the local panel's current choice without changing runs already started."""
    if settings.is_dev_environment():
        choice = read_selection(settings.data_dir).harnesses(settings.agent_profiles)
        if choice is not None:
            return choice
    return settings.agent_harnesses
