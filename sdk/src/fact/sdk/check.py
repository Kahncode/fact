"""
Check a project's `.fact/` against this fact version: `python -m fact.sdk.check .fact` (or `fact-check .fact`).

It reports every problem it finds, one line each, and exits 1 when there is any:

- `.fact/project.yaml` loads and its `fact` range includes this version;
- each workflow file (`.fact/workflows/*.py`, `_`-prefixed files skipped) imports only `fact.sdk` of fact (never
  `temporalio`, `fact.core` or an internal `fact.sdk.<module>`) and never calls `execute_activity` (read from its
  syntax tree, before anything runs);
- the workflows import, which derives each one's stage manifest;
- every prompt they name (`.fact/prompts/<name>.md`: each `Agent`'s, the `Checks` fix prompt, the framework's agent
  stages such as `classify`) and every repository file a `Script` names in its command exists;
- the step declarations are valid, and `workflows` in `.fact/project.yaml` names workflows that exist.

The same check runs in a project's CI (`.github/actions/check`), inside a run whose change touches `.fact/` (a check of
its `Checks` step) and when the worker loads a config version (`fact.worker.loader`), which refuses one that fails.
"""

import argparse
import ast
import importlib.util
import inspect
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, get_args

import fact.sdk
from fact.core.activity_contract import Check
from fact.core.enums import StepKind
from fact.core.fact_check import FACT_CHECK
from fact.core.project_config import (
    FACT_DIR,
    PROJECT_FILE,
    REPO_FILE,
    ConfigError,
    ProjectConfig,
    incompatible,
    load_project_config,
    load_repo_config,
)
from fact.core.version import VERSION
from fact.sdk.base import FactWorkflow
from fact.sdk.change_set_step import ChangeSet
from fact.sdk.checks import Checks
from fact.sdk.script import Script
from fact.sdk.stages import declarations
from fact.sdk.steps import Agent
from pydantic import BaseModel

WORKFLOWS = "workflows"
PROMPTS = "prompts"
ALLOWED_MODULE = "fact.sdk"  # the one module of fact a project workflow imports
FORBIDDEN_ROOTS = ("temporalio", "fact")  # of these, only `fact.sdk` itself
FORBIDDEN_CALLS = frozenset({"execute_activity", "start_activity", "execute_local_activity", "start_local_activity"})
CHECKS: frozenset[str] = frozenset(get_args(Check)) - {"setup", FACT_CHECK}  # those two are the framework's
ON_GREEN = ("merge", "wait")
_PROMPT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_DEFINITION = "__temporal_workflow_definition"


@dataclass(frozen=True)
class Problem:
    """One thing wrong, in `where` (a file relative to the project root, or a workflow)."""

    where: str
    message: str

    def __str__(self) -> str:
        """Render it as `where: message`."""
        return f"{self.where}: {self.message}"


def workflow_files(fact_dir: Path) -> list[Path]:
    """Return the workflow files the worker loads: `.fact/workflows/*.py`, sorted, `_`-prefixed ones skipped."""
    return [p for p in sorted((fact_dir / WORKFLOWS).glob("*.py")) if not p.name.startswith("_")]


def _where(fact_dir: Path, path: Path) -> str:
    try:
        return path.relative_to(fact_dir.parent).as_posix()
    except ValueError:
        return str(path)


def _imported(node: ast.Import | ast.ImportFrom) -> list[str]:
    """Return the modules an import statement imports (`from fact import sdk` imports `fact.sdk`)."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if node.level or not node.module:
        return []  # relative: the project's own modules
    if node.module in FORBIDDEN_ROOTS:
        return [f"{node.module}.{alias.name}" for alias in node.names]
    return [node.module]


def _forbidden(module: str) -> bool:
    root = module.partition(".")[0]
    return root in FORBIDDEN_ROOTS and module != ALLOWED_MODULE


def _not_public(node: ast.Import | ast.ImportFrom) -> list[str]:
    """Return the names a `from fact.sdk import ...` takes that `fact.sdk` does not export (its internals)."""
    if not isinstance(node, ast.ImportFrom) or node.level or node.module != ALLOWED_MODULE:
        return []
    return [alias.name for alias in node.names if alias.name not in fact.sdk.__all__]


def _called(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else None


def source_problems(source: str, where: str) -> list[Problem]:
    """Check one workflow file's imports and calls from its syntax tree; a file that does not parse is a problem."""
    try:
        tree = ast.parse(source, filename=where)
    except SyntaxError as exc:
        return [Problem(where, f"does not parse: {exc.msg} (line {exc.lineno})")]
    problems: list[Problem] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            problems += [
                Problem(where, f"line {node.lineno}: imports {m}; a workflow imports only {ALLOWED_MODULE} of fact")
                for m in _imported(node)
                if _forbidden(m)
            ]
            problems += [
                Problem(where, f"line {node.lineno}: imports {name} from {ALLOWED_MODULE}, which does not export it")
                for name in _not_public(node)
            ]
        elif isinstance(node, ast.Call) and (name := _called(node)) in FORBIDDEN_CALLS:
            problems.append(
                Problem(where, f"line {node.lineno}: calls {name}; steps run activities, workflows never do")
            )
    return problems


