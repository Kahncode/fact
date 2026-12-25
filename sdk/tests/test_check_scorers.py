"""
`fact.sdk.check` on `.fact/scorers/`: scorers are checked as workflows are, from the project and from its base.

The stock base gives `diff_shape`, `code_quality` and `rework`, which pass; a project's own file replaces the base's at its path.
"""

import uuid
from pathlib import Path

import pytest
from check_project import write_project
from fact.sdk.check import check, main
from fact.sdk.check_scorers import import_scorer_modules, scorers_of
from fact.sdk.extends import checked_tree
from fact.sdk.scorers import scorer_spec

SCORER = """
from fact.sdk import Scorer, Scores, scorer


@scorer("{name}", sample={sample})
class Own(Scorer):
    async def steps(self) -> dict[str, Scores]:
        return {{target.run_id: {{"own": 1.0}} for target in self.targets}}
"""


def _name() -> str:
    return f"s_{uuid.uuid4().hex[:8]}"


def _scorer(fact_dir: Path, file: str, text: str) -> None:
    (fact_dir / "scorers").mkdir(exist_ok=True)
    (fact_dir / "scorers" / file).write_text(text, encoding="utf-8")


def _found(fact_dir: Path) -> dict[str, float]:
    modules, failed = import_scorer_modules(fact_dir, f"test_scorer_{uuid.uuid4().hex[:6]}")
    assert failed == []
    specs = [scorer_spec(cls) for cls in scorers_of(modules)]
    return {spec.name: spec.sample for spec in specs if spec is not None}


def test_a_projects_scorer_passes_the_check(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path)
    name = _name()
    _scorer(fact_dir, "own.py", SCORER.format(name=name, sample=0.5))

    assert check(fact_dir) == []
    assert _found(fact_dir) == {name: 0.5}


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("x = 1\n", "defines no scorer"),
        ("from fact.core.scorers import SCORERS_DIR\n", "fact.core"),
        ("raise RuntimeError('boom')\n", "boom"),
    ],
)
def test_a_scorer_file_that_is_no_scorer_is_refused(tmp_path: Path, text: str, problem: str) -> None:
    fact_dir = write_project(tmp_path)
    _scorer(fact_dir, "bad.py", text)

    problems = [str(p) for p in check(fact_dir)]

    assert any(problem in p and "bad.py" in p for p in problems), problems


def test_a_workflow_among_scorers_and_a_scorer_defined_twice_are_refused(tmp_path: Path) -> None:
    fact_dir = write_project(tmp_path)
    name = _name()
    _scorer(fact_dir, "one.py", SCORER.format(name=name, sample=0))
    _scorer(fact_dir, "two.py", SCORER.format(name=name, sample=0))
    flow = 'from fact.sdk import Workflow, workflow\n\n\n@workflow("{n}")\nclass Flow(Workflow):\n    pass\n'
    _scorer(fact_dir, "flow.py", flow.format(n=_name()))

    problems = [str(p) for p in check(fact_dir)]

    assert any(f"scorer {name!r} is defined twice" in p for p in problems), problems
    assert any("Flow is a workflow" in p for p in problems), problems


def test_the_stock_base_gives_its_scorers_and_a_projects_file_replaces_one(tmp_path: Path) -> None:
    fact_dir = tmp_path / ".fact"
    fact_dir.mkdir()
    (fact_dir / "project.yaml").write_text(
        (write_project(tmp_path / "seed") / "project.yaml").read_text(encoding="utf-8") + "extends: stock\n",
        encoding="utf-8",
    )
    with checked_tree(fact_dir) as checked:
        assert check(checked) == []
        assert _found(checked) == {"diff_shape": 0.0, "code_quality": 0.0, "rework": 0.0}

    own = SCORER.format(name="code_quality", sample=1.0)
    _scorer(fact_dir, "code_quality.py", own)
    with checked_tree(fact_dir) as checked:
        assert (checked / "scorers" / "code_quality.py").read_text(encoding="utf-8") == own
        assert _found(checked) == {"diff_shape": 0.0, "code_quality": 1.0, "rework": 0.0}
    assert main([str(fact_dir)]) == 0
