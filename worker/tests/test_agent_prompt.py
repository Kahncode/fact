"""agent_step's prompt and answer schema: where they come from and what the harness's request carries."""

# ruff: noqa: F811 - fixtures imported from agent_env by name
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from agent_env import (
    DONE,
    HOME,
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
    result,
)
from fact.core.conversation import InstructionDelivery, InstructionSource, StepInstruction
from fact.core.version import VERSION
from fact.sdk import claude_code
from fact.sdk import harness as harness_value
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment


async def test_prompt_schema_adds_fields_to_the_answer(env: Env) -> None:
    prompts = Path(env.handle.repos[HOME]) / ".fact" / "prompts"
    extra = {"properties": {"title": {"type": "string"}}, "required": ["title"]}
    (prompts / "implement.schema.json").write_text(json.dumps(extra), encoding="utf-8")
    harness = FakeHarness()
    await env.run(harness)
    schema = harness.requests[0].answer_schema
    assert schema is not None
    assert set(schema["properties"]) == {
        "status",
        "summary",
        "reason",
        "blocker",
        "human_need",
        "action",
        "question",
        "retryable",
        "title",
    }
    assert schema["required"] == ["status", "summary", "title"]


async def test_invalid_prompt_schema_is_non_retryable(env: Env) -> None:
    prompts = Path(env.handle.repos[HOME]) / ".fact" / "prompts"
    (prompts / "implement.schema.json").write_text("[1]", encoding="utf-8")
    with pytest.raises(ApplicationError, match="properties") as info:
        await env.run(FakeHarness())
    assert info.value.non_retryable


async def test_missing_prompt_is_non_retryable(env: Env) -> None:
    with pytest.raises(ApplicationError, match="not found") as info:
        await env.run(FakeHarness(), prompt_name="absent")
    assert info.value.non_retryable
    assert (await env.step())["outcome"] == "failed_error"


@pytest.mark.parametrize(
    ("extra", "error"),
    [
        ({"home_repo": "acme/missing"}, "home repository"),
    ],
)
async def test_bad_setup_is_non_retryable(env: Env, extra: dict[str, Any], error: str) -> None:
    with pytest.raises(ApplicationError, match=error) as info:
        await env.run(FakeHarness(), **extra)
    assert info.value.non_retryable


async def test_a_fact_harness_fact_does_not_ship_is_non_retryable(env: Env) -> None:
    spec = env.input(harness=harness_value(command=["fact-harness", "nope"], capabilities={"resume"}))
    with pytest.raises(ApplicationError, match="no harness 'nope'") as info:
        await ActivityEnvironment().run(env.activities(FakeHarness(), own_command=True).agent_step, spec)
    assert info.value.non_retryable


async def test_home_repo_selects_the_prompt_source(env: Env) -> None:
    other = Path(env.handle.root) / "other"
    (other / ".fact" / "prompts").mkdir(parents=True)
    (other / ".fact" / "prompts" / "implement.md").write_text("from other", encoding="utf-8")
    env.handle = env.handle.model_copy(update={"repos": {HOME: env.handle.repos[HOME], "acme/other": str(other)}})
    harness = FakeHarness()
    await env.run(harness, home_repo="acme/other")
    assert harness.requests[0].prompt.endswith("---\n\nfrom other")
    assert harness.requests[0].working_directory is None  # several repositories: the agent starts in the root


async def test_a_factory_run_s_prompts_come_from_the_factory_with_the_sdk_api(env: Env, tmp_path: Path) -> None:
    factory = tmp_path / "factory"
    (factory / ".fact" / "prompts").mkdir(parents=True)
    (factory / ".fact" / "prompts" / "repair.md").write_text("Repair $context against\n$sdk_api", encoding="utf-8")
    (factory / ".fact" / "prompts" / "repair.schema.json").write_text(
        json.dumps({"properties": {"notes": {"type": "string"}}}), encoding="utf-8"
    )
    env.base_root = factory  # the folder the factory project's version was loaded from
    harness = FakeHarness()

    tools = claude_code(tools=["Read", "Bash(git:*)"])
    await env.run(harness, prompt_name="repair", factory_prompts=True, harness=tools)

    [request] = harness.requests
    assert request.prompt.startswith("# Task ")  # the task block, then the factory's prompt
    assert "---\n\nRepair ctx here against\n{" in request.prompt
    assert f'"version": "{VERSION}"' in request.prompt  # the SDK API snapshot
    assert request.answer_schema is not None
    assert "notes" in request.answer_schema["properties"]
    assert request.tools == ["Read", "Bash(git:*)"]
    assert request.working_directory is None  # a factory run's agent starts in the workspace root
    inputs = (await env.step())["inputs"]
    assert inputs["template"] == "factory/.fact/prompts/repair.md"
    assert inputs["context"]["sdk_api"].startswith("(fact's SDK API snapshot")  # the row keeps a note, not the text


