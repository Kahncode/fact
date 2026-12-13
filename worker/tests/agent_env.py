"""
The agent step's test world: a fake harness program run by the harness protocol through `LocalRunner`.

It runs against the real API app (`fixtures/fake_harness.py`). Test modules import `env` and `handle` as fixtures.
"""

import asyncio
import json
import sys
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fact.core.claude_usage import ClaudeUsage
from fact.core.harness_protocol import (
    HarnessRequest,
    HarnessResult,
    ProgressEvent,
    SessionEvent,
    ToolDenial,
    UsageEvent,
    event_line,
)
from fact.core.settings import Settings
from fact.core.step_inputs import AgentStepInput
from fact.core.types import StepResult, Task, Usage, WorkspaceHandle
from fact.sdk import claude_code
from fact.worker.activities.agent import AgentActivities
from fact.worker.heartbeats import heartbeating
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner, Runner
from httpx import AsyncClient
from temporalio.testing import ActivityEnvironment

FAKE = Path(__file__).parent / "fixtures" / "fake_harness.py"
HOME = "acme/widget"
USAGE = Usage(tokens_in=1200, tokens_out=340, cost_usd=0.25, turns=110, peak_context_tokens=900)
TASK = Task(key="gh:acme/widget#1", id="T-1", title="Add a thing", body="Do it", acceptance_criteria=["works"])
DONE = {"status": "done", "summary": "Added the thing.", "title": "feat(T-1): add a thing"}
RAW = [json.dumps({"type": "system", "session_id": "s-1"}), json.dumps({"type": "assistant", "text": "done"})]
# what the events reported, for a session cut short before its result: no cost was reported
STREAMED = Usage(tokens_in=715, tokens_out=50, cache_read_tokens=600, cache_write_tokens=100, turns=2, partial=True)
EVENTS = [
    event_line(SessionEvent(session_id="s-1")),
    event_line(UsageEvent(usage=STREAMED.model_copy(update={"peak_context_tokens": 705}))),
    event_line(ProgressEvent(text="result 1: error_max_turns, 101 turns, session cost $0.2000")),
]
# the step's harness, as `AgentSteps.session` passes it, and what the runner's pool supplies for its secret
HARNESS = claude_code(model="opus")
TOKEN = "oauth-token-value-0123456789"  # noqa: S105 - a test value
POOL_ENV = {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}


def result(
    end: str = "answered",
    answer: dict[str, Any] | None = DONE,
    denials: tuple[ToolDenial, ...] = (),
    **extra: Any,  # noqa: ANN401
) -> HarnessResult:
    values = {
        "end": end,
        "answer": answer,
        "final_message": "all done",
        "session_id": "s-1",
        "usage": USAGE,
        "denied_tools": list(denials),
        "detail": "stop reason success, 110 turns",
    }
    return HarnessResult.model_validate(values | extra)


@dataclass
class FakeHarness:
    """The script of one fake harness: what it prints, records, waits and returns (`fixtures/fake_harness.py`)."""

    result: HarnessResult | None = field(default_factory=result)
    delay: float = 0.0
    wait_for: Path | None = None  # the session ends once this file exists: the test says when
    exit: int = 0
    stderr: str = ""
    session_files: dict[str, str] = field(default_factory=dict)
    resume_check: bool = False
    commands: list[list[str]] = field(default_factory=list)  # run as the session's shell commands, in its cwd
    folder: Path | None = None  # set by `Env`

    def script(self) -> Path:
        assert self.folder is not None
        script = {
            "record": str(self.folder / "record.jsonl"),
            "raw": RAW,
            "events": EVENTS,
            "delay": self.delay,
            "wait_for": None if self.wait_for is None else str(self.wait_for),
            "exit": self.exit,
            "stderr": self.stderr,
            "session_files": self.session_files,
            "resume_check": self.resume_check,
            "commands": self.commands,
            "result": None if self.result is None else self.result.model_dump(mode="json"),
        }
        path = self.folder / "script.json"
        path.write_text(json.dumps(script), encoding="utf-8")
        return path

    async def command(self, _spec: AgentStepInput) -> list[str]:
        return self.argv()

    def argv(self) -> list[str]:
        return [sys.executable, str(FAKE), str(self.script())]

    def records(self) -> list[dict[str, Any]]:
        assert self.folder is not None
        path = self.folder / "record.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        return [json.loads(line) for line in lines]

    @property
    def requests(self) -> list[HarnessRequest]:
        return [HarnessRequest.model_validate(r["request"]) for r in self.records()]


