"""
Check a project's schedule files, `.fact/schedules/<name>.yaml` (`fact.core.schedule_config`).

Each must load (its cron 5 valid fields, exactly one of `prompt` and `body`), name a workflow the project's code defines
(`@workflow(name)`) and, with `prompt`, name a prompt that exists under `.fact/prompts/`.
"""

from collections.abc import Sequence
from pathlib import Path

from fact.core.config_files import ConfigError, load_config_file
from fact.core.project_config import FACT_DIR
from fact.core.schedule_config import SCHEDULES_DIR, ScheduleConfig, schedule_files
from fact.sdk.base import FactWorkflow
from fact.sdk.check_source import Problem
from fact.sdk.check_workflows import PROMPTS, workflow_name


def schedule_problems(fact_dir: Path, workflows: Sequence[type[FactWorkflow]] | None) -> list[Problem]:
    """Every problem of the schedule files under `fact_dir`; `workflows` None (they did not import) skips their names."""
    names = None if workflows is None else {workflow_name(cls) for cls in workflows}
    problems: list[Problem] = []
    for path in schedule_files(fact_dir):
        where = f"{FACT_DIR}/{SCHEDULES_DIR}/{path.name}"
        try:
            config = load_config_file(path, ScheduleConfig)
        except ConfigError as exc:
            problems.append(Problem(where, str(exc), exc.line))
            continue
        if names is not None and config.workflow not in names:
            problems.append(Problem(where, f"workflow: names workflow {config.workflow!r}, which no workflow defines"))
        if config.prompt is not None and not (fact_dir / PROMPTS / f"{config.prompt}.md").is_file():
            problems.append(
                Problem(
                    where,
                    f"prompt: names prompt {config.prompt!r}, but {FACT_DIR}/{PROMPTS}/{config.prompt}.md is missing",
                )
            )
    return problems
