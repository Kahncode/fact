"""Reading again the signed-in person's own roles on quiet projects, as they open the UI (`GET /auth/session`)."""

from datetime import UTC, datetime

from fact.api.project_access.refresh import quiet_pairs, refresh_pairs
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.settings import Settings
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


async def refresh_own(settings: Settings, session: AsyncSession, user_id: int) -> None:
    """Read again the person's roles on quiet projects not read for `access.ttl`; a failure leaves them as they were."""
    pairs = await quiet_pairs(session, user_id, settings.access.ttl, datetime.now(UTC))
    if not pairs:
        return
    try:
        app = github_app.shared_app(settings)
    except GitHubAppConfigError as exc:
        log.warning("access_without_github", error=str(exc))
        return
    await refresh_pairs(session, app, pairs, lambda: datetime.now(UTC))
