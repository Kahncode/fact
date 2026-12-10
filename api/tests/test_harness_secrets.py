"""The secrets a project's harnesses reference, read from its workflow code for Connect a runner."""

from fact.api import harness_secrets
from fact.api.harness_secrets import referenced_secrets
from fact.sdk import harnesses

CODEX = """from fact.sdk import Agent, Workflow, codex, pi, secret, workflow

kimi = pi(provider="openrouter", model="moonshotai/kimi-k2")


@workflow("standard")
class Standard(Workflow):
    harness = codex(env={"EXTRA": secret("ZAI_API_KEY")})
"""


def test_each_harness_names_its_secret_and_code_naming_none_runs_claude_code() -> None:
    assert referenced_secrets({"standard.py": CODEX}) == ["CODEX_API_KEY", "OPENROUTER_API_KEY", "ZAI_API_KEY"]
    assert referenced_secrets({"standard.py": "class Standard: ...", "broken.py": "def ("}) == [
        "CLAUDE_CODE_OAUTH_TOKEN"
    ]
    assert referenced_secrets({}) == []  # no workflow file: nothing to say


def test_the_names_are_the_sdks() -> None:
    """The API never imports `fact.sdk`: its copy of the names must match the harnesses fact ships."""
    assert harness_secrets.CLAUDE_CODE_TOKEN == harnesses.CLAUDE_CODE_TOKEN
    assert harness_secrets.CODEX_KEY == harnesses.CODEX_KEY
    assert harness_secrets.PI_PROVIDER_KEYS == harnesses.PI_PROVIDER_KEYS
