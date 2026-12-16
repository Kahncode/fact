"""`python -m fact.sdk.check <dir>`: a project's `.fact/` against this fact version."""

import shutil
from pathlib import Path

import pytest
from check_project import WORKFLOW, workflow_name, write_project
from fact.core.settings import REPO_ROOT
from fact.core.version import VERSION
from fact.sdk import check

FACT_DIR = Path(__file__).resolve().parents[2] / ".fact"


def _messages(fact_dir: Path) -> str:
    return "\n".join(str(p) for p in check.check(fact_dir))


def test_facts_own_fact_dir_passes(tmp_path: Path) -> None:
    """Fact's `.fact/`, copied so the check's imports leave the real one's module names alone."""
    copy = tmp_path / ".fact"
    shutil.copytree(FACT_DIR, copy)
    assert check.check(copy) == []


def test_a_small_project_passes_and_exits_0(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert check.main([str(write_project(tmp_path))]) == 0
    assert "passes" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("from temporalio import workflow\n", "imports temporalio.workflow"),
        ("import temporalio\n", "imports temporalio"),
        ("from fact.core.enums import StepExecutor\n", "imports fact.core.enums"),
        ("from fact.sdk.types import RunResult\n", "imports fact.sdk.types"),
        ("from fact.sdk import types\n", "imports types from fact.sdk, which does not export it"),
        ("from fact import worker\n", "imports fact.worker"),
        ("def f(w):\n    return w.execute_activity('x')\n", "calls execute_activity"),
    ],
)
def test_forbidden_imports_and_calls(source: str, found: str) -> None:
    (problem,) = check.source_problems(source, "w.py")
    assert found in problem.message


def test_public_sdk_stdlib_and_pydantic_imports_are_allowed() -> None:
    source = "import json\nimport fact.sdk\nfrom fact import sdk\nfrom fact.sdk import Agent, Workflow\nfrom pydantic import BaseModel\n"
    assert check.source_problems(source, "w.py") == []


def test_a_workflow_importing_temporalio_fails_and_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fact_dir = write_project(tmp_path, "from temporalio import workflow as _t\n" + WORKFLOW)

    assert check.main([str(fact_dir)]) == 1
    assert ".fact/workflows/small.py: line 1: imports temporalio.workflow" in capsys.readouterr().err


def test_a_missing_prompt_fails(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path, WORKFLOW.replace('Agent("Implement")', 'Agent("Implement", prompt="build")'))

    assert "names prompt 'build', but .fact/prompts/build.md is missing" in _messages(fact_dir)


def test_a_missing_shared_text_fails(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path)
    (fact_dir / "prompts" / "implement.md").write_text("Implement.\n$shared_testing\n", encoding="utf-8")

    assert "uses $shared_testing, but .fact/prompts/shared/testing.md is missing" in _messages(fact_dir)


INTERACTIVE = """
from fact.sdk import Interactive, Workflow, workflow
from pydantic import BaseModel


class Proposal(BaseModel):
    tasks: list[str]


@workflow("{name}")
class Talk(Workflow):
    plan = Interactive("Plan", prompt="talk", output=Proposal)

    async def steps(self) -> None:
        await self.plan()
"""


def test_an_interactive_step_needs_its_own_prompt_not_its_id(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path, INTERACTIVE)

    assert "names prompt 'talk', but .fact/prompts/talk.md is missing" in _messages(fact_dir)
    (fact_dir / "prompts" / "talk.md").write_text("Talk.\n", encoding="utf-8")
    assert check.check(fact_dir) == []


def test_a_framework_stage_prompt_is_required(tmp_path: Path) -> None:
    """`answer` is the asking stage's prompt: an agent that may ask a person needs it."""
    fact_dir = write_project(tmp_path)
    (fact_dir / "prompts" / "answer.md").unlink()

    assert "names prompt 'answer'" in _messages(fact_dir)


def test_an_out_of_range_fact_version_fails(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path, fact_range="~0.0")

    assert f"declares fact '~0.0' in .fact/project.yaml; this factory runs fact {VERSION}" in _messages(fact_dir)


def test_a_task_source_other_than_github_fails(tmp_path: Path) -> None:
    """Tasks are GitHub issues or fact's own: the removed `files` source is refused."""
    fact_dir = write_project(tmp_path)
    project = fact_dir / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + "task_source: {type: 'files'}\n", encoding="utf-8")

    assert "task_source.type" in _messages(fact_dir)


def test_an_underivable_manifest_fails(tmp_path: Path) -> None:
    """A stage looping back to a step the workflow never declares: the manifest cannot be derived at class creation."""
    stray = WORKFLOW.replace('    implement = Agent("Implement")\n', "").replace("fix=implement", 'fix=Agent("Stray")')
    fact_dir = write_project(tmp_path, stray)

    assert "does not import: RuntimeError: stage 'Stray' has no id" in _messages(fact_dir)


def test_a_script_naming_a_missing_file_fails(tmp_path: Path) -> None:
    script = WORKFLOW.replace(
        "from fact.sdk import Agent, Checks, Workflow, workflow",
        "from fact.sdk import Agent, Checks, Script, Workflow, workflow",
    ).replace(
        '    implement = Agent("Implement")\n',
        '    implement = Agent("Implement")\n    deploy = Script("Deploy", run=["uv", "run", ".fact/steps/deploy.py"])\n',
    )
    fact_dir = write_project(tmp_path, script)

    assert "deploy: runs .fact/steps/deploy.py, which is not in the repository" in _messages(fact_dir)
    (fact_dir / "steps").mkdir()
    (fact_dir / "steps" / "deploy.py").write_text("", encoding="utf-8")
    assert check.check(fact_dir) == []


