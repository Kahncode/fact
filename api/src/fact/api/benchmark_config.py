"""The config a benchmark run, fill or comparison is decided from: the project's own, read as every start reads it."""

from fact.api.projects import registered
from fact.api.task_ref import TaskReadError, project_files
from fact.core.config_files import ConfigError
from fact.core.logging import get_logger
from fact.core.project_config import ProjectConfig
from fact.core.settings import Settings
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


async def config_now(settings: Settings, session: AsyncSession, name: str) -> ProjectConfig | None:
    """Return the project's config; None when it cannot be read (logged)."""
    ref = next((r for r in await registered(session) if r.name == name), None)
    if ref is None:
        return None
    try:
        config, _ = await project_files(settings, ref)
    except (ConfigError, TaskReadError) as exc:
        log.warning("benchmark_config_unread", project=name, error=str(exc))
        return None
    return config
