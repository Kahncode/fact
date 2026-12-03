"""
The seeded API's private project and its people, one of each role, for the UI's role scenarios (`web/e2e/roles.spec.ts`).

`vault` is active, private and of organization `default` (so neither public nor internal), its home `example/vault`
on the fake GitHub (`seeded_github.py`), which serves its `.fact/project.yaml`. A viewer, a member and an admin of it
are `users` with their `project_access` rows, as their GitHub permissions would give them, and each gets a session
cookie signed as the API signs one at sign-in, written to `--roles-file` as `{role: cookie value}` for Playwright.
Its Inbox holds one item, a task held for a person (`task_held`, no run), whose Done and Plan a viewer sees disabled.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

from fact.api import organizations
from fact.api.auth.session import Identity
from fact.api.project_access.rows import record
from fact.core.access_models import User
from fact.core.enums import DEFAULT_SEVERITY, AccessRole, NotificationType, ProjectStatus
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.models import Notification, Project, Repository
from fastapi import FastAPI

PROJECT = "vault"
HOME = f"example/{PROJECT}"
PROJECT_YAML = f"""name: {PROJECT}
fact: ">=0.0.0"
repositories:
  - full_name: {HOME}
    role: app
task_source:
  type: github
  repo: {HOME}
workflows:
  default: standard
"""
ROLES = (AccessRole.VIEWER, AccessRole.MEMBER, AccessRole.ADMIN)
HELD_TASK = f"gh:{HOME}#1"


async def seed_roles(app: FastAPI) -> dict[str, str]:
    """Register `vault` with a viewer, a member and an admin; return each one's session cookie by role."""
    now = datetime.now(UTC)
    cookies: dict[str, str] = {}
    async with app.state.sessions() as session:
        organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
        project = Project(name=PROJECT, home_repo=HOME, status=ProjectStatus.ACTIVE, organization=organization)
        session.add(project)
        await session.flush()
        session.add(Repository(project_id=project.id, full_name=HOME, role="app", default_branch="main"))
        session.add(
            Notification(
                project_id=project.id,
                notification_type=NotificationType.TASK_HELD,
                severity=DEFAULT_SEVERITY[NotificationType.TASK_HELD],
                title="Rotate the vault keys",
                body="Only a person can do this.",
                task_key=HELD_TASK,
                dedupe_key=f"task_held:{HELD_TASK}",
            )
        )
        for role in ROLES:
            login = f"seeded-{role}"
            user = User(supabase_id=login, github_login=login, created_at=now)
            session.add(user)
            await session.flush()
            await record(session, user.id, project.id, role, now)
            identity = Identity(user_id=user.id, name=f"Seeded {role}", provider="github")
            cookies[role] = app.state.auth.sessions.issue(identity)
        await session.commit()
    return cookies


def write_roles(roles_file: Path, cookies: dict[str, str]) -> None:
    """Write the cookies for the Playwright scenarios: `{role: cookie value}`."""
    roles_file.parent.mkdir(parents=True, exist_ok=True)
    roles_file.write_text(json.dumps(cookies), encoding="utf-8")