@pytest.fixture
def handle(tmp_path: Path, run_id: str) -> WorkspaceHandle:
    root = tmp_path / "ws"
    prompts = root / "widget" / ".fact" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "implement.md").write_text("Implement it in $workspace\n$context", encoding="utf-8")
    return WorkspaceHandle(run_id=run_id, root=str(root), task_queue="sandbox", repos={HOME: str(root / "widget")})


@dataclass
class Env:
    """One agent_step test: the API client and a workspace whose home repo has `implement.md`."""

    client: AsyncClient
    tmp_path: Path
    handle: WorkspaceHandle
    on_usage: Callable[[ClaudeUsage], Awaitable[None]] | None = None  # the runner's usage watch
    base_root: Path | None = None  # the version's combined `.fact/` folder, when it extends a base
    runner: Runner = field(default_factory=lambda: LocalRunner(Settings()))
    session_known: asyncio.Event = field(default_factory=asyncio.Event)  # set by a beat naming the session

    pool_env: Mapping[str, str] = field(default_factory=lambda: POOL_ENV)  # what the runner's pool supplies

    def activities(
        self,
        harness: FakeHarness,
        client: AsyncClient | None = None,
        *,
        own_command: bool = False,
        follow_interval: float | None = 0.02,
        **reporter: float,
    ) -> AgentActivities:
        """
        Return the activities running `harness`; with `own_command`, the step's harness value names its command.

        A long `follow_interval` leaves the events to the poll after the command ended: all of them in one poll; None
        follows at the step's own pace (an interactive turn's, or a background step's).
        """
        harness.folder = harness.folder or self.tmp_path
        logs = StepReporter("http://test", client or self.client, log_dir=self.tmp_path / "logs", **reporter)
        command = None if own_command else harness.command
        pool = dict(self.pool_env)
        return AgentActivities(
            logs,
            self.runner,
            self.on_usage,
            secrets=lambda: pool,
            command=command,
            follow_interval=follow_interval,
            base_root=self.base_root,
        )

    def input(self, **extra: Any) -> AgentStepInput:  # noqa: ANN401
        values = {
            "run_id": self.handle.run_id,
            "stage_id": "implement",
            "attempt": 1,
            "handle": self.handle,
            "task": TASK,
            "prompt_name": "implement",
            "context": "ctx here",
            "harness": HARNESS,
            "max_turns": 100,
            "permission_mode": "auto",
        }
        return AgentStepInput.model_validate(values | extra)

    async def run(self, fake: FakeHarness, /, **extra: object) -> StepResult:
        return await ActivityEnvironment().run(self.activities(fake).agent_step, self.input(**extra))

    async def step(self) -> dict[str, Any]:
        (step,) = (await self.client.get(f"/api/v1/runs/{self.handle.run_id}")).json()["steps"]
        return step

    async def artifact(self, key: str) -> str:
        return (await self.client.get(f"/api/v1/artifacts/{key}")).text

    def log_file(self, name: str, attempt: int = 1) -> Path:
        return self.tmp_path / "logs" / self.handle.run_id / "implement" / str(attempt) / name

    def start(self, activity_env: ActivityEnvironment, harness: FakeHarness) -> asyncio.Task[StepResult]:
        """Start the step under the framework's beats, as a worker runs it; `started` returns once one names s-1."""
        activity_env.on_heartbeat = lambda *details: self.session_known.set() if "s-1" in details else None
        step = self.activities(harness).agent_step
        return asyncio.create_task(activity_env.run(heartbeating, lambda: step(self.input()), 0.01))

    async def started(self) -> None:
        """Wait until the step followed the fake's events: a heartbeat carries its session id."""
        async with asyncio.timeout(30):
            await self.session_known.wait()


@pytest.fixture
def env(client: AsyncClient, tmp_path: Path, handle: WorkspaceHandle) -> Env:
    return Env(client, tmp_path, handle)
