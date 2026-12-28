"""The config a benchmark run, fill or comparison is decided from: the project's own, read as every start reads it."""

from fact.api.lookups import ref_or_404
from fact.api.projects import registered_ref
from fact.api.task_ref import TaskReadError, project_files
from fact.core.config_files import ConfigError
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.project_config import ProjectConfig
from fact.core.settings import Settings
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


async def config_now(settings: Settings, session: AsyncSession, name: str) -> ProjectConfig | None:
    """Return the project's config; None when it cannot be read (logged)."""
    ref = await registered_ref(session, name, onboarding=False)
    if ref is None:
        return None
    try:
        config, _ = await project_files(settings, ref)
    except (ConfigError, TaskReadError) as exc:
        log.warning("benchmark_config_unread", project=name, error=str(exc))
        return None
    return config


async def benchmark_config(settings: Settings, session: AsyncSession, project: Project) -> ProjectConfig:
    """Return the project's config; refused with the reason when it cannot be read."""
    ref = await ref_or_404(session, project.name, onboarding=False)
    try:
        config, _ = await project_files(settings, ref)
    except ConfigError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except TaskReadError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return config
