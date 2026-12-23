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
- the step declarations are valid (each harness a `Harness`, one declaring `resume` wherever a step resumes its
  session: an `Interactive` step, an `Agent` that asks), and `workflows.plan`, when set, in `.fact/project.yaml` names a
  workflow that exists;
- each sandbox a workflow (`sandbox`) or `.fact/project.yaml` (`default_sandbox`) names has its folder with a
  `Dockerfile`, `.fact/sandboxes/<name>/Dockerfile`, but `stock`, fact's stock image;
- no workflow's `sandbox_args` weakens the sandbox's isolation (`fact.core.sandbox_args`), as a runner refuses unless
  its owner allows it;
- the folder holds at least one workflow file, except the factory project's (`factory/.fact/`), which may hold none;
  the built-in workflows' (`builtin/.fact/`) needs no route hook;
- each workflow config file (`.fact/workflows/<name>.yaml`) loads, names a defined workflow, sets only its stages
  (or `*`) and names only prompts that exist;
- each scorer file (`.fact/scorers/*.py`, `_`-prefixed files skipped) follows the workflow import rules, imports and
  defines only scorers (`@fact.sdk.scorer(name)` on a `fact.sdk.Scorer`), each name once, checked as workflows are
  (`fact.sdk.check_scorers`);
- each schedule file (`.fact/schedules/<name>.yaml`) loads (a valid 5-field cron, exactly one of `prompt` and
  `body`), names a defined workflow and, with `prompt`, a prompt that exists;
