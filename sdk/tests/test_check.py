"""`python -m fact.sdk.check <dir>`: a project's `.fact/` against this fact version."""

import re
import shutil
import sys
import uuid
from pathlib import Path

import pytest
import yaml
from fact.core.version import VERSION
from fact.sdk import check

FACT_DIR = Path(__file__).resolve().parents[2] / ".fact"

PROJECT = f"""name: acme
fact: "~{VERSION}"
repositories: [{{full_name: acme/app, role: app}}]
workflows: {{default: {{name}}}}
"""

WORKFLOW = """
from fact.sdk import Agent, Checks, Workflow, workflow


@workflow("{name}")
class Small(Workflow):
    implement = Agent("Implement")
    checks = Checks("Lint and test", ["lint", "test"], fix=implement)

    async def steps(self) -> None:
        await self.implement()
        await self.checks()
"""


def _project(root: Path, workflow: str = WORKFLOW, fact_range: str = f"~{VERSION}") -> Path:
    """Write a project's `.fact/` with one workflow (its name unique per test) and the prompts it reads."""
    name = f"small_{uuid.uuid4().hex[:8]}"
    fact_dir = root / ".fact"
    (fact_dir / "workflows").mkdir(parents=True)
    (fact_dir / "prompts").mkdir()
    project = PROJECT.replace("{name}", name).replace(f"~{VERSION}", fact_range)
    (fact_dir / "project.yaml").write_text(project, encoding="utf-8")
    (fact_dir / "workflows" / "small.py").write_text(workflow.replace("{name}", name), encoding="utf-8")
    for prompt in ("implement", "fix_checks", "answer"):
        (fact_dir / "prompts" / f"{prompt}.md").write_text("Do it.\n", encoding="utf-8")
    return fact_dir


def _messages(fact_dir: Path) -> str:
    return "\n".join(str(p) for p in check.check(fact_dir))


def test_facts_own_fact_dir_passes(tmp_path: Path) -> None:
    """Fact's `.fact/`, copied so the check's imports leave the real one's module names alone."""
    copy = tmp_path / ".fact"
    shutil.copytree(FACT_DIR, copy)
    assert check.check(copy) == []


def test_a_small_project_passes_and_exits_0(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert check.main([str(_project(tmp_path))]) == 0
    assert "passes" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("from temporalio import workflow\n", "imports temporalio.workflow"),
        ("import temporalio\n", "imports temporalio"),
        ("from fact.core.enums import StepKind\n", "imports fact.core.enums"),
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
    fact_dir = _project(tmp_path, "from temporalio import workflow as _t\n" + WORKFLOW)

    assert check.main([str(fact_dir)]) == 1
    assert ".fact/workflows/small.py: line 1: imports temporalio.workflow" in capsys.readouterr().err


def test_a_missing_prompt_fails(tmp_path: Path) -> None:
    fact_dir = _project(tmp_path, WORKFLOW.replace('Agent("Implement")', 'Agent("Implement", prompt="build")'))

    assert "names prompt 'build', but .fact/prompts/build.md is missing" in _messages(fact_dir)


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
    fact_dir = _project(tmp_path, INTERACTIVE)

    assert "names prompt 'talk', but .fact/prompts/talk.md is missing" in _messages(fact_dir)
    (fact_dir / "prompts" / "talk.md").write_text("Talk.\n", encoding="utf-8")
    assert check.check(fact_dir) == []


def test_a_framework_stage_prompt_is_required(tmp_path: Path) -> None:
    """`answer` is the asking stage's prompt: an agent that may ask a person needs it."""
    fact_dir = _project(tmp_path)
    (fact_dir / "prompts" / "answer.md").unlink()

    assert "names prompt 'answer'" in _messages(fact_dir)


def test_an_out_of_range_fact_version_fails(tmp_path: Path) -> None:
    fact_dir = _project(tmp_path, fact_range="~0.0")

    assert f"declares fact '~0.0' in .fact/project.yaml; this factory runs fact {VERSION}" in _messages(fact_dir)


def test_a_task_source_other_than_github_fails(tmp_path: Path) -> None:
    """Tasks are GitHub issues or fact's own: the removed `files` source is refused."""
    fact_dir = _project(tmp_path)
    project = fact_dir / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + "task_source: {kind: 'files'}\n", encoding="utf-8")

    assert "task_source.kind" in _messages(fact_dir)


def test_a_workflow_that_does_not_import_fails_at_its_line(tmp_path: Path) -> None:
    fact_dir = _project(tmp_path, WORKFLOW + "\nraise RuntimeError('boom')\n")
    line = len(WORKFLOW.splitlines()) + 2

    found = [p for p in check.check(fact_dir) if "boom" in p.message]
    assert [(p.where, p.message, p.line) for p in found] == [
        (".fact/workflows/small.py", "does not import: RuntimeError: boom", line)
    ]


def test_an_import_error_in_a_helper_names_the_helpers_line(tmp_path: Path) -> None:
    """The traceback's last frame inside `.fact/` is where to look, a helper module the workflow imports included."""
    fact_dir = _project(tmp_path, "import _helper\n" + WORKFLOW)
    (fact_dir / "workflows" / "_helper.py").write_text("X = 1\nraise ValueError('bad')\n", encoding="utf-8")
    sys.path.insert(0, str(fact_dir / "workflows"))
    try:
        found = [p for p in check.check(fact_dir) if "bad" in p.message]
    finally:
        sys.path.remove(str(fact_dir / "workflows"))
        sys.modules.pop("_helper", None)

    assert [(p.where, p.line) for p in found] == [(".fact/workflows/_helper.py", 2)]


