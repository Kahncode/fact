"""`fact.sdk.check` on the types of a project's Python files: ty, with fact's own rules and none of the project's."""

import sys
from pathlib import Path

import pytest
from check_project import WORKFLOW, write_project
from fact.sdk import check

SMALL = ".fact/workflows/small.py"
STEPS = "        await self.implement()\n"

SCRIPT = """
from pydantic import BaseModel

from fact.sdk import Script, Workflow, workflow


class Out(BaseModel):
    url: str


@workflow("{name}")
class Small(Workflow):
    deploy = Script("Deploy", run=["true"], output=Out)
    warm_up = Script("Warm up", run=["true"])

    async def steps(self) -> None:
        await self.warm_up()
        self.show((await self.deploy()).url)

    def show(self, url: str) -> None: ...
"""


def _with_step(line: str) -> str:
    return WORKFLOW.replace(STEPS, f"        {line}\n")


STEP_LINE = WORKFLOW.replace("{name}", "x").splitlines().index(STEPS.rstrip("\n")) + 1


@pytest.mark.parametrize(
    ("line", "named", "rule"),
    [
        ("print(self.input.complexty)", "complexty", "missing-attribute"),
        ("await self.implement(harnes=None)", "harnes", "unknown-argument"),
        ("await self.checks(max_fixes=1)", "max_fixes", "unknown-argument"),  # the declaration's, never a call's
        ("await self.implement(context=3)", "str", "invalid-argument-type"),
        ("await self.gate()", "stage", "missing-argument"),
        ("(await self.implement()).answer.risk", "None", "missing-union-attribute"),
    ],
)
def test_a_mistake_in_a_workflow_fails_with_its_file_line_and_rule(
    tmp_path: Path, line: str, named: str, rule: str
) -> None:
    source = _with_step(line)
    if rule == "missing-union-attribute":
        source = source.replace('Agent("Implement")', 'Agent("Implement", answer=ClassifierAnswer)')
        source = source.replace("import Agent,", "import Agent, ClassifierAnswer,")

    (problem,) = check.check(write_project(tmp_path, source))

    assert (problem.where, problem.line) == (SMALL, STEP_LINE)
    assert named in problem.message
    assert f"# ty: ignore[{rule}]" in problem.message


def test_a_line_that_ignores_the_rule_passes(tmp_path: Path) -> None:
    line = "print(self.input.complexty)  # ty: ignore[missing-attribute]"

    assert check.check(write_project(tmp_path, _with_step(line))) == []


def test_a_scripts_call_returns_its_output_model_never_none(tmp_path: Path) -> None:
    assert check.check(write_project(tmp_path, SCRIPT)) == []


def test_a_hook_is_checked_against_the_workflow_it_imports_relatively(tmp_path: Path) -> None:
    hook = (
        "from fact.sdk import TaskInfo, Workflow, route\n\nfrom ..workflows.small import Small\n\n\n"
        "@route\ndef route(task: TaskInfo) -> type[Workflow]:\n    return Small\n"
    )
    fact_dir = write_project(tmp_path, route=hook)
    assert check.check(fact_dir) == []

    (fact_dir / "hooks" / "route.py").write_text(hook + "\n\ndef _unused() -> None:\n    Small.nope()\n", "utf-8")
    (problem,) = check.check(fact_dir)

    assert (problem.where, problem.line) == (".fact/hooks/route.py", 12)
    assert "nope" in problem.message


def test_an_import_ty_cannot_resolve_is_no_finding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    elsewhere = tmp_path / "elsewhere"  # on this process's path alone
    elsewhere.mkdir()
    (elsewhere / "fact_test_elsewhere.py").write_text("NAME = 'x'\n", encoding="utf-8")
    monkeypatch.syspath_prepend(elsewhere)
    source = WORKFLOW.replace("\nfrom fact.sdk", "\nimport fact_test_elsewhere\nfrom fact.sdk", 1)

    assert check.check(write_project(tmp_path, source + "\n\nNAME = fact_test_elsewhere.NAME.upper()\n")) == []


def test_no_ty_settings_but_facts_change_the_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Neither the project's, wherever they are, nor the person's own nor the environment's."""
    lenient = '[rules]\nall = "ignore"\n'
    fact_dir = write_project(tmp_path, _with_step("print(self.input.complexty)"))
    for folder in (tmp_path, fact_dir, fact_dir / "workflows", tmp_path / "ty"):
        folder.mkdir(exist_ok=True)
        (folder / "ty.toml").write_text(lenient, encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[tool.ty.rules]\nall = "ignore"\n', encoding="utf-8")
    monkeypatch.setenv("TY_CONFIG_FILE", str(tmp_path / "ty.toml"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))

    assert [p.line for p in check.check(fact_dir)] == [STEP_LINE]


def test_without_ty_the_check_fails_naming_what_to_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "ty", None)  # importing it fails, as when it is not installed

    (problem,) = check.check(write_project(tmp_path))

    assert "ty is not installed" in problem.message
    assert "uv sync" in problem.message