@pytest.mark.parametrize(
    ("before", "after", "found"),
    [
        ('["lint", "test"]', '["lint", "tests"]', "checks: unknown check 'tests'"),
        ("fix=implement)", "fix=implement, max_fixes=-1)", "checks: max_fixes must be 0 or more"),
        ("    async def steps(self) -> None:", "    async def _steps(self) -> None:", "defines no `steps` method"),
    ],
)
def test_invalid_step_declarations_fail(tmp_path: Path, before: str, after: str, found: str) -> None:
    fact_dir = write_project(tmp_path, WORKFLOW.replace(before, after))

    assert found in _messages(fact_dir)


@pytest.mark.parametrize(
    ("before", "after", "found"),
    [
        ('prompt="talk"', 'prompt="my talk"', "plan: prompt name 'my talk' must be letters"),
        ("output=Proposal", "output=dict", "plan: `output` must be a pydantic model"),
    ],
)
def test_invalid_interactive_declarations_fail(tmp_path: Path, before: str, after: str, found: str) -> None:
    fact_dir = write_project(tmp_path, INTERACTIVE.replace(before, after))

    assert found in _messages(fact_dir)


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


def test_project_yaml_must_name_a_defined_planning_workflow(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path)
    project = fact_dir / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + "workflows: {plan: triage}\n", encoding="utf-8")

    messages = _messages(fact_dir)
    assert "workflows.plan names workflow 'triage', which no workflow defines" in messages
    assert messages.count("which no workflow defines") == 1


def test_project_yaml_has_no_default_workflow(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path)
    project = fact_dir / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + "workflows: {default: triage}\n", encoding="utf-8")

    assert "default" in _messages(fact_dir)


def _write_file(fact_dir: Path, text: str, name: str | None = None) -> None:
    name = name or workflow_name(fact_dir)
    (fact_dir / "workflows" / f"{name}.yaml").write_text(text, encoding="utf-8")


def test_a_file_setting_its_workflows_stages_passes(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path)
    _write_file(
        fact_dir,
        "stages:\n  checks: {prompt: fix_checks, max_fixes: 1}\n",
    )
    assert check.check(fact_dir) == []


@pytest.mark.parametrize(
    ("text", "name", "found"),
    [
        ("stages:\n  deploy: {max_fixes: 1}\n", None, "has no stage 'deploy'"),
        ("stages:\n  implement: {prompt: missing}\n", None, "prompts/missing.md is missing"),
        ("stages:\n  implement: {modle: opus}\n", None, "modle"),
        ("stages: {}\n", "nowhere", "names workflow 'nowhere', which no workflow defines"),
    ],
)
def test_a_wrong_file_fails(tmp_path: Path, text: str, name: str | None, found: str) -> None:
    fact_dir = write_project(tmp_path)
    _write_file(fact_dir, text, name)
    assert any(found in str(p) for p in check.check(fact_dir)), check.check(fact_dir)


def _schedule(fact_dir: Path, text: str) -> None:
    (fact_dir / "schedules").mkdir()
    (fact_dir / "schedules" / "weekly.yaml").write_text(text, encoding="utf-8")


def test_a_valid_schedule_passes(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path)
    workflow = workflow_name(fact_dir)
    _schedule(fact_dir, f"title: Weekly\ncron: '0 6 * * 1'\nworkflow: {workflow}\nprompt: implement\n")
    assert check.check(fact_dir) == []


@pytest.mark.parametrize(
    ("fields", "found"),
    [
        ("cron: 'every monday'\nprompt: implement\n", "cron 'every monday' must have 5 fields"),
        ("cron: '0 6 * * 1'\nprompt: implement\nworkflow: nowhere\n", "names workflow 'nowhere'"),
        ("cron: '0 6 * * 1'\nprompt: missing\n", "prompts/missing.md is missing"),
        ("cron: '0 6 * * 1'\nprompt: implement\nbody: Do it.\n", "exactly one of prompt"),
    ],
)
def test_a_wrong_schedule_fails_naming_its_file(tmp_path: Path, fields: str, found: str) -> None:
    fact_dir = write_project(tmp_path)
    workflow = workflow_name(fact_dir)
    workflow_line = "" if "workflow:" in fields else f"workflow: {workflow}\n"
    _schedule(fact_dir, f"title: Weekly\n{workflow_line}{fields}")

    (problem,) = check.check(fact_dir)
    assert problem.where == ".fact/schedules/weekly.yaml"
    assert found in problem.message


def test_the_shipped_factory_project_passes() -> None:
    assert check.check(REPO_ROOT / "factory" / ".fact") == []


def test_a_home_naming_itself_factory_is_checked_like_any_project(tmp_path: Path) -> None:
    fact_dir = tmp_path / ".fact"
    (fact_dir / "workflows").mkdir(parents=True)
    (fact_dir / "project.yaml").write_text('name: factory\nfact: "~0.1"\n', encoding="utf-8")

    wheres = {p.where for p in check.check(fact_dir)}
    assert wheres >= {".fact/project.yaml", ".fact/workflows"}
