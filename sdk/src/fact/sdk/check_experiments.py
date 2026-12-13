"""
A base carries no experiment: its files never call `self.experiment` (`21-experiments-and-benchmarks.md`).

Experiments are the project's own `.fact/`, never shared or inherited: a project declares them in its `project.yaml`
and branches on them in its own files, overriding a base's file to experiment on it. `base_problems` reads a base's
Python files (`workflows/`, `scorers/`, `hooks/`, `_`-prefixed helpers included) from their syntax tree, before
anything runs, and names each call; `fact.sdk.extends.combine` refuses such a base, and `fact.sdk.check` refuses
fact's own `.fact/`, the stock base, with one.
"""

import ast
from pathlib import Path

from fact.sdk.check_source import HOOKS_DIR, SCORERS, WORKFLOWS, Problem, where_in

EXPERIMENT_METHOD = "experiment"
MESSAGE = (
    "calls self.experiment: a base carries no experiment (experiments are a project's own .fact/; "
    "a project experiments on a base's file by overriding it)"
)


def _calls(source: str) -> list[int]:
    """Return the lines of each `self.experiment(...)` call in `source`; none when it does not parse."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == EXPERIMENT_METHOD
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "self"
    ]


def base_problems(base_fact: Path) -> list[Problem]:
    """Return a problem for each `self.experiment` call in the base's Python files."""
    problems: list[Problem] = []
    for folder in (WORKFLOWS, SCORERS, HOOKS_DIR):
        for path in sorted((base_fact / folder).rglob("*.py")):
            where = where_in(base_fact, path)
            problems += [Problem(where, MESSAGE, line) for line in _calls(path.read_text(encoding="utf-8"))]
    return problems
