"""
The seeded API's onboarding projects, for the Playwright scenarios of a new project's setup.

`widgets` (home `example/widgets`, which has no `.fact/` yet) is seeded `onboarding` with its setup's PR open: registered
and its setup task opened as New project does, its run in the factory project ended `succeeded` after the agent showed
the config, the person opened the PR, and nothing was merged. A project New project creates gets a live session
(`seeded_edit`, which plays the `onboard` workflow with `OPENING`).
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import httpx
from fact.api.ai_edit import create_setup_task
from fact.api.onboarding import register
from fact.core.factory_project import FACTORY_PROJECT, ONBOARD_WORKFLOW
from fact.core.onboarding import OnboardingChoices
from fact.core.settings import Settings
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PROJECT = "widgets"
HOME = f"example/{PROJECT}"
STAGE = "talk"  # the `onboard` workflow's interactive step (`factory/.fact/workflows/onboard.py`)
MANIFEST = [{"id": STAGE, "label": "Set up .fact/", "executor": "agent"}]
PR_NUMBER = 3
PATH = ".fact/repo.yaml"
DIFF = (
    f"diff --git a/{PATH} b/{PATH}\nnew file mode 100644\n--- /dev/null\n+++ b/{PATH}\n@@ -0,0 +1,7 @@\n"
    "+setup:\n+  - [pnpm, install, --frozen-lockfile]\n+lint:\n+  - [pnpm, lint]\n+test:\n+  - [pnpm, test]\n+build: []\n"
)
OPENING = """Here is how fact would work on this repository. The commands come from your CI.

| | Command | From |
| --- | --- | --- |
| **Install** | `pnpm install --frozen-lockfile` | `ci.yml` |
| **Lint** | `pnpm lint` | `ci.yml` |
| **Test** | `pnpm test` | `ci.yml` |
| **Build** | None found | |

1.1 `package.json` also has `test:e2e`, which your CI does not run. Should fact run it? I'd leave it out: it needs a browser."""


def _ok(response: httpx.Response) -> Any:  # noqa: ANN401
    if response.status_code not in {HTTPStatus.OK, HTTPStatus.CREATED}:
        msg = f"{response.request.method} {response.request.url} answered {response.status_code}: {response.text}"
        raise RuntimeError(msg)
    return response.json()


async def _register(sessions: async_sessionmaker[AsyncSession], settings: Settings) -> str:
    """Register the project `onboarding` and open its setup task, as `POST /api/v1/projects` does; the task's key."""
    async with sessions() as session:
        await register(session, settings, PROJECT, HOME, "main")
        await session.commit()
        return (await create_setup_task(session, PROJECT, "", OnboardingChoices())).key


async def seed_onboarding(
    client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    """Create `widgets` onboarding, its setup's PR open."""
    key = await _register(sessions, settings)
    at = datetime.now(UTC) - timedelta(minutes=4)
    body = {
        "project": FACTORY_PROJECT,
        "task_key": key,
        "workflow_id": f"seed-onboard-{PROJECT}",
        "workflow_type": ONBOARD_WORKFLOW,
    }
    run_id = _ok(await client.post("/api/v1/run-records", json=body))["id"]
    started = {"status": "running", "manifest": MANIFEST, "started_at": at.isoformat()}
    _ok(await client.patch(f"/api/v1/runs/{run_id}", json=started))
    await _step(client, run_id, STAGE, "agent", at, {})
    changes = [{"repo": HOME, "path": PATH, "status": "A", "diff": DIFF}]
    await _step(client, run_id, "checkpoint", "shell", at, {"pushed": {}, "changes": changes})
    url = f"https://github.com/{HOME}/pull/{PR_NUMBER}"
    for n, (author_type, author, text) in enumerate(
        [
            ("agent", "agent", OPENING),
            ("person", "you", "1.1 yes"),
            ("agent", "agent", "Left out. It is ready: open the PR."),
            ("fact", "fact", f"Opened {url}"),
        ],
        start=1,
    ):
        said = (at + timedelta(seconds=40 * n)).isoformat()
        message = {"author_type": author_type, "author": author, "source": "session", "body": text}
        _ok(await client.put(f"/api/v1/runs/{run_id}/messages/m{n}", json={**message, "stage_id": STAGE, "at": said}))
    prs = {"prs": [{"repo": HOME, "number": PR_NUMBER, "url": url}]}
    change_set = {"output_type": "change_set", "state": "open", "data": prs}
    _ok(await client.put(f"/api/v1/runs/{run_id}/outputs/change_set", json=change_set))
    _ok(await client.patch(f"/api/v1/runs/{run_id}", json={"status": "finished", "outcome": "succeeded"}))


async def _step(  # noqa: PLR0913, PLR0917 - a step's fields
    client: httpx.AsyncClient, run_id: str, stage: str, executor: str, at: datetime, outputs: dict[str, Any]
) -> None:
    begun = {"stage_id": stage, "executor": executor, "started_at": at.isoformat()}
    step = _ok(await client.post(f"/api/v1/runs/{run_id}/steps", json=begun))
    ended = {"status": "finished", "outcome": "passed", "outputs": outputs}
    _ok(await client.patch(f"/api/v1/steps/{step['id']}", json=ended))
