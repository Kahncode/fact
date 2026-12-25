"""`GET /projects/{project}/open-tasks`: the open tasks the follow-ups' `dedupe` session checks against."""

from datetime import UTC, datetime, timedelta

from fact.api.routers.open_tasks import BODY_START_CHARS
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def _row(n: int, labels: list[str], **extra: object) -> MirroredTask:
    fields: dict[str, object] = {
        "key": f"gh:Kahncode/fact#{n}",
        "project": "fact",
        "repo": "Kahncode/fact",
        "title": f"Task {n}",
        "state": "open",
        "labels": labels,
        "body": f"Body {n}.",
        "updated_at": T0 + timedelta(hours=n),
    }
    return MirroredTask(**(fields | extra))


async def test_it_lists_the_open_ideas_planned_ready_and_human_tasks_newest_first(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        session.add_all(
            [
                _row(1, ["fact:planned", "fact:idea"], body="x" * (BODY_START_CHARS + 5)),
                _row(2, ["fact:planned"]),
                _row(3, ["fact:ready", "fact:needs-human"]),
                _row(4, ["fact:idea"], state="closed"),  # closed
                _row(5, ["type:bug"]),  # no state label
                _row(6, ["fact:idea"], project="remote", repo="Kahncode/remote"),  # another project
                _row(7, ["fact:ready"], key="fact:fact/nightly", repo=None),  # internal
                _row(8, ["fact:ready", "fact:idea"]),  # ready wins, then idea
                _row(9, ["type:human", "fact:needs-human"]),  # a human task
            ]
        )
        await session.commit()

    response = await client.get("/api/v1/projects/fact/open-tasks")

    assert response.status_code == 200  # noqa: PLR2004
    body = response.json()
    assert [(t["key"], t["state"]) for t in body["tasks"]] == [
        ("gh:Kahncode/fact#9", "human"),
        ("gh:Kahncode/fact#8", "ready"),
        ("gh:Kahncode/fact#3", "ready"),
        ("gh:Kahncode/fact#2", "planned"),
        ("gh:Kahncode/fact#1", "idea"),
    ]
    idea = body["tasks"][-1]
    assert (len(idea["body_start"]), idea["body_cut"]) == (BODY_START_CHARS, True)
    assert (body["tasks"][3]["body_start"], body["tasks"][3]["body_cut"]) == ("Body 2.", False)
    assert body["omitted"] == 0
