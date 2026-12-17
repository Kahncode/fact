"""
The seeded API's AI edit runs, for the Playwright scenarios of the AI edit page and of a new project's setup.

There is no worker: an AI edit start (`POST /projects/demo/edit`, the factory's `edit` workflow) is recorded running at
its `edit` step with the agent's opening message (it speaks first: what is out of date), and its interactive step is
kept here, in memory, as the `edit` workflow would keep it. Until a message, `fact-check` has not run, so Open PR is
refused. A message gets a reply, the PR's title and summary as the step's output, a planning checkpoint that changed
`.fact/project.yaml` (`outputs.changes`) and a `fact-check` that passed; Open PR records the change set `open` with a
made-up PR (nothing is written to the fake GitHub) and ends the run `succeeded`; Pause ends it `stopped`, keeping its
draft. The status query answers the step's `SessionStatus`.

A new project's setup (the factory's `onboard` workflow) is played the same way, but for its opening turn: it shows the
config found (`seeded_onboarding.OPENING`) with its check passed, so Open PR is on at once.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any

import httpx
import seeded_onboarding
from fact.core.factory_project import ONBOARD_WORKFLOW
from fact.core.gates import SessionAction, SessionActionType, SessionState, SessionStatus
from fact.core.types import RunInput
from fastapi import HTTPException
from seeded_planning import keep, ok, say, started

WORKFLOW = "edit"
STAGE = "edit"
MANIFEST = [{"id": STAGE, "label": "Edit .fact/", "executor": "agent"}]
OPENING = (
    "I read `.fact/` against fact's SDK. The `fact` range in `.fact/project.yaml` is behind the factory's version."
    " What would you like to change?"
)
REPLY = "I raised the `fact` range in `.fact/project.yaml`; `fact-check` passes."
OUTPUT = {"title": "chore: raise the fact range", "summary": "Raises the `fact` range to the factory's version."}
PATH = ".fact/project.yaml"
DIFF = (
    f"diff --git a/{PATH} b/{PATH}\n--- a/{PATH}\n+++ b/{PATH}\n"
    '@@ -1,2 +1,2 @@\n name: demo\n-fact: "~0.1"\n+fact: "~0.9"\n'
)
PR_NUMBER = 50  # the made-up PR Open PR "opens"


@dataclass
class _Session:
    run_id: str
    home: str
    stage: str = STAGE
    path: str = PATH
    diff: str = DIFF
    turns: int = 1
    reply: str = OPENING
    output: dict[str, Any] | None = None
    check_passed: bool | None = None
    messages: int = 0

    def status(self) -> SessionStatus:
        return SessionStatus(
            stage_id=self.stage,
            state=SessionState.WAITING,
            turns=self.turns,
            reply=self.reply,
            output=self.output,
            session_id="seeded-edit-session",
            can_commit=self.check_passed is True and self.output is not None,
            check_passed=self.check_passed,
            check_summary="" if self.check_passed else None,
        )


SESSIONS: dict[str, _Session] = {}  # by workflow id


def record_start(
    client: Callable[[], httpx.AsyncClient], workflow: str, workflow_id: str, start: RunInput, home: str
) -> None:
    """For an AI edit's or a setup's start, record its run at its interactive step with the agent's opening message."""
    if workflow == ONBOARD_WORKFLOW:
        session = _Session(
            run_id=start.run_id,
            home=start.home_repo or home,
            stage=seeded_onboarding.STAGE,
            path=seeded_onboarding.PATH,
            diff=seeded_onboarding.DIFF,
            reply=seeded_onboarding.OPENING,
            output={"title": "chore(fact): set up fact", "body": "The repository's commands."},
            check_passed=True,
        )
        manifest = seeded_onboarding.MANIFEST
    elif workflow == WORKFLOW:
        session, manifest = _Session(run_id=start.run_id, home=home), MANIFEST
    else:
        return
    SESSIONS[workflow_id] = session

    async def opening(api: httpx.AsyncClient) -> None:
        if workflow == ONBOARD_WORKFLOW:
            await _checkpoint(api, session)
        await say(api, session, "agent", "Edit", session.reply, stage=session.stage)

    keep(started(client, session.run_id, opening, manifest))


def owns(workflow_id: str) -> bool:
    return workflow_id in SESSIONS


def status(workflow_id: str) -> SessionStatus | None:
    session = SESSIONS.get(workflow_id)
    return None if session is None else session.status()


async def act(api: httpx.AsyncClient, workflow_id: str, action: SessionAction) -> None:
    """Take a person's action as the `edit` workflow's interactive step would, its turn answered at once."""
    session = SESSIONS[workflow_id]
    if action.action == SessionActionType.SEND:
        await say(api, session, "person", action.author or "you", action.text, stage=session.stage)
        session.turns, session.reply, session.output, session.check_passed = session.turns + 1, REPLY, OUTPUT, True
        await _checkpoint(api, session)
        await say(api, session, "agent", "Edit", REPLY, stage=session.stage)
    elif action.action == SessionActionType.COMMIT:
        await _open_pr(api, workflow_id, session)
    elif action.action == SessionActionType.PAUSE:  # the run ends `stopped`: the session lives on as its draft
        await cancel(api, workflow_id)
    else:
        raise HTTPException(HTTPStatus.CONFLICT, "an AI edit ends with Open PR: it takes no Apply, Edit or Finish")


async def cancel(api: httpx.AsyncClient, workflow_id: str) -> None:
    """End the run `stopped` (Pause, or Discard's cancel), its conversation and work branch kept."""
    session = SESSIONS.pop(workflow_id, None)
    if session is not None:
        ok(await api.patch(f"/api/v1/runs/{session.run_id}", json={"status": "finished", "outcome": "stopped"}))


async def _checkpoint(api: httpx.AsyncClient, session: _Session) -> None:
    """Record a planning checkpoint whose work branch changes `.fact/project.yaml`, for the page's panel."""
    now = datetime.now(UTC).isoformat()
    step = {"stage_id": "checkpoint", "executor": "shell", "started_at": now, "attempt": session.turns}
    step_id = ok(await api.post(f"/api/v1/runs/{session.run_id}/steps", json=step))["id"]
    changes = [{"repo": session.home, "path": session.path, "status": "M", "diff": session.diff}]
    update = {"status": "finished", "outcome": "passed", "outputs": {"pushed": {}, "changes": changes}}
    ok(await api.patch(f"/api/v1/steps/{step_id}", json=update))


async def _open_pr(api: httpx.AsyncClient, workflow_id: str, session: _Session) -> None:
    if not session.check_passed:
        raise HTTPException(HTTPStatus.CONFLICT, "Check .fact/ has not run yet: it runs after the agent's next turn")
    url = f"https://github.com/{session.home}/pull/{PR_NUMBER}"
    change_set = {
        "output_type": "change_set",
        "state": "open",
        "data": {"prs": [{"repo": session.home, "number": PR_NUMBER, "url": url}]},
    }
    ok(await api.put(f"/api/v1/runs/{session.run_id}/outputs/change_set", json=change_set))
    await say(api, session, "fact", "fact", f"Opened {url}", stage=session.stage)
    SESSIONS.pop(workflow_id)
    ok(await api.patch(f"/api/v1/runs/{session.run_id}", json={"status": "finished", "outcome": "succeeded"}))


def stop() -> None:
    """Forget every session, before the seeded API resets (`seeded_planning.stop` cancels the starts being recorded)."""
    SESSIONS.clear()
