"""`fact.sdk.check` on the harnesses steps run on: one that resumes wherever a step resumes, every choice's too."""

from pathlib import Path

import pytest
from check_project import INTERACTIVE, WORKFLOW, write_project
from fact.sdk import check


def _messages(fact_dir: Path) -> str:
    return "\n".join(str(p) for p in check.check(fact_dir))


NO_RESUME = 'harness(command=["my-agent"])'


@pytest.mark.parametrize(
    ("source", "before", "after"),
    [
        (INTERACTIVE, "output=Proposal)", f"output=Proposal, harness={NO_RESUME})"),
        (INTERACTIVE, "class Talk(Workflow):\n", f"class Talk(Workflow):\n    harness = {NO_RESUME}\n"),
        (WORKFLOW, 'Agent("Implement")', f'Agent("Implement", harness={NO_RESUME})'),  # it asks: answers resume it
    ],
)
def test_a_step_that_resumes_on_a_harness_without_resume_fails_naming_it(
    tmp_path: Path, source: str, before: str, after: str
) -> None:
    code = source.replace(before, after).replace("import Interactive,", "import Interactive, harness,")
    fact_dir = write_project(tmp_path, code.replace("import Agent,", "import Agent, harness,"))

    step = "plan" if source is INTERACTIVE else "implement"
    assert f"{step}: harness 'my-agent' cannot resume a session" in _messages(fact_dir)


@pytest.mark.parametrize(
    ("choices", "found"),
    [
        (f'{{"Opus": claude_code(), "Mine": {NO_RESUME}}}', "plan: choice 'Mine' cannot resume a session"),
        (f'{{"Mine": {NO_RESUME}, "Opus": claude_code()}}', "plan: harness 'my-agent' cannot resume a session"),
        ('{"Opus": claude_code()}, harness=claude_code()', "give `choices` or `harness`, not both"),
    ],
)
def test_every_choice_of_an_interactive_step_must_resume_and_choices_replace_its_harness(
    tmp_path: Path, choices: str, found: str
) -> None:
    code = INTERACTIVE.replace("output=Proposal)", f"output=Proposal, choices={choices})")
    fact_dir = write_project(tmp_path, code.replace("import Interactive,", "import Interactive, claude_code, harness,"))

    assert found in _messages(fact_dir)


@pytest.mark.parametrize(
    ("listed", "found"),
    [("[claude_code(), codex()]", ""), (f"[claude_code(), {NO_RESUME}]", "plan: harness 'my-agent' cannot resume")],
)
def test_an_interactive_step_takes_a_list_of_harnesses_that_all_resume(tmp_path: Path, listed: str, found: str) -> None:
    code = INTERACTIVE.replace("output=Proposal)", f"output=Proposal, harness=first_usable({listed}))")
    names = "import Interactive, claude_code, codex, first_usable, harness,"
    fact_dir = write_project(tmp_path, code.replace("import Interactive,", names))
    (fact_dir / "prompts" / "talk.md").write_text("Talk.\n", encoding="utf-8")

    messages = _messages(fact_dir)
    assert found in messages if found else messages == ""


def test_a_harness_that_resumes_or_a_step_that_never_asks_passes(tmp_path: Path) -> None:
    resumes = 'harness(command=["my-agent"], capabilities={"resume"})'
    code = WORKFLOW.replace('Agent("Implement")', f'Agent("Implement", harness={resumes})')
    code = code.replace("import Agent,", "import Agent, harness,")
    code = code.replace(
        "    async def steps", f'    review = Agent("Review", ask=False, harness={NO_RESUME})\n\n    async def steps'
    )
    fact_dir = write_project(tmp_path, code)
    (fact_dir / "prompts" / "review.md").write_text("Review.\n", encoding="utf-8")

    assert check.check(fact_dir) == []


CHOOSER = "\n\nasync def either(run):\n    return claude_code()\n\n\n@workflow"


@pytest.mark.parametrize(
    ("source", "before", "after", "found"),
    [
        (WORKFLOW, 'Agent("Implement")', 'Agent("Implement", harness=either)', ""),
        (WORKFLOW, "    async def steps", "    harness = either\n\n    async def steps", ""),
        (
            INTERACTIVE,
            "    async def steps",
            "    harness = either\n\n    async def steps",
            "plan: `harness` must be a harness",
        ),
    ],
    ids=["a step's", "the workflow's", "an interactive step's"],
)
def test_a_function_picks_a_harness_but_never_an_interactive_steps(
    tmp_path: Path, source: str, before: str, after: str, found: str
) -> None:
    code = source.replace(before, after, 1).replace("\n\n@workflow", CHOOSER, 1)
    messages = _messages(write_project(tmp_path, code.replace("fact.sdk import ", "fact.sdk import claude_code, ", 1)))

    assert found in messages if found else messages == ""