async def test_a_shared_text_is_put_whole_in_the_prompt_from_the_home_else_its_base(env: Env, tmp_path: Path) -> None:
    home = Path(env.handle.repos[HOME]) / ".fact" / "prompts"
    (home / "implement.md").write_text("$shared_testing\n$shared_docs", encoding="utf-8")
    (home / "shared").mkdir()
    (home / "shared" / "testing.md").write_text("The home's $rules.\n", encoding="utf-8")
    base = tmp_path / "combined" / ".fact" / "prompts" / "shared"
    base.mkdir(parents=True)
    (base / "testing.md").write_text("The base's rules.", encoding="utf-8")
    (base / "docs.md").write_text("The base's docs.", encoding="utf-8")
    env.base_root = tmp_path / "combined"
    harness = FakeHarness()

    await env.run(harness)

    assert harness.requests[0].prompt.endswith("---\n\nThe home's $rules.\nThe base's docs.")
    context = (await env.step())["inputs"]["context"]
    assert context["shared_docs"].startswith("(.fact/prompts/shared/docs.md")  # the row keeps a note, not the text


async def test_a_missing_shared_text_fails_the_step(env: Env) -> None:
    prompts = Path(env.handle.repos[HOME]) / ".fact" / "prompts"
    (prompts / "implement.md").write_text("$shared_testing", encoding="utf-8")
    with pytest.raises(ApplicationError, match=r"shared/testing\.md") as info:
        await env.run(FakeHarness())
    assert info.value.non_retryable


async def test_resume_sends_the_resume_prompt_and_keeps_the_schema(env: Env) -> None:
    prompts = Path(env.handle.repos[HOME]) / ".fact" / "prompts"
    (prompts / "implement.schema.json").write_text('{"properties": {"title": {"type": "string"}}}', encoding="utf-8")
    harness = FakeHarness()
    await env.run(harness, resume_session_id="s-0", context="the fact worker running it stopped.")
    (request,) = harness.requests
    assert request.resume_session_id == "s-0"
    assert "the fact worker running it stopped." in request.prompt  # the cause reaches the session
    assert "# Task " not in request.prompt  # the session already has the task block
    assert request.answer_schema is not None
    assert "title" in request.answer_schema["properties"]


async def test_a_persons_message_is_the_resumed_prompt_and_the_step_adds_to_the_schema(env: Env) -> None:
    extra = {
        "properties": {"reply": {"type": "string"}, "output": {"$ref": "#/$defs/Plan"}},
        "required": ["reply"],
        "$defs": {"Plan": {"type": "object"}},
    }
    harness = FakeHarness(result(answer={**DONE, "reply": "ok"}))
    await env.run(harness, resume_session_id="s-0", context="Split it in two", message=True, output_schema=extra)
    (request,) = harness.requests
    assert (request.resume_session_id, request.prompt) == ("s-0", "Split it in two")
    schema = request.answer_schema
    assert schema is not None
    assert {"reply", "output", "status"} <= set(schema["properties"])
    assert (schema["required"], schema["$defs"]) == (["status", "summary", "reply"], extra["$defs"])


async def test_the_step_records_the_instructions_in_its_context_on_its_row(env: Env) -> None:
    given = StepInstruction(
        author="ada",
        at=datetime(2026, 12, 3, 9, 30, tzinfo=UTC),
        source=InstructionSource.NEXT_RUN,
        delivery=InstructionDelivery.CONTEXT,
        text="I rotated the key.",
    )

    await env.run(FakeHarness(), instructions=[given])

    step = await env.step()
    assert [StepInstruction.model_validate(i) for i in step["instructions"]] == [given]  # a field of its own
    assert "instructions" not in step["inputs"]


async def test_a_step_given_no_instruction_records_none(env: Env) -> None:
    await env.run(FakeHarness())

    assert (await env.step())["instructions"] is None


async def test_a_prompt_the_home_lacks_comes_from_the_base_and_the_homes_own_wins(env: Env) -> None:
    combined = env.tmp_path / "combined"
    (combined / ".fact" / "prompts").mkdir(parents=True)
    (combined / ".fact" / "prompts" / "shared.md").write_text("from the base", encoding="utf-8")
    (combined / ".fact" / "prompts" / "implement.md").write_text("the base's implement", encoding="utf-8")
    env.base_root = combined
    harness = FakeHarness()

    await env.run(harness, prompt_name="shared")
    await env.run(harness)

    assert harness.requests[0].prompt.endswith("---\n\nfrom the base")
    assert not harness.requests[1].prompt.endswith("the base's implement")  # the home's own file replaces it
