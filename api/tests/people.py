"""People for the API tests: a user row with its roles, and the session cookie that signs them in."""

from datetime import UTC, datetime
from uuid import uuid4

from fact.api.auth.session import COOKIE, Identity
from fact.core.access_models import ProjectAccess, User
from fact.core.models import Project
from fastapi import FastAPI
from sqlalchemy import select


async def person(
    app: FastAPI,
    name: str,
    roles: dict[str, str] | None = None,
    *,
    factory_admin: bool = False,
    login: str | None = None,
) -> str:
    """Add a user with a role on each project named in `roles` (checked now); return their session cookie's value."""
    now = datetime.now(UTC)
    async with app.state.sessions() as session, session.begin():
        user = User(supabase_id=name, github_login=login, factory_admin=factory_admin, created_at=now)
        session.add(user)
        await session.flush()
        for project, role in (roles or {}).items():
            project_id = await session.scalar(select(Project.id).where(Project.name == project))
            session.add(ProjectAccess(user_id=user.id, project_id=project_id, role=role, checked_at=now))
        user_id = user.id
    return app.state.auth.sessions.issue(Identity(user_id=user_id, supabase_id=name))


async def admin_cookie(app: FastAPI) -> str:
    """Return the cookie of a factory admin with no role, as the local sign-in's user is."""
    return await person(app, f"factory-admin-{uuid4().hex[:8]}", factory_admin=True)


def cookie_headers(cookie: str, origin: str | None = None) -> dict[str, str]:
    """Return the headers sending `cookie`, and the API's own `Origin` a cookie write needs."""
    return {"Cookie": f"{COOKIE}={cookie}", **({"Origin": origin} if origin else {})}