def static_problems(fact_dir: Path) -> list[Problem]:
    """Check every workflow file's imports and calls, without running anything."""
    problems: list[Problem] = []
    for path in workflow_files(fact_dir):
        problems += source_problems(path.read_text(encoding="utf-8"), _where(fact_dir, path))
    return problems


def config_problems(fact_dir: Path, version: str = VERSION) -> tuple[ProjectConfig | None, list[Problem]]:
    """Load `.fact/project.yaml` and check its `fact` range includes `version`; the config, or None, and the problems."""
    where = f"{FACT_DIR}/{PROJECT_FILE}"
    try:
        config = load_project_config(fact_dir.parent)
    except ConfigError as exc:
        return None, [Problem(where, str(exc))]
    reason = incompatible(config, version)
    return config, [Problem(where, reason)] if reason else []


def workflow_classes(module: ModuleType) -> list[type[FactWorkflow]]:
    """`FactWorkflow` subclasses defined in `module` and decorated themselves (`@fact.sdk.workflow`)."""
    return [
        cls
        for _, cls in inspect.getmembers(module, inspect.isclass)
        if issubclass(cls, FactWorkflow) and cls.__module__ == module.__name__ and _DEFINITION in vars(cls)
    ]


def import_workflows(fact_dir: Path) -> tuple[list[type[FactWorkflow]], list[Problem]]:
    """Import every workflow file under a module name of its own; the workflows found and the files that failed."""
    found: list[type[FactWorkflow]] = []
    problems: list[Problem] = []
    for path in workflow_files(fact_dir):
        name = f"fact_check_{re.sub(r'\W', '_', path.stem)}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            problems.append(Problem(_where(fact_dir, path), "cannot be imported"))
            continue
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # dataclasses and pydantic look their module up while it runs
        try:
            spec.loader.exec_module(module)
        except Exception as exc:  # noqa: BLE001 - every error a workflow file raises is a problem to report
            sys.modules.pop(name, None)
            problems.append(Problem(_where(fact_dir, path), f"does not import: {type(exc).__name__}: {exc}"))
            continue
        found += workflow_classes(module)
    return found, problems


def _agents(cls: type[FactWorkflow]) -> list[Agent[Any]]:
    """Every `Agent` the workflow runs: declared, a `ChangeSet`'s `ci_fix`, a `Checks` fix."""
    agents: list[Agent[Any]] = []
    for declaration in declarations(cls):
        if isinstance(declaration, Agent):
            agents.append(declaration)
        elif isinstance(declaration, ChangeSet) and isinstance(declaration.ci_fix, Agent):
            agents.append(declaration.ci_fix)
        elif isinstance(declaration, Checks) and isinstance(declaration.fix, Agent):
            agents.append(declaration.fix)
    return agents


def prompts_named(cls: type[FactWorkflow]) -> set[str]:
    """
    Return every prompt the workflow's sessions read.

    Each agent's, each `Checks` fix prompt, and the prompt of each of the framework's agent stages in its manifest
    (`classify`, `resolve_conflicts`, `review_reply`, `answer`: their ids).
    """
    agents = _agents(cls)
    names = {a.prompt for a in agents}
    names |= {d.fix_prompt for d in declarations(cls) if isinstance(d, Checks) and isinstance(d.fix, Agent)}
    own = {a.id for a in agents}
    names |= {s.id for s in cls.stage_manifest if s.kind == StepKind.AGENT and s.id not in own}
    return names


def _scripts(cls: type[FactWorkflow]) -> list[Script[Any, Any]]:
    scripts: list[Script[Any, Any]] = []
    for declaration in declarations(cls):
        if isinstance(declaration, Script):
            scripts.append(declaration)
        elif isinstance(declaration, ChangeSet) and declaration.describe_script is not None:
            scripts.append(declaration.describe_script)
    return scripts


def files_named(script: Script[Any, Any]) -> list[str]:
    """Return the repository files a `Script`'s command names: its relative-path arguments (`.fact/steps/x.py`)."""
    if not script.workspace:
        return []  # it runs without a checkout: its arguments are no repository files
    return [
        arg
        for arg in script.argv
        if "/" in arg and not arg.startswith(("-", "/", "~")) and "://" not in arg and "=" not in arg
    ]


def _is_model(value: object) -> bool:
    return value is None or (isinstance(value, type) and issubclass(value, BaseModel))