- `.fact/hooks/route.py` exists (the factory project's too) with exactly one `@route` function; each hook file
  (`.fact/hooks/*.py`, `_`-prefixed files skipped) follows the workflow import rules (only `fact.sdk` of fact and the
  project's own `.fact` modules), imports, names a hook fact knows and defines its hook alone; and `route`, called over
  sample tasks (every work type and complexity, no labels, an idea, a child; the factory's are onboarding tasks),
  returns a workflow the version defines on each (`fact.sdk.check_hooks`).

A `.fact/` whose `project.yaml` names a base (`extends`) is checked laid over it (`fact.sdk.extends.checked_tree`):
`stock` is fact's own `.fact/` of the fact running the check, a repository at a ref is fetched with the git
credentials of the environment. A base's files may read an experiment (`self.experiment`): a project that does not
declare it gets the default (`fact.sdk.experiments`).

The same check runs in a project's CI (`.github/actions/check`), inside a run whose change touches `.fact/` (a check of
its `Checks` step) and when the worker loads a config version (`fact.worker.loader`), which refuses one that fails.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from fact.core.builtin_workflows import builtin_root
from fact.core.config_files import ConfigError
from fact.core.factory_project import factory_root
from fact.core.project_config import (
    FACT_DIR,
    PROJECT_FILE,
    REPO_FILE,
    ProjectConfig,
    incompatible,
    load_project_config,
    load_repo_config,
)
from fact.core.sandbox_args import refused_sandbox_args
from fact.core.sandboxes import SANDBOXES_SUBDIR, STOCK_SANDBOX
from fact.core.version import VERSION
from fact.sdk.base import FactWorkflow
from fact.sdk.check_hooks import hook_file_problems, hook_problems, import_hooks
from fact.sdk.check_schedules import schedule_problems
from fact.sdk.check_scorers import import_scorer_modules, scorer_problems
from fact.sdk.check_source import (
    SCORERS,
    WORKFLOWS,
    Problem,
    import_problem,
    source_problems,
    static_problems,
    workflow_files,
)
from fact.sdk.check_workflow_files import workflow_file_problems
from fact.sdk.check_workflows import (
    config_names_problems,
    import_workflow_modules,
    workflow_classes,
    workflow_harnesses,
    workflow_name,
    workflow_problems,
)
from fact.sdk.extends import ExtendsError, checked_tree

__all__ = [
    "Problem",
    "check",
    "config_names_problems",
    "hook_file_problems",
    "hook_problems",
    "import_problem",
    "main",
    "repo_config_problems",
    "source_problems",
    "static_problems",
    "workflow_classes",
    "workflow_files",
    "workflow_harnesses",
    "workflow_problems",
]


SANDBOXES = SANDBOXES_SUBDIR.name  # `.fact/sandboxes/`, in the checked folder
CHECK_PACKAGE = "fact_check_project"  # the package the check imports a `.fact/`'s hooks under (`check_hooks`)


def is_factory_dir(fact_dir: Path) -> bool:
    """
    Whether `fact_dir` is a `.fact/` shipping with fact, by where it is in this fact's own checkout.

    The factory project's `factory/.fact/` and the built-in workflows' `builtin/.fact/`: their `project.yaml` names no
    repository, and they need no route hook.
    """
    return is_builtin_dir(fact_dir) or fact_dir.resolve() == (factory_root() / FACT_DIR).resolve()


def is_builtin_dir(fact_dir: Path) -> bool:
    """Whether `fact_dir` is the built-in workflows' `builtin/.fact/` in this fact's own checkout: it routes nothing."""
    return fact_dir.resolve() == (builtin_root() / FACT_DIR).resolve()


def config_problems(fact_dir: Path, version: str = VERSION) -> tuple[ProjectConfig | None, list[Problem]]:
    """Load `.fact/project.yaml` and check its `fact` range includes `version`; the config, or None, and the problems."""
    where = f"{FACT_DIR}/{PROJECT_FILE}"
    try:
        config = load_project_config(fact_dir.parent, factory=is_factory_dir(fact_dir))
    except ConfigError as exc:
        return None, [Problem(where, str(exc), exc.line)]
    mismatch = incompatible(config, version)
    return config, [Problem(where, str(mismatch))] if mismatch else []


def repo_config_problems(fact_dir: Path) -> list[Problem]:
    """`.fact/repo.yaml`, when there is one, must load: the `Checks` step runs its commands."""
    if not (fact_dir / REPO_FILE).is_file():
        return []
    try:
        load_repo_config(fact_dir.parent)
    except ConfigError as exc:
        return [Problem(f"{FACT_DIR}/{REPO_FILE}", str(exc), exc.line)]
    return []


def sandbox_args_problems(workflows: Sequence[type[FactWorkflow]]) -> list[Problem]:
    """
    Report the workflows' `sandbox_args` a runner refuses by default (`fact.core.sandbox_args`), as when it loads.

    The check knows no runner: a limit (`--memory`, `--cpus`, `--pids-limit`) passes when bounded, and a runner whose
    owner allows them (`allow_unsafe_sandbox_args`) loads what this reports.
    """
    return [
        Problem(
            f"workflow {cls.__name__}", f"sandbox_args: {refused} is refused by a runner unless its owner allows it"
        )
        for cls in workflows
        for refused in refused_sandbox_args(cls.sandbox_args, None)
    ]


def sandbox_problems(
    fact_dir: Path, config: ProjectConfig | None, workflows: Sequence[type[FactWorkflow]]
) -> list[Problem]:
    """Report each sandbox a workflow or `default_sandbox` names that has no `.fact/sandboxes/<name>/Dockerfile`."""
    named = [(f"workflow {cls.__name__}", cls.sandbox) for cls in workflows if cls.sandbox]
    if config is not None and config.default_sandbox:
        named.append((f"{FACT_DIR}/{PROJECT_FILE}", config.default_sandbox))
    return [
        Problem(where, f"sandbox {name!r} has no {FACT_DIR}/{SANDBOXES}/{name}/Dockerfile")
        for where, name in named
        if name != STOCK_SANDBOX and not (fact_dir / SANDBOXES / name / "Dockerfile").is_file()
    ]


def check(fact_dir: Path, version: str = VERSION) -> list[Problem]:
    """Check the project's `.fact/` folder against fact `version`; every problem found, none when it passes."""
    config, problems = config_problems(fact_dir, version)
    problems += repo_config_problems(fact_dir)
    problems += static_problems(fact_dir)
    if not workflow_files(fact_dir) and not is_factory_dir(fact_dir):
        problems.append(Problem(f"{FACT_DIR}/{WORKFLOWS}", "holds no workflow file"))
    problems += hook_file_problems(fact_dir, route=not is_builtin_dir(fact_dir))
    modules, failed = import_workflow_modules(fact_dir)
    workflows = [cls for module in modules.values() for cls in workflow_classes(module)]
    problems += failed + workflow_problems(workflows, fact_dir) + sandbox_args_problems(workflows)
    problems += sandbox_problems(fact_dir, config, workflows)
    if config is not None and not failed:
        problems += config_names_problems(config, workflows)
    if not failed:
        problems += workflow_file_problems(fact_dir, workflows)
    problems += schedule_problems(fact_dir, None if failed else workflows)
    scorer_modules, broken_scorers = import_scorer_modules(fact_dir)
    problems += broken_scorers + scorer_problems(fact_dir, scorer_modules, workflows)
    if not failed:
        hooks, broken = import_hooks(fact_dir, CHECK_PACKAGE, modules)
        names = [workflow_name(cls) for cls in workflows]
        problems += broken or hook_problems(fact_dir, hooks, names, factory=is_factory_dir(fact_dir))
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m fact.sdk.check", description=__doc__.split("\n\n")[0].strip())
    parser.add_argument("fact_dir", nargs="?", default=FACT_DIR, type=Path, help="the project's .fact/ folder")
    args = parser.parse_args(argv)
    fact_dir: Path = args.fact_dir.resolve()
    if not fact_dir.is_dir():
        print(f"{args.fact_dir}: no such folder", file=sys.stderr)  # noqa: T201
        return 2
    try:
        with checked_tree(fact_dir) as checked:  # laid over its base when its `project.yaml` names one (`extends`)
            sys.path.insert(0, str(checked / WORKFLOWS))  # a workflow may import its `_`-prefixed siblings
            sys.path.insert(0, str(checked / SCORERS))  # and a scorer its own
            problems = check(checked)
    except (ConfigError, ExtendsError) as exc:
        problems = [Problem(f"{FACT_DIR}/{PROJECT_FILE}", f"extends: {exc}")]
    for problem in problems:
        print(problem, file=sys.stderr)  # noqa: T201
    if problems:
        print(f"fact {VERSION}: {len(problems)} problem(s) in {args.fact_dir}", file=sys.stderr)  # noqa: T201
        return 1
    print(f"fact {VERSION}: {args.fact_dir} passes")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
