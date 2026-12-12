"""`file_follow_ups` adding to an idea already filed, and what the dedupe session hands it: its warning and the open tasks."""

from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import FileFollowUpsInput, OpenTasksInput
from fact.core.follow_ups import CoveredFollowUp, FollowUpAppend
from fact.worker.activities import task_status
from follow_ups_env import IDEA, FakeWriter, _activities, _file_twice, _spec, _step


class BodyWriter(FakeWriter):
    """Keeps each task's body: an edit replaces it, as GitHub does."""

    def __init__(self, bodies: dict[str, str]) -> None:
        super().__init__()
        self.bodies = dict(bodies)
        self.edits: list[str] = []

    async def read_body(self, key: str) -> str:
        return self.bodies[key]

    async def edit(self, key: str, *, title: str | None = None, body: str | None = None) -> None:
        del title
        if body is not None:
            self.bodies[key] = body
            self.edits.append(key)


IDEA_KEY = "gh:acme/widget#5"


APPEND = FollowUpAppend(
    key=IDEA_KEY,
    title="refactor: split it",
    marker="<!-- fact:follow-up run/1 -->",
    section="## From run on T\n\n### refactor: split it\n\nAlso in `b.py`.\n\n<!-- fact:follow-up run/1 -->",
)


COVERED = CoveredFollowUp(title="fix: the formatter", key="gh:acme/widget#6", why="#6 changes the formatter.")


async def test_an_append_goes_into_the_ideas_body_once_and_a_covered_one_is_only_listed(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = BodyWriter({IDEA_KEY: "The idea.\n\n<!-- fact:proposed r/follow-ups -->\n"})
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)
    spec = _spec(run_id, None, appends=[APPEND], covered=[COVERED])

    sent = await _file_twice(tmp_path, client, spec)  # a retried activity

    assert writer.edits == [IDEA_KEY]  # once: the retry finds the marker
    assert writer.bodies[IDEA_KEY] == (f"The idea.\n\n<!-- fact:proposed r/follow-ups -->\n\n{APPEND.section}\n")
    assert writer.created == []  # no issue filed for it
    assert sent == []  # an append notifies nobody
    step = await _step(client, run_id)
    outputs = step["outputs"]
    assert outputs["appended"] == [IDEA_KEY]
    assert outputs["tasks"] == {"created": [], "edited": [IDEA_KEY]}
    assert outputs["covered"] == {"fix: the formatter": {"key": "gh:acme/widget#6", "why": "#6 changes the formatter."}}
    assert "warning" not in outputs


async def test_the_dedupe_warning_is_the_steps(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: FakeWriter())
    spec = FileFollowUpsInput(
        run_id=run_id,
        project="acme",
        stage_id="follow_ups",
        attempt=1,
        proposal=IDEA,
        dedupe_warning="the dedupe session failed: timed out",
    )

    result = await _activities(tmp_path, client).file_follow_ups(spec)

    assert result.created == {"follow-ups": "gh:acme/widget#11"}
    assert result.warning == "the dedupe session failed: timed out"


async def test_it_reads_the_open_tasks_from_the_api(tmp_path: Path, client: httpx.AsyncClient) -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={"tasks": [{"key": IDEA_KEY, "title": "I", "state": "idea"}], "omitted": 2})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        found = await _activities(tmp_path, client, http).read_open_tasks(OpenTasksInput(run_id="r", project="acme"))

    assert paths == ["/api/v1/projects/acme/open-tasks"]
    assert ([t.key for t in found.tasks], found.omitted) == ([IDEA_KEY], 2)