def declaration_problems(cls: type[FactWorkflow]) -> list[str]:  # noqa: C901 - one rule per step type
    """Say what is wrong with the workflow's step declarations, each as a sentence."""
    found: list[str] = []
    if cls.steps is FactWorkflow.steps:
        found.append("defines no `steps` method")
    for d in declarations(cls):
        if isinstance(d, Agent) and not _PROMPT_NAME.fullmatch(d.prompt):
            found.append(f"{d.id}: prompt name {d.prompt!r} must be letters, digits, '-' or '_'")
        if isinstance(d, Agent) and not _is_model(d.answer):
            found.append(f"{d.id}: `answer` must be a pydantic model")
        if isinstance(d, Checks):
            found += [f"{d.id}: unknown check {c!r}, one of {sorted(CHECKS)}" for c in d.checks if c not in CHECKS]
            if not d.checks:
                found.append(f"{d.id}: names no check")
            if d.max_fixes < 0:
                found.append(f"{d.id}: max_fixes must be 0 or more")
        if isinstance(d, ChangeSet):
            if d.on_green not in ON_GREEN:
                found.append(f"{d.id}: on_green must be one of {list(ON_GREEN)}, not {d.on_green!r}")
            if d.max_ci_fixes < 0 or d.max_base_syncs < 1:
                found.append(f"{d.id}: max_ci_fixes must be 0 or more and max_base_syncs 1 or more")
        if isinstance(d, Script) and not (_is_model(d.input) and _is_model(d.output)):
            found.append(f"{d.id}: `input` and `output` must be pydantic models")
    return found


def workflow_problems(workflows: Sequence[type[FactWorkflow]], fact_dir: Path) -> list[Problem]:
    """Check the imported workflows: their manifests, the files they name, their declarations."""
    problems: list[Problem] = []
    root = fact_dir.parent
    for cls in workflows:
        where = f"workflow {cls.__name__}"
        try:
            cls.manifest()
        except Exception as exc:  # noqa: BLE001 - any failure to derive it is the problem
            problems.append(Problem(where, f"its stage manifest cannot be derived: {exc}"))
        problems += [
            Problem(where, f"names prompt {name!r}, but {FACT_DIR}/{PROMPTS}/{name}.md is missing")
            for name in sorted(prompts_named(cls))
            if _PROMPT_NAME.fullmatch(name) and not (fact_dir / PROMPTS / f"{name}.md").is_file()
        ]
        for script in _scripts(cls):
            problems += [
                Problem(where, f"{script.id}: runs {arg}, which is not in the repository")
                for arg in files_named(script)
                if not (root / arg).exists()
            ]
        problems += [Problem(where, message) for message in declaration_problems(cls)]
    return problems


def _names(workflows: Iterable[type[FactWorkflow]]) -> list[str]:
    return [getattr(cls, _DEFINITION).name for cls in workflows]


def config_names_problems(config: ProjectConfig, workflows: Sequence[type[FactWorkflow]]) -> list[Problem]:
    """Each workflow name `workflows` in `.fact/project.yaml` maps to must be defined, and defined once."""
    names = _names(workflows)
    problems = [
        Problem(f"{FACT_DIR}/{WORKFLOWS}", f"workflow {n!r} is defined twice") for n in set(names) if names.count(n) > 1
    ]
    mapped = {"default": config.workflows.default, **config.workflows.by_type}
    problems += [
        Problem(f"{FACT_DIR}/{PROJECT_FILE}", f"workflows.{label} names workflow {name!r}, which no workflow defines")
        for label, name in mapped.items()
        if name not in names
    ]
    return problems


def repo_config_problems(fact_dir: Path) -> list[Problem]:
    """`.fact/repo.yaml`, when there is one, must load: the `Checks` step runs its commands."""
    if not (fact_dir / REPO_FILE).is_file():
        return []
    try:
        load_repo_config(fact_dir.parent)
    except ConfigError as exc:
        return [Problem(f"{FACT_DIR}/{REPO_FILE}", str(exc))]
    return []


def check(fact_dir: Path, version: str = VERSION) -> list[Problem]:
    """Check the project's `.fact/` folder against fact `version`; every problem found, none when it passes."""
    config, problems = config_problems(fact_dir, version)
    problems += repo_config_problems(fact_dir)
    problems += static_problems(fact_dir)
    if not workflow_files(fact_dir):
        problems.append(Problem(f"{FACT_DIR}/{WORKFLOWS}", "holds no workflow file"))
    workflows, failed = import_workflows(fact_dir)
    problems += failed + workflow_problems(workflows, fact_dir)
    if config is not None and not failed:
        problems += config_names_problems(config, workflows)
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m fact.sdk.check", description=__doc__.split("\n\n")[0].strip())
    parser.add_argument("fact_dir", nargs="?", default=FACT_DIR, type=Path, help="the project's .fact/ folder")
    args = parser.parse_args(argv)
    fact_dir: Path = args.fact_dir.resolve()
    if not fact_dir.is_dir():
        print(f"{args.fact_dir}: no such folder", file=sys.stderr)  # noqa: T201
        return 2
    sys.path.insert(0, str(fact_dir / WORKFLOWS))  # a workflow may import its `_`-prefixed siblings
    problems = check(fact_dir)
    for problem in problems:
        print(problem, file=sys.stderr)  # noqa: T201
    if problems:
        print(f"fact {VERSION}: {len(problems)} problem(s) in {args.fact_dir}", file=sys.stderr)  # noqa: T201
        return 1
    print(f"fact {VERSION}: {args.fact_dir} passes")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
