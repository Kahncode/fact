"""
The `file_follow_ups` tests' world: a fake task source, the activities on a project, and the step they report.

`Filer` is the fake `file_follow_ups` the workflow tests run.
"""

import json
from pathlib import Path

import httpx
from fact.core.activity_contract import FILE_FOLLOW_UPS
from fact.core.follow_ups import FileFollowUpsInput, FileFollowUpsResult
from fact.core.proposal import Proposal, ProposedTask
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.tasks import TaskStatus
from fact.worker.activities.follow_ups import FollowUpActivities
from fact.worker.registry import StaticRegistry
from fact.worker.reporting import StepReporter
from temporalio import activity

PROJECT_FILE = """name: acme
fact: "~0.8"
repositories:
  - full_name: acme/widget
    role: app
task_source:
  type: github
  repo: acme/widget
"""
IDEA = Proposal(
    create=[
        ProposedTask(ref="follow-ups", title="Follow-ups from T", body="Left by fact run.\n\n## A\n\nWhy.", idea=True)
    ]
)


class FakeWriter:
    """A task source that creates `#<n>` per task, or fails every create with `fail`."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.created: list[list[str]] = []
        self.blockers: list[tuple[str, str]] = []
        self.fail = fail

    async def find_marked(self, markers: list[str]) -> dict[str, str]:
        del markers
        return {}

    async def create(self, title: str, body: str, labels: list[str]) -> str:
        del title, body
        if self.fail is not None:
            raise self.fail
        self.created.append(labels)
        return f"gh:acme/widget#{len(self.created) + 10}"

    async def read_body(self, key: str) -> str:
        return key

    async def edit(self, key: str, *, title: str | None = None, body: str | None = None) -> None: ...

    async def set_parent(self, key: str, parent: str) -> None: ...

    async def add_blocker(self, key: str, blocker: str) -> None:
        self.blockers.append((key, blocker))

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None: ...

    async def advance_status(self, key: str, status: TaskStatus) -> None: ...

    async def tracks(self, key: str) -> bool:
        return bool(key)

    async def close_with(self, key: str, comment: str, marker: str, *, completed: bool = False) -> None: ...


def _activities(tmp_path: Path, client: httpx.AsyncClient, http: httpx.AsyncClient | None = None) -> FollowUpActivities:
    repo = tmp_path / "widget"
    (repo / ".fact").mkdir(parents=True)
    (repo / ".fact" / "project.yaml").write_text(PROJECT_FILE, encoding="utf-8")
    registry = StaticRegistry([ProjectRef(name="acme", home="acme/widget", path=repo)])
    reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
    return FollowUpActivities(reporter, Settings(), http, registry=registry)


def _spec(run_id: str, proposal: Proposal | None = IDEA, **extra: list) -> FileFollowUpsInput:
    return FileFollowUpsInput(
        run_id=run_id, project="acme", stage_id="follow_ups", attempt=1, proposal=proposal, **extra
    )


async def _step(client: httpx.AsyncClient, run_id: str) -> dict:
    (step,) = [s for s in (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"] if s["stage_id"] == "follow_ups"]
    return step


async def _file_twice(
    tmp_path: Path, client: httpx.AsyncClient, spec: FileFollowUpsInput, status: int = 200
) -> list[dict[str, object]]:
    """File `spec` twice (a retried activity); return the bodies posted to the notifications API."""
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/notifications"):
            sent.append(json.loads(request.content))
            return httpx.Response(status, json={})
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        activities = _activities(tmp_path, client, http)
        await activities.file_follow_ups(spec)
        await activities.file_follow_ups(spec)
    return sent


class Filer:
    """`file_follow_ups`: records each call, creates a key per task, or fails with `fail`."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[FileFollowUpsInput] = []
        self.fail = fail

    @activity.defn(name=FILE_FOLLOW_UPS)
    async def file_follow_ups(self, spec: FileFollowUpsInput) -> FileFollowUpsResult:
        self.calls.append(spec)
        if self.fail is not None:
            raise self.fail
        tasks = spec.proposal.create if spec.proposal is not None else []
        created = {t.ref: f"gh:acme/widget#{i}" for i, t in enumerate(tasks)}
        return FileFollowUpsResult(created=created, appended=list(dict.fromkeys(a.key for a in spec.appends)))
