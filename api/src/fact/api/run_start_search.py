"""Find the registered project whose task source holds a task to start (`fact.api.run_start`)."""

from fact.api.run_start import FoundTask, StartError
from fact.api.task_ref import TaskReadError, check_task, project_tasks
from fact.core.config_files import ConfigError
from fact.core.logging import get_logger
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


async def _lookup(
    settings: Settings, session: AsyncSession, ref: ProjectRef, task_key: str, *, trust: bool
) -> FoundTask | None:
    async with project_tasks(settings, session, ref) as tasks:
        if tasks is None:
            return None
        check = await check_task(tasks.source, task_key, trust=trust)
        return FoundTask(ref, tasks.config, check, tasks.workflows) if check else None


def _candidates(registered: list[ProjectRef], project: str | None) -> list[ProjectRef]:
    if project is None:
        return list(registered)
    refs = [r for r in registered if r.name == project]
    if not refs:
        raise StartError(404, f"Unknown project: {project}")
    return refs


async def _search(  # noqa: PLR0913 - as `find_task`
    settings: Settings, session: AsyncSession, refs: list[ProjectRef], task_key: str, *, strict: bool, trust: bool
) -> tuple[list[FoundTask], list[str]]:
    """Look in each project's task source; unless `strict`, a broken project is skipped, not fatal."""
    found: list[FoundTask] = []
    skipped: list[str] = []
    for ref in refs:
        try:
            f = await _lookup(settings, session, ref, task_key, trust=trust)
        except (ConfigError, TaskReadError) as exc:
            if strict:
                raise
            log.warning("task_search_skipped_project", project=ref.name, error=str(exc))
            skipped.append(f"{ref.name}: {exc}")
            continue
        if f is not None:
            found.append(f)
    return found, skipped


async def find_task(  # noqa: PLR0913 - where to look, for what, and how much to check
    settings: Settings,
    session: AsyncSession,
    registered: list[ProjectRef],
    task_key: str,
    project: str | None,
    *,
    trust: bool = True,
) -> FoundTask:
    """
    Find the registered project whose task source holds `task_key`: the given one, else every one.

    With `trust` (every start but a planning session's), the check reads whether the task's text is trusted.
    """
    refs = _candidates(registered, project)
    found, skipped = await _search(settings, session, refs, task_key, strict=project is not None, trust=trust)
    if not found:
        where = f"project {project}" if project else "any project"
        detail = f"Task {task_key} not found in the task source of {where}"
        if skipped:
            detail += " (skipped: " + "; ".join(skipped) + ")"
        raise StartError(404, detail)
    if len(found) > 1:
        names = ", ".join(f.ref.name for f in found)
        raise StartError(409, f"Task {task_key} is in several projects ({names}): pass project")
    return found[0]
