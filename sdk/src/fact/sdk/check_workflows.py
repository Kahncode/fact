"""
The half of `fact.sdk.check` that reads imported workflows.

Their manifests, the prompts and `Script` files they name, their step declarations (each agent session's harness a
`Harness`, and one that can resume wherever a step resumes its session; each external `Script` its `dry`), and the
`workflows` mapping of `.fact/project.yaml`.
"""

import importlib.util
import inspect
import re
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, get_args

from fact.core.enums import StepExecutor
from fact.core.fact_check import FACT_CHECK
from fact.core.harness_spec import RESUME, Harness
from fact.core.project_config import FACT_DIR, PROJECT_FILE, ProjectConfig
from fact.core.shared_prompts import shared_file, shared_placeholders
from fact.core.step_inputs import Check
from fact.sdk.base import FactWorkflow
from fact.sdk.change_set_step import ChangeSet
from fact.sdk.check_source import WORKFLOWS, Problem, import_problem, where_in, workflow_files
from fact.sdk.checks import Checks
from fact.sdk.interactive import Interactive
from fact.sdk.run_machine import is_chooser
from fact.sdk.scorers import Scorer
from fact.sdk.script import DRY_SELF, Script
from fact.sdk.stages import declarations
from fact.sdk.step_defaults import HARNESS
from fact.sdk.steps import Agent
from pydantic import BaseModel, ValidationError

PROMPTS = "prompts"
CHECKS: frozenset[str] = frozenset(get_args(Check)) - {"setup", FACT_CHECK}  # those two are the framework's
ON_GREEN = ("merge", "merge_all", "wait")
_PROMPT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_DEFINITION = "__temporal_workflow_definition"


def workflow_classes(module: ModuleType) -> list[type[FactWorkflow]]:
    """`FactWorkflow` subclasses defined in `module` and decorated themselves (`@fact.sdk.workflow`)."""
    return [
        cls
        for _, cls in inspect.getmembers(module, inspect.isclass)
        if issubclass(cls, FactWorkflow) and cls.__module__ == module.__name__ and _DEFINITION in vars(cls)
    ]


def import_workflow_modules(fact_dir: Path) -> tuple[dict[str, ModuleType], list[Problem]]:
    """Import every workflow file under a module name of its own; the modules by file stem and the files that failed."""
    modules: dict[str, ModuleType] = {}
    problems: list[Problem] = []
    for path in workflow_files(fact_dir):
        name = f"fact_check_{re.sub(r'\W', '_', path.stem)}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            problems.append(Problem(where_in(fact_dir, path), "cannot be imported"))
            continue
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # dataclasses and pydantic look their module up while it runs
        try:
            spec.loader.exec_module(module)
        except Exception as exc:  # noqa: BLE001 - every error a workflow file raises is a problem to report
            sys.modules.pop(name, None)
            problems.append(import_problem(fact_dir, path, exc))
            continue
        modules[path.stem] = module
    return modules, problems


def import_workflows(fact_dir: Path) -> tuple[list[type[FactWorkflow]], list[Problem]]:
    """Import every workflow file under a module name of its own; the workflows found and the files that failed."""
    modules, problems = import_workflow_modules(fact_dir)
    return [cls for module in modules.values() for cls in workflow_classes(module)], problems


def _agents(cls: type[FactWorkflow]) -> list[Agent[Any] | Interactive[Any]]:
    """Every agent session the workflow runs: an `Agent` or `Interactive` declared, a `ChangeSet`'s, a `Checks` fix."""
    agents: list[Agent[Any] | Interactive[Any]] = []
    for declaration in declarations(cls):
        if isinstance(declaration, (Agent, Interactive)):
            agents.append(declaration)
        elif isinstance(declaration, ChangeSet):
            agents += [a for a in (declaration.ci_fix, declaration.redescribe) if isinstance(a, Agent)]
        elif isinstance(declaration, Checks) and isinstance(declaration.fix, Agent):
            agents.append(declaration.fix)
    return agents