def test_a_syntax_error_and_an_invalid_project_yaml_carry_their_line(tmp_path: Path) -> None:
    fact_dir = _project(tmp_path, "x = (\n")
    project = fact_dir / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + "runner_pool: [\n", encoding="utf-8")
    lines = len(project.read_text(encoding="utf-8").splitlines())

    found = {p.where: p.line for p in check.check(fact_dir)}
    assert found[".fact/workflows/small.py"] == 1
    assert found[".fact/project.yaml"] == lines + 1  # YAML marks the end of the file


def test_an_underivable_manifest_fails(tmp_path: Path) -> None:
    """A stage looping back to a step the workflow never declares: the manifest cannot be derived at class creation."""
    stray = WORKFLOW.replace('    implement = Agent("Implement")\n', "").replace("fix=implement", 'fix=Agent("Stray")')
    fact_dir = _project(tmp_path, stray)

    assert "does not import: RuntimeError: stage 'Stray' has no id" in _messages(fact_dir)


def test_a_script_naming_a_missing_file_fails(tmp_path: Path) -> None:
    script = WORKFLOW.replace(
        "from fact.sdk import Agent, Checks, Workflow, workflow",
        "from fact.sdk import Agent, Checks, Script, Workflow, workflow",
    ).replace(
        '    implement = Agent("Implement")\n',
        '    implement = Agent("Implement")\n    deploy = Script("Deploy", run=["uv", "run", ".fact/steps/deploy.py"])\n',
    )
    fact_dir = _project(tmp_path, script)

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
    fact_dir = _project(tmp_path, WORKFLOW.replace(before, after))

    assert found in _messages(fact_dir)


@pytest.mark.parametrize(
    ("before", "after", "found"),
    [
        ('prompt="talk"', 'prompt="my talk"', "plan: prompt name 'my talk' must be letters"),
        ("output=Proposal", "output=dict", "plan: `output` must be a pydantic model"),
    ],
)
def test_invalid_interactive_declarations_fail(tmp_path: Path, before: str, after: str, found: str) -> None:
    fact_dir = _project(tmp_path, INTERACTIVE.replace(before, after))

    assert found in _messages(fact_dir)


@pytest.mark.parametrize(
    ("workflows", "found"),
    [
        ("{default: triage}", "workflows.default names workflow 'triage', which no workflow defines"),
        (r"{default: \1, plan: triage}", "workflows.plan names workflow 'triage', which no workflow defines"),
    ],
)
def test_project_yaml_must_name_a_defined_workflow(tmp_path: Path, workflows: str, found: str) -> None:
    fact_dir = _project(tmp_path)
    project = fact_dir / "project.yaml"
    text = re.sub(r"workflows: \{default: (\w+)\}", f"workflows: {workflows}", project.read_text(encoding="utf-8"))
    project.write_text(text, encoding="utf-8")

    messages = _messages(fact_dir)
    assert found in messages
    assert messages.count("which no workflow defines") == 1


def _write_file(fact_dir: Path, text: str, name: str | None = None) -> None:
    name = name or yaml.safe_load((fact_dir / "project.yaml").read_text(encoding="utf-8"))["workflows"]["default"]
    (fact_dir / "workflows" / f"{name}.yaml").write_text(text, encoding="utf-8")


def test_a_file_setting_its_workflows_stages_passes(tmp_path: Path) -> None:
    fact_dir = _project(tmp_path)
    _write_file(
        fact_dir,
        "serves: {types: [bug]}\nstages:\n  '*': {model: opus}\n  checks: {prompt: fix_checks, max_fixes: 1}\n",
    )
    assert check.check(fact_dir) == []


@pytest.mark.parametrize(
    ("text", "name", "found"),
    [
        ("stages:\n  deploy: {model: opus}\n", None, "has no stage 'deploy'"),
        ("stages:\n  implement: {prompt: missing}\n", None, "prompts/missing.md is missing"),
        ("stages:\n  implement: {modle: opus}\n", None, "modle"),
        ("stages: {}\n", "nowhere", "names workflow 'nowhere', which no workflow defines"),
    ],
)
def test_a_wrong_file_fails(tmp_path: Path, text: str, name: str | None, found: str) -> None:
    fact_dir = _project(tmp_path)
    _write_file(fact_dir, text, name)
    assert any(found in str(p) for p in check.check(fact_dir)), check.check(fact_dir)


def _schedule(fact_dir: Path, text: str) -> None:
    (fact_dir / "schedules").mkdir()
    (fact_dir / "schedules" / "weekly.yaml").write_text(text, encoding="utf-8")


def test_a_valid_schedule_passes(tmp_path: Path) -> None:
    fact_dir = _project(tmp_path)
    workflow = yaml.safe_load((fact_dir / "project.yaml").read_text(encoding="utf-8"))["workflows"]["default"]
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
    fact_dir = _project(tmp_path)
    workflow = yaml.safe_load((fact_dir / "project.yaml").read_text(encoding="utf-8"))["workflows"]["default"]
    workflow_line = "" if "workflow:" in fields else f"workflow: {workflow}\n"
    _schedule(fact_dir, f"title: Weekly\n{workflow_line}{fields}")

    (problem,) = check.check(fact_dir)
    assert problem.where == ".fact/schedules/weekly.yaml"
    assert found in problem.message
