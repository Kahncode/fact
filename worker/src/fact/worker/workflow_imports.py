"""
Import and check a version's workflows and hooks from its checkout (`fact.worker.loader` pins and loads the version).

`.fact/workflows/*.py` are imported in a package unique to the project and SHA (`fact_workflows_<project>_<sha>.<stem>`),
found by a meta path finder, so the workflow sandbox can import them again by name and a workflow can import a
`_`-prefixed helper beside it relatively. Its project hooks, `.fact/hooks/*.py`, are imported next, as
`fact_project_<project>_<sha>.hooks.<stem>` beside its workflow modules (`fact.sdk.check_hooks`). Its scorers,
`.fact/scorers/*.py`, are imported by name too (`fact_scorers_<project>_<sha>_<stem>`) and served beside them
(`fact.sdk.scorers`): the workflows a version registers include them. A version that fails
`fact.sdk.check` is refused (`IncompatibleProjectError`), naming each problem; a machine that cannot check the types
(ty missing) refuses it as the machine's failure, tried again.
"""

import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from fact.core.generations import SHORT_SHA
from fact.core.project_config import FACT_DIR, ProjectConfig
from fact.sdk import check
from fact.sdk.base import FactWorkflow
from fact.sdk.check_hooks import hook_file_problems, hook_problems, import_hooks
from fact.sdk.check_scorers import scorer_problems, scorers_of
from fact.sdk.check_source import scorer_files
from fact.sdk.check_types import TypeCheckError, type_problems
from fact.sdk.check_workflows import workflow_name
from fact.sdk.hooks import Hook
from fact.worker.load_errors import LOAD, IncompatibleProjectError, WorkflowLoadError


class _WorkflowFinder(importlib.abc.MetaPathFinder):
    """Finds the loaded workflow modules by their unique names, in the host and inside the workflow sandbox."""

    def __init__(self) -> None:
        self.files: dict[str, Path] = {}
        self.packages: dict[str, Path] = {}  # a version's workflows package, by its folder

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None = None,  # noqa: ARG002
        target: ModuleType | None = None,  # noqa: ARG002
    ) -> importlib.machinery.ModuleSpec | None:
        if folder := self.packages.get(fullname):
            package = importlib.machinery.ModuleSpec(fullname, None, is_package=True)
            package.submodule_search_locations = [str(folder)]
            return package
        file = self.files.get(fullname)
        return importlib.util.spec_from_file_location(fullname, file) if file else None


_FINDER = _WorkflowFinder()


def _ident(text: str) -> str:
    return re.sub(r"\W", "_", text)


def module_name(project: str, sha: str, file: Path, *, scorer: bool = False) -> str:
    """Return a workflow file's module name, or a scorer file's (`scorer`), unique to the project and SHA."""
    version = f"{_ident(project)}_{sha[:SHORT_SHA]}"
    return f"fact_scorers_{version}_{_ident(file.stem)}" if scorer else f"fact_workflows_{version}.{_ident(file.stem)}"


def _import(name: str, file: Path) -> ModuleType:
    if _FINDER not in sys.meta_path:
        sys.meta_path.append(_FINDER)
    if _FINDER.files.get(name, file) != file:
        msg = f"{file}: the module name {name} is taken by {_FINDER.files[name]}; rename one of them"
        raise WorkflowLoadError(msg)
    _FINDER.files[name] = file
    try:
        return importlib.import_module(name)
    except Exception as exc:
        sys.modules.pop(name, None)
        del _FINDER.files[name]
        msg = f"{file}: {type(exc).__name__}: {exc}"
        fact_dir = next((p for p in file.parents if p.name == FACT_DIR), file.parent)
        problem = check.import_problem(fact_dir, file, exc)  # "the workflows import" is part of the check
        raise IncompatibleProjectError(msg, file=problem.where, line=problem.line) from exc