def prompts_named(cls: type[FactWorkflow]) -> set[str]:
    """
    Return every prompt the workflow's sessions read.

    Each agent's and interactive step's, each `Checks` fix prompt, and the prompt of each of the framework's agent stages in its manifest
    (`classify`, `resolve_conflicts`, `review_reply`, `answer`: their ids).
    """
    agents = _agents(cls)
    names = {a.prompt for a in agents}
    names |= {d.fix_prompt for d in declarations(cls) if isinstance(d, Checks) and isinstance(d.fix, Agent)}
    own = {a.id for a in agents}
    names |= {s.id for s in cls.stage_manifest if s.executor == StepExecutor.AGENT and s.id not in own}
    return names


def workflow_scripts(cls: type[FactWorkflow]) -> list[Script[Any, Any]]:
    """Return every `Script` the workflow declares, a slot's of a `ChangeSet` or a `Checks` too."""
    scripts: list[Script[Any, Any]] = []
    for declaration in declarations(cls):
        if isinstance(declaration, Script):
            scripts.append(declaration)
        elif isinstance(declaration, ChangeSet):
            scripts += [s for s in (declaration.describe_script, declaration.classifier) if s is not None]
        elif isinstance(declaration, Checks) and declaration.script is not None:
            scripts.append(declaration.script)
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


def workflow_harnesses(cls: type[FactWorkflow]) -> list[Harness]:
    """
    Return every harness the workflow's agent stages declare: a step's own, else the workflow's (or the SDK's).

    A stage whose harness a chooser picks (`fact.sdk.run_machine`) has none: only the machine it runs on says which.
    """
    own = {a.id: a.harness for a in _agents(cls) if a.harness is not None}
    default = cls.harness or HARNESS
    found = [own.get(s.id, default) for s in cls.stage_manifest if s.executor == StepExecutor.AGENT]
    unique: list[Harness] = []
    for harness in found:
        if isinstance(harness, Harness) and harness not in unique:  # equal values once
            unique.append(harness)
    return unique


def harness_problems(cls: type[FactWorkflow]) -> list[str]:
    """
    Each harness must be a `Harness`, and a step that resumes its session must run on one declaring `resume`.

    An `Interactive` step resumes every turn, and an `Agent` that asks a person (`ask`) resumes with the answer.
    A chooser is as good but for an `Interactive`; what it returns is known only when it runs.
    """
    if cls.harness is not None and not isinstance(cls.harness, Harness) and not is_chooser(cls.harness):
        return ["`harness` must be a harness value, such as `claude_code()` or `harness(command=[...])`"]
    found: list[str] = []
    for agent in {id(a): a for a in _agents(cls)}.values():  # a `Checks` fix may be a declared step too
        harness = agent.harness or cls.harness or HARNESS
        if is_chooser(harness):
            if isinstance(agent, Interactive):
                found.append(
                    f"{agent.id}: `harness` must be a harness value, not a chooser: its turns resume a session"
                )
            continue
        if not isinstance(harness, Harness):  # the step's own: the workflow's is checked above
            found.append(f"{agent.id}: `harness` must be a harness value, such as `claude_code()`")
            continue
        if agent.needs_resume and not harness.can(RESUME):
            why = "its turns resume the session" if isinstance(agent, Interactive) else "a question's answer resumes it"
            found.append(
                f"{agent.id}: harness {harness.name!r} cannot resume a session ({why}): declare {RESUME!r} in its "
                f"`capabilities`, or give the step a harness that can (`ask=False` for an `Agent` that never asks)"
            )
        if isinstance(agent, Interactive):  # the default is its `harness`, checked above
            found += [
                f"{agent.id}: choice {name!r} cannot resume a session (its turns resume it): declare {RESUME!r}"
                for name, choice in list(agent.choices.items())[1:]
                if not choice.can(RESUME)
            ]
    return found


