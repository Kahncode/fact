"""`fact.sdk.check` problems carry the line to look at, best effort: an import error's, a syntax error's, YAML's."""

import sys
from pathlib import Path

from check_project import WORKFLOW, write_project
from fact.sdk import check


def test_a_workflow_that_does_not_import_fails_at_its_line(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path, WORKFLOW + "\nraise RuntimeError('boom')\n")
    line = len(WORKFLOW.splitlines()) + 2

    found = [p for p in check.check(fact_dir) if "boom" in p.message]
    assert [(p.where, p.message, p.line) for p in found] == [
        (".fact/workflows/small.py", "does not import: RuntimeError: boom", line)
    ]


def test_an_import_error_in_a_helper_names_the_helpers_line(tmp_path: Path) -> None:
    """The traceback's last frame inside `.fact/` is where to look, a helper module the workflow imports included."""
    fact_dir = write_project(tmp_path, "import _helper\n" + WORKFLOW)
    (fact_dir / "workflows" / "_helper.py").write_text("X = 1\nraise ValueError('bad')\n", encoding="utf-8")
    sys.path.insert(0, str(fact_dir / "workflows"))
    try:
        found = [p for p in check.check(fact_dir) if "bad" in p.message]
    finally:
        sys.path.remove(str(fact_dir / "workflows"))
        sys.modules.pop("_helper", None)

    assert [(p.where, p.line) for p in found] == [(".fact/workflows/_helper.py", 2)]


def test_a_syntax_error_and_an_invalid_project_yaml_carry_their_line(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path, "x = (\n")
    project = fact_dir / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + "runner_pool: [\n", encoding="utf-8")
    lines = len(project.read_text(encoding="utf-8").splitlines())

    found = {p.where: p.line for p in check.check(fact_dir)}
    assert found[".fact/workflows/small.py"] == 1
    assert found[".fact/project.yaml"] == lines + 1  # YAML marks the end of the file


def test_a_project_declares_pools_of_its_own_and_the_check_refuses_a_pool_it_does_not_declare(tmp_path: Path) -> None:
    """Several pools, two of one type, pass; a `runner_pool` or a `blocks` off the project's own pools is refused."""
    fact_dir = write_project(tmp_path)
    project = fact_dir / "project.yaml"
    base = project.read_text(encoding="utf-8")
    pools = (
        "pools:\n  - {name: home, type: docker}\n  - {name: office, type: docker}\n  - {name: actions, type: github}\n"
    )

    def problems(extra: str) -> list[str]:
        project.write_text(base + extra, encoding="utf-8")
        return [p.message for p in check.check(fact_dir) if p.where == ".fact/project.yaml"]

    assert problems(pools + "runner_pool: office\n") == []
    assert "runner_pool 'gpu' names none of the project's pools" in " ".join(problems(pools + "runner_pool: gpu\n"))
    foreign = pools.replace("{name: home, type: docker}", "{name: home, type: docker, blocks: [other/docker]}")
    assert "blocks another owner's pools: other/docker" in " ".join(problems(foreign + "runner_pool: home\n"))
