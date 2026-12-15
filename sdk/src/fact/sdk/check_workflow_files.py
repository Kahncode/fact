"""
Check a project's workflow config files, `.fact/workflows/<name>.yaml` (`fact.core.workflow_config`).

Each must load, name a workflow the project's code defines (`@workflow(name)`), set only stages of that workflow's
manifest (or a `Checks` step, by its attribute's name), and name only prompts that exist under `.fact/prompts/`.
"""

from collections.abc import Sequence
from pathlib import Path

from fact.core.config_files import ConfigError, load_config_file
from fact.core.project_config import FACT_DIR
from fact.core.workflow_config import WORKFLOWS_DIR, WorkflowConfig, workflow_config_files
from fact.sdk.base import FactWorkflow
from fact.sdk.check_source import Problem
from fact.sdk.check_workflows import PROMPTS, workflow_name
from fact.sdk.checks import Checks
from fact.sdk.stages import declarations


def workflow_file_problems(fact_dir: Path, workflows: Sequence[type[FactWorkflow]]) -> list[Problem]:
    """Every problem of the workflow config files under `fact_dir`, checked against the imported `workflows`."""
    by_name = {workflow_name(cls): cls for cls in workflows}
    problems: list[Problem] = []
    for path in workflow_config_files(fact_dir):
        where = f"{FACT_DIR}/{WORKFLOWS_DIR}/{path.name}"
        try:
            config = load_config_file(path, WorkflowConfig)
        except ConfigError as exc:
            problems.append(Problem(where, str(exc), exc.line))
            continue
        name = path.stem
        cls = by_name.get(name)
        if cls is None:
            problems.append(Problem(where, f"names workflow {name!r}, which no workflow defines"))
            continue
        problems += [Problem(where, message) for message in _stage_problems(config, cls, fact_dir)]
    return problems


def _stage_problems(config: WorkflowConfig, cls: type[FactWorkflow], fact_dir: Path) -> list[str]:
    stage_ids = {stage.id for stage in cls.stage_manifest}
    # a `Checks` step's settings are the loop's, under its own name: its stages are its checks'
    stage_ids |= {d.id for d in declarations(cls) if isinstance(d, Checks)}
    found: list[str] = []
    for key, settings in config.stages.items():
        if key not in stage_ids:
            found.append(f"stages.{key}: workflow {cls.__name__} has no stage {key!r}")
        if settings.prompt is not None and not (fact_dir / PROMPTS / f"{settings.prompt}.md").is_file():
            found.append(
                f"stages.{key}: names prompt {settings.prompt!r}, but {FACT_DIR}/{PROMPTS}/{settings.prompt}.md is missing"
            )
    return found
