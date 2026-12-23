"""
The project hooks half of `fact.sdk.check`, and how the check and the worker import a version's hooks.

A hook file (`.fact/hooks/<hook>.py`, `_`-prefixed files skipped) is imported as `<package>.hooks.<stem>`, where
`<package>` is a package made for the version whose `workflows` subpackage holds the workflow modules already
imported (`<package>.workflows.<stem>` is the very module the worker registered), so a hook imports the project's
workflows relatively: `from ..workflows.standard import Standard`, and gets the classes its version runs.

The check requires `.fact/hooks/route.py` with exactly one `@route` function (the factory project's too), a hook
defined only in its own file, and calls `route` over sample tasks (`sample_tasks`): it must return a workflow the
version defines on each.
"""

import importlib.util
import sys
from collections.abc import Collection, Mapping
from pathlib import Path
from types import ModuleType
from typing import get_args

from fact.core.hooks import HOOKS, ROUTE, TaskInfo
from fact.core.project_config import FACT_DIR
from fact.core.types import COMPLEXITIES, TaskType
from fact.sdk.check_source import HOOKS_DIR, WORKFLOWS, Problem, hook_files, import_problem, where_in
from fact.sdk.hooks import Hook, HookError, hooks_in, route_answer

ROUTE_FILE = f"{HOOKS_DIR}/{ROUTE}.py"
ONBOARD: TaskType = "onboard"  # the factory's own work type: a project's onboarding
WORK_TYPES: tuple[TaskType, ...] = tuple(t for t in get_args(TaskType) if t != ONBOARD)


def _package(name: str, path: Path) -> ModuleType:
    package = ModuleType(name)
    package.__path__ = [str(path)]
    package.__package__ = name
    sys.modules[name] = package
    return package


def project_package(package: str, fact_dir: Path, workflow_modules: Mapping[str, ModuleType]) -> None:
    """
    Make the package `package` for a version's `.fact/`: `workflows` aliases the imported workflow modules by stem.

    Its `hooks` subpackage takes the hook modules (`import_hooks`); a module of either not imported yet (a
    `_`-prefixed helper) is found in its folder.
    """
    root = _package(package, fact_dir)
    workflows = _package(f"{package}.{WORKFLOWS}", fact_dir / WORKFLOWS)
    root.workflows = workflows  # type: ignore[attr-defined]
    for stem, module in workflow_modules.items():
        sys.modules[f"{workflows.__name__}.{stem}"] = module
        setattr(workflows, stem, module)
    root.hooks = _package(f"{package}.{HOOKS_DIR}", fact_dir / HOOKS_DIR)  # type: ignore[attr-defined]


def import_hooks(
    fact_dir: Path, package: str, workflow_modules: Mapping[str, ModuleType]
) -> tuple[dict[str, Hook], list[Problem]]:
    """
    Import every hook file of `fact_dir` under `package` (`project_package`); the hooks by name, and the problems.

    A file that does not import, a hook defined twice or outside its own file (`hooks/<hook>.py`) is a problem.
    """
    project_package(package, fact_dir, workflow_modules)
    hooks: dict[str, Hook] = {}
    problems: list[Problem] = []
    for path in hook_files(fact_dir):
        where = where_in(fact_dir, path)
        name = f"{package}.{HOOKS_DIR}.{path.stem}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            problems.append(Problem(where, "cannot be imported"))
            continue
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except Exception as exc:  # noqa: BLE001 - every error a hook file raises is a problem to report
            sys.modules.pop(name, None)
            problems.append(import_problem(fact_dir, path, exc))
            continue
        found = hooks_in(module)
        for hook, _fn in found:
            if hook != path.stem:
                problems.append(
                    Problem(where, f"defines a `{hook}` hook, which belongs in {FACT_DIR}/{HOOKS_DIR}/{hook}.py")
                )
        own = [fn for hook, fn in found if hook == path.stem]
        if len(own) > 1:
            problems.append(Problem(where, f"defines {len(own)} `@{path.stem}` functions; a hook is exactly one"))
        elif own:
            hooks[path.stem] = own[0]
    return hooks, problems


def sample_tasks(*, factory: bool = False) -> list[TaskInfo]:
    """
    Return the tasks the check routes: every work type and complexity, one with no labels, an idea and a child.

    The factory project's are all onboarding tasks, the only ones it routes; a project's are of the work types.
    """
    types = (ONBOARD,) if factory else WORK_TYPES
    tasks = [
        TaskInfo(
            key=f"gh:acme/app#{n}",
            source="github",
            title=f"A {complexity} {task_type}",
            body="The task's text.",
            labels=(f"type:{task_type}", f"complexity:{complexity}", "fact:ready"),
            type=task_type,
            complexity=complexity,
        )
        for n, (task_type, complexity) in enumerate(((t, c) for t in types for c in COMPLEXITIES), start=1)
    ]
    first = types[0]
    return [
        *tasks,
        TaskInfo(key="fact:acme/no-labels", source="internal", title="No labels", type=first),
        TaskInfo(
            key="gh:acme/app#100", source="github", title="An idea", labels=("fact:idea",), type=first, state="idea"
        ),
        TaskInfo(
            key="gh:acme/app#101",
            source="github",
            title="A child",
            labels=(f"type:{first}", "fact:ready"),
            type=first,
            parent="gh:acme/app#1",
            trigger="manual",
        ),
    ]


def route_problems(fn: Hook, workflows: Collection[str], *, factory: bool = False) -> list[Problem]:
    """Call `route` over the sample tasks; a raise, or a result that is not a workflow of the version, is a problem."""
    problems: list[Problem] = []
    for task in sample_tasks(factory=factory):
        try:
            route_answer(fn, task, workflows)
        except HookError as exc:
            problems.append(Problem(f"{FACT_DIR}/{ROUTE_FILE}", str(exc)))
    return problems


def hook_file_problems(fact_dir: Path, *, route: bool = True) -> list[Problem]:
    """
    Check the hook files by name, before anything is imported: each names a hook fact knows, and `route.py` exists.

    Every project routes its tasks, the factory project included; fact's built-in workflows (`route` False) route none,
    as each of their tasks names its workflow.
    """
    problems = [
        Problem(where_in(fact_dir, p), f"is no hook fact knows: one of {list(HOOKS)}, or `_`-prefixed for a helper")
        for p in hook_files(fact_dir)
        if p.stem not in HOOKS
    ]
    if route and not (fact_dir / ROUTE_FILE).is_file():
        message = "is missing: every project routes its tasks with a `@route` function there"
        problems.append(Problem(f"{FACT_DIR}/{ROUTE_FILE}", message))
    return problems


def hook_problems(
    fact_dir: Path, hooks: Mapping[str, Hook], workflows: Collection[str], *, factory: bool = False
) -> list[Problem]:
    """
    Check the imported hooks: `route.py` defines `route`, which routes every sample task to a workflow of the version.

    What the files' names say is `hook_file_problems`'.
    """
    fn = hooks.get(ROUTE)
    if fn is None:
        if (fact_dir / ROUTE_FILE).is_file():
            return [Problem(f"{FACT_DIR}/{ROUTE_FILE}", "defines no `@route` function")]
        return []
    return route_problems(fn, workflows, factory=factory)