def load_workflows(project: str, checkout: Path, sha: str) -> tuple[type[FactWorkflow], ...]:
    """Import every `.fact/workflows/*.py` of the checkout (sorted, `_`-prefixed files skipped)."""
    found: list[type[FactWorkflow]] = []
    for file in check.workflow_files(checkout / FACT_DIR):
        name = module_name(project, sha, file)
        _FINDER.packages.setdefault(name.rpartition(".")[0], file.parent)
        found.extend(check.workflow_classes(_import(name, file)))
    return tuple(found)


def load_scorers(project: str, checkout: Path, sha: str) -> list[ModuleType]:
    """Import every `.fact/scorers/*.py` of the checkout (sorted, `_`-prefixed files skipped): their modules."""
    return [_import(module_name(project, sha, file, scorer=True), file) for file in scorer_files(checkout / FACT_DIR)]


def package_name(project: str, sha: str) -> str:
    """Return the package a version's hooks are imported under, beside its workflow modules."""
    return f"fact_project_{_ident(project)}_{sha[:SHORT_SHA]}"


def load_hooks(
    project: str, checkout: Path, sha: str, workflows: Sequence[type[FactWorkflow]]
) -> tuple[dict[str, Hook], list[check.Problem]]:
    """Import every `.fact/hooks/*.py` of the checkout and check them (`fact.sdk.check_hooks`); the hooks and problems."""
    fact_dir = checkout / FACT_DIR
    modules = {file.stem: sys.modules[module_name(project, sha, file)] for file in check.workflow_files(fact_dir)}
    hooks, problems = import_hooks(fact_dir, package_name(project, sha), modules)
    names = [workflow_name(cls) for cls in workflows]
    return hooks, problems or hook_problems(fact_dir, hooks, names)


def _refuse(project: str, problems: list[check.Problem]) -> None:
    """Refuse the version when `fact.sdk.check` found problems, naming each one."""
    if problems:
        msg = f"project {project}: {FACT_DIR}/ fails fact.sdk.check: " + "; ".join(str(p) for p in problems)
        first = next((p for p in problems if p.line is not None), problems[0])  # where to look first
        file = first.where if first.where.startswith(f"{FACT_DIR}/") else None  # a file, not a workflow's name
        raise IncompatibleProjectError(msg, file=file, line=first.line if file else None)


def refuse_wrong_types(project: str, checkout: Path) -> None:
    """Refuse the version when the types of its Python files are wrong (`fact.sdk.check_types`): it waits for ty."""
    try:
        problems = type_problems(checkout / FACT_DIR)
    except TypeCheckError as exc:  # the machine's, not the project's
        msg = f"project {project}: {exc}"
        raise WorkflowLoadError(msg, cause=LOAD) from exc
    _refuse(project, problems)


def checked_workflows(
    project: str, checkout: Path, sha: str, config: ProjectConfig | None, *, route: bool = True
) -> tuple[tuple[type[FactWorkflow], ...], dict[str, Hook]]:
    """
    Check the workflow and hook files, load them, then check what they declare (`fact.sdk.check`); refuse on a problem.

    The workflows and the hooks by name. `route` False: no route hook is needed (fact's built-in workflows).
    """
    fact_dir = checkout / FACT_DIR
    hook_files = hook_file_problems(fact_dir, route=route)
    static = check.repo_config_problems(fact_dir) + check.static_problems(fact_dir) + hook_files
    _refuse(project, static)
    workflows = load_workflows(project, checkout, sha)
    problems = check.workflow_problems(workflows, fact_dir)
    if config is not None:
        problems += check.config_names_problems(config, workflows)
    _refuse(project, problems)
    scorer_modules = load_scorers(project, checkout, sha)
    _refuse(project, scorer_problems(fact_dir, scorer_modules, workflows))
    hooks, problems = load_hooks(project, checkout, sha, workflows)
    _refuse(project, problems)
    return (*workflows, *scorers_of(scorer_modules)), hooks