def declaration_problems(cls: type[FactWorkflow]) -> list[str]:  # noqa: C901, PLR0912 - one rule per step type
    """Say what is wrong with the workflow's step declarations, each as a sentence."""
    found: list[str] = []
    if cls.steps is FactWorkflow.steps or cls.steps is Scorer.steps:
        found.append("defines no `steps` method")
    found += harness_problems(cls)
    for d in declarations(cls):
        if isinstance(d, (Agent, Interactive)) and not _PROMPT_NAME.fullmatch(d.prompt):
            found.append(f"{d.id}: prompt name {d.prompt!r} must be letters, digits, '-' or '_'")
        if isinstance(d, Agent) and not _is_model(d.answer):
            found.append(f"{d.id}: `answer` must be a pydantic model")
        if isinstance(d, Interactive) and not _is_model(d.output):
            found.append(f"{d.id}: `output` must be a pydantic model")
        if isinstance(d, Interactive) and d.check is not None and all(x is not d.check for x in declarations(cls)):
            found.append(f"{d.id}: its `check` must be a `Script` the workflow declares as a stage too")
        if isinstance(d, Checks):
            found += [f"{d.id}: unknown check {c!r}, one of {sorted(CHECKS)}" for c in d.checks if c not in CHECKS]
            if not d.checks and d.script is None:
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
        if isinstance(d, Script):
            found += script_dry_problems(d)
    return found


def script_dry_problems(script: Script[Any, Any]) -> list[str]:
    """
    Say what is wrong with how an external `Script` runs dry: it needs `dry`, "self" or an output matching `output`.

    A dry run never reaches outside the run (`fact.sdk.dry_runs`), and fact cannot know what an external script does.
    """
    if not script.external:
        return []
    if script.dry is None:
        how = "'self' (it reads `dry: true` from `FACT_CONTEXT`) or the output a dry run returns instead of running it"
        return [f"{script.id}: `external=True` needs `dry`: {how}"]
    if script.dry == DRY_SELF or not _is_model(script.output):
        return []
    try:
        script.dry_output()
    except ValidationError as exc:
        return [f"{script.id}: its `dry` output does not match its `output` model: {exc.error_count()} errors"]
    return []


def _missing_shared(cls: type[FactWorkflow], prompts: Path) -> list[str]:
    """Name each shared text (`$shared_<name>`) a prompt of the workflow uses that is not there."""
    paths = [prompts / f"{name}.md" for name in sorted(prompts_named(cls)) if _PROMPT_NAME.fullmatch(name)]
    return [
        f"prompt {path.stem!r} uses ${placeholder}, but {FACT_DIR}/{PROMPTS}/{shared_file(placeholder)} is missing"
        for path in paths
        if path.is_file()
        for placeholder in shared_placeholders(path.read_text(encoding="utf-8"))
        if not (prompts / shared_file(placeholder)).is_file()
    ]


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
        problems += [Problem(where, message) for message in _missing_shared(cls, fact_dir / PROMPTS)]
        for script in workflow_scripts(cls):
            problems += [
                Problem(where, f"{script.id}: runs {arg}, which is not in the repository")
                for arg in files_named(script)
                if not (root / arg).exists()
            ]
        problems += [Problem(where, message) for message in declaration_problems(cls)]
    return problems


def workflow_name(cls: type[FactWorkflow]) -> str:
    """Return the name `@workflow(name)` gave the class: its Temporal type."""
    return getattr(cls, _DEFINITION).name


def _names(workflows: Iterable[type[FactWorkflow]]) -> list[str]:
    return [workflow_name(cls) for cls in workflows]


def config_names_problems(config: ProjectConfig, workflows: Sequence[type[FactWorkflow]]) -> list[Problem]:
    """Each workflow must be defined once, and `workflows.plan`, if set, must name one."""
    names = _names(workflows)
    problems = [
        Problem(f"{FACT_DIR}/{WORKFLOWS}", f"workflow {n!r} is defined twice") for n in set(names) if names.count(n) > 1
    ]
    plan = config.workflows.plan
    if plan is not None and plan not in names:
        message = f"workflows.plan names workflow {plan!r}, which no workflow defines"
        problems.append(Problem(f"{FACT_DIR}/{PROJECT_FILE}", message))
    return problems
