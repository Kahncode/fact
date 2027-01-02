"""What a version's workflows need of a runner pool, read from their code (`fact.worker.version_needs`)."""

import pytest
from fact.core.harness_spec import Harness
from fact.sdk import (
    Agent,
    Interactive,
    Workflow,
    claude_code,
    codex,
    first_usable,
    harness,
    pi,
    secret,
    workflow,
)
from fact.sdk.base import FactWorkflow
from fact.sdk.run_machine import RunMachine
from fact.worker.version_needs import harness_option, key_of, needed_secrets, workflow_needs
from pydantic import BaseModel

OPUS, SOL = claude_code(model="opus"), codex(model="gpt-5.6-sol")


async def _own_choice(_run: RunMachine) -> Harness:
    return OPUS


class _Mixed(Workflow):
    """Each way a step names its harness, two of them the same."""

    build = Agent("Build")
    check = Agent("Check", harness=first_usable([OPUS, SOL]))
    judge = Agent("Judge", harness=_own_choice)
    again = Agent("Again")

    async def steps(self) -> None:
        for step in (self.build, self.check, self.judge, self.again):
            await step()


class _Talk(Workflow):
    talk = Interactive("Talk", choices={"Opus": OPUS, "Sol": SOL})

    async def steps(self) -> None:
        await self.talk(commit=self.commit)

    async def commit(self, output: BaseModel) -> None: ...


class _Glm(Workflow):
    harness = claude_code(env={"ANTHROPIC_AUTH_TOKEN": secret("ZAI_API_KEY")})
    build = Agent("Build")

    async def steps(self) -> None:
        await self.build()


def _named(cls: type[FactWorkflow]) -> list[list[str]]:
    return [[str(option) for option in need] for need in workflow_needs(cls).sessions]


def test_each_distinct_session_needs_one_of_its_harnesses_and_the_projects_own_chooser_states_nothing() -> None:
    cls = workflow("mixed-needs")(_Mixed)

    assert _named(cls) == [["Claude Code"], ["Claude Code", "Codex"]]


def test_a_chats_choices_are_stated_by_name_apart_from_the_sessions() -> None:
    needs = workflow_needs(workflow("talk-needs")(_Talk))

    assert needs.sessions == ()
    assert {name: str(option) for name, option in needs.choices.items()} == {"Opus": "Claude Code", "Sol": "Codex"}
    assert [str(need[0]) for need in needs.of("Sol")] == ["Codex"]


@pytest.mark.parametrize(
    ("value", "stated"),
    [
        (claude_code(), (True, ())),
        (claude_code(env={"ANTHROPIC_AUTH_TOKEN": secret("ZAI_API_KEY")}), (False, ("ZAI_API_KEY",))),
        (pi(provider="openrouter", model="x"), (True, ("OPENROUTER_API_KEY",))),
        (harness(command=["mine"], env={"KEY": secret("MY_KEY")}), (False, ("MY_KEY",))),
        (harness(command=["mine"]), None),  # nothing says what it signs in with
    ],
    ids=["shipped", "another endpoint", "pi's provider", "the project's own", "unknown"],
)
def test_a_harness_is_judged_by_its_sign_in_and_the_secrets_it_references(value: Harness, stated: object) -> None:
    option = harness_option(value)

    assert (option and (option.signs_in, option.secrets)) == stated


@pytest.mark.parametrize(
    ("value", "key"),
    [
        (claude_code(model="opus", env={"MCP_TOKEN": secret("MCP_TOKEN")}), "claude-code"),  # the same subscription
        (claude_code(env={"ANTHROPIC_API_KEY": secret("ANTHROPIC_API_KEY")}), "claude-code:ANTHROPIC_API_KEY"),
        (claude_code(env={"ANTHROPIC_AUTH_TOKEN": secret("ZAI_API_KEY")}), "claude-code:ZAI_API_KEY"),
        (pi(provider="openrouter", model="x"), "pi:OPENROUTER_API_KEY"),
        (pi(provider="zai", model="x"), "pi:ZAI_API_KEY"),
        (harness(command=["mine"], env={"KEY": secret("B"), "URL": secret("A")}), "mine:A+B"),
    ],
)
def test_a_harness_has_one_key_for_each_account_it_signs_in_with(value: Harness, key: str) -> None:
    option = harness_option(value)

    assert option is not None
    assert (option.key, key_of(value)) == (key, key)


def test_the_secrets_a_heartbeat_checks_are_those_the_harness_values_reference() -> None:
    assert needed_secrets([workflow("glm-needs")(_Glm)]) == {"ZAI_API_KEY"}
