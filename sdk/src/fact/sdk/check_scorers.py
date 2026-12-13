"""
The scorers' half of `fact.sdk.check`: `.fact/scorers/*.py`, checked as workflows are (`fact.sdk.scorers`).

Each scorer file imports only `fact.sdk` of fact (`fact.sdk.check_source.static_problems`), imports, and defines only
scorers: `fact.sdk.Scorer` subclasses marked `@fact.sdk.scorer(name)`, each name once; a scorer is checked as a
workflow (`workflow_problems`: its manifest, the prompts and files it names, its step declarations). A workflow file
defines no scorer, and a scorer file no workflow.
"""

import importlib.util
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from fact.core.project_config import FACT_DIR
from fact.sdk.base import FactWorkflow
from fact.sdk.check_source import SCORERS, Problem, import_problem, where_in
from fact.sdk.check_source import scorer_files as files
from fact.sdk.check_workflows import workflow_classes, workflow_problems
from fact.sdk.scorers import Scorer, scorer_spec


def import_scorer_modules(fact_dir: Path, prefix: str = "fact_check_scorer") -> tuple[list[ModuleType], list[Problem]]:
    """Import every scorer file under a module name of its own; the modules and the files that failed."""
    modules: list[ModuleType] = []
    problems: list[Problem] = []
    for path in files(fact_dir):
        name = f"{prefix}_{re.sub(r'\W', '_', path.stem)}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            problems.append(Problem(where_in(fact_dir, path), "cannot be imported"))
            continue
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # dataclasses and pydantic look their module up while it runs
        try:
            spec.loader.exec_module(module)
        except Exception as exc:  # noqa: BLE001 - every error a scorer file raises is a problem to report
            sys.modules.pop(name, None)
            problems.append(import_problem(fact_dir, path, exc))
            continue
        modules.append(module)
    return modules, problems


def scorer_problems(
    fact_dir: Path, scorer_modules: Sequence[ModuleType], workflows: Sequence[type[FactWorkflow]]
) -> list[Problem]:
    """Check the scorers the scorer modules define, and that the workflows define none."""
    problems = [
        Problem(f"workflow {cls.__name__}", "is a scorer: put it in .fact/scorers/")
        for cls in workflows
        if issubclass(cls, Scorer)
    ]
    found: dict[str, type[FactWorkflow]] = {}
    for module in scorer_modules:
        where = where_in(fact_dir, Path(module.__file__ or module.__name__))
        classes = workflow_classes(module)
        if not classes:
            problems.append(Problem(where, "defines no scorer (a `fact.sdk.Scorer` marked `@fact.sdk.scorer(name)`)"))
        for cls in classes:
            spec = scorer_spec(cls)
            if spec is None:
                problems.append(Problem(where, f"{cls.__name__} is a workflow: put it in {FACT_DIR}/workflows/"))
                continue
            if spec.name in found:
                problems.append(Problem(f"{FACT_DIR}/{SCORERS}", f"scorer {spec.name!r} is defined twice"))
            found[spec.name] = cls
    return problems + workflow_problems(list(found.values()), fact_dir)


def scorers_of(scorer_modules: Sequence[ModuleType]) -> list[type[FactWorkflow]]:
    """Return the scorer classes the modules define (`@fact.sdk.scorer`)."""
    return [cls for module in scorer_modules for cls in workflow_classes(module) if scorer_spec(cls) is not None]
