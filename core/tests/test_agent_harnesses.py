"""Instance agent profiles preserve restricted factory sessions."""

from pathlib import Path

import pytest
from fact.core.agent_selection import AgentProfile, AgentSelection, read_selection, save_selection
from fact.core.harness_spec import CLAUDE_COMMAND, RESUME, AgentHarnesses, Harness
from pydantic import ValidationError


def profile(command: tuple[str, ...], *tools: str) -> Harness:
    return Harness(command=command, tools=tools, capabilities=frozenset({RESUME}))


def test_a_custom_adapter_routes_restricted_sessions_and_keeps_other_adapters() -> None:
    command = ("my-agent",)
    configured = AgentHarnesses(
        default=profile(command),
        restricted=profile(command, "read", "edit"),
        read_only=profile(command, "read"),
    )
    assert configured.choose(profile(CLAUDE_COMMAND)) == configured.default
    assert configured.choose(profile(CLAUDE_COMMAND, "Read", "Write")) == configured.restricted
    assert configured.choose(profile(CLAUDE_COMMAND, "Read", "Grep")) == configured.read_only
    own = profile(("fact-harness", "codex"))
    assert configured.choose(own) is own


def test_replacing_the_model_preserves_the_original_tool_allowlist() -> None:
    configured = AgentHarnesses(default=profile(CLAUDE_COMMAND).model_copy(update={"model": "qwen3.8:latest"}))
    selected = configured.choose(profile(CLAUDE_COMMAND, "Read", "Bash(git:*)"))
    assert selected.model == "qwen3.8:latest"
    assert selected.tools == ("Read", "Bash(git:*)")


def test_a_custom_adapter_requires_restricted_profiles() -> None:
    with pytest.raises(ValidationError, match="restricted needs an explicit tool allowlist"):
        AgentHarnesses(default=profile(("my-agent",)))


def test_brand_new_local_selection_can_switch_between_non_claude_providers(tmp_path: Path) -> None:
    assert read_selection(tmp_path).harnesses() is None
    save_selection(tmp_path, AgentSelection(provider="openai", model="gpt-5.4"))
    openai = read_selection(tmp_path).harnesses()
    assert openai is not None
    assert openai.default.name == "pi"
    assert openai.default.secret_names() == ["OPENAI_API_KEY"]
    save_selection(tmp_path, AgentSelection(provider="ollama", model="qwen3.8:latest"))
    local = read_selection(tmp_path).harnesses()
    assert local is not None
    assert local.default.name == "pi"
    assert local.default.secret_names() == []
    restricted = local.choose(profile(CLAUDE_COMMAND, "Read", "Write"))
    assert "write" in restricted.tools
    assert "bash" not in restricted.tools
    analysis = local.choose(profile(CLAUDE_COMMAND, "Read", "Grep"))
    assert "write" not in analysis.tools
    assert "bash" not in analysis.tools


def test_selection_loads_a_named_custom_adapter() -> None:
    command = ("team-agent",)
    configured = AgentHarnesses(
        default=profile(command),
        restricted=profile(command, "read", "edit"),
        read_only=profile(command, "read"),
    )
    profiles = {"team": AgentProfile(label="Team coding agent", harnesses=configured)}
    assert AgentSelection(provider="team").harnesses(profiles) == configured
    assert AgentSelection(provider="removed").harnesses(profiles) is None
