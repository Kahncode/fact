"""
The seeded API's onboarding project, for the Playwright scenarios of a new project's onboarding page.

`widgets` (home `example/widgets`, which has no `.fact/` yet) is seeded `onboarding` as New project registers it, with
New project's default choices: a name and a home, nothing run for it (`docs/spec/onboarding.md`).
"""

from fact.api.onboarding import register
from fact.core.onboarding import OnboardingChoices
from fact.core.settings import Settings
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PROJECT = "widgets"
HOME = f"example/{PROJECT}"


async def seed_onboarding(sessions: async_sessionmaker[AsyncSession], settings: Settings) -> None:
    """Register `widgets` onboarding, as `POST /api/v1/projects` does."""
    async with sessions() as session:
        await register(session, settings, PROJECT, HOME, "main", choices=OnboardingChoices())
        await session.commit()
