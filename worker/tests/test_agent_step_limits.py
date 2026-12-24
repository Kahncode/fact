"""agent_step at its time or turn limit: the worker stops the session, and says whether the step resumes it."""

# ruff: noqa: F811 - the tests take the fixtures imported from agent_env by name
import subprocess
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from agent_env import (
    HARNESS,
    HOME,
    STREAMED,
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
    result,
)
from fact.core.enums import StepOutcome
from fact.core.step_limits import limit_of
from fact.core.types import StepResult
from fact.worker.activities.agent_outcome import reached_limit
from fact.worker.heartbeats import heartbeating
from fact.worker.runners import process
from fact.worker.step_limits import session_limit, session_summary, workspace_state
from temporalio.testing import ActivityEnvironment

HOUR_S = 3600.0


def _git(*args: str, cwd: Path) -> None:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
    subprocess.run(["git", *identity, *args], cwd=cwd, capture_output=True, check=True)  # noqa: S603, S607


@pytest.fixture
def clone(env: Env) -> Path:
    """Return the workspace's clone, a git repository with its files committed."""
    path = Path(env.handle.repos[HOME])
    _git("init", "-q", cwd=path)
    _git("add", ".", cwd=path)
    _git("commit", "-qm", "init", cwd=path)
    return path


async def _run_to_the_limit(env: Env, monkeypatch: pytest.MonkeyPatch, before_stop: Callable[[], None]) -> StepResult:
    """Run a session that never ends on its own; its time is up once the step knows its session id."""

    async def stop_at(_timeout: float, stop: Callable[[], Awaitable[None]]) -> None:
        await env.started()
        before_stop()
        await stop()

    monkeypatch.setattr(process, "_stop_at", stop_at)
    activity_env = ActivityEnvironment()
    activity_env.on_heartbeat = lambda *details: env.session_known.set() if "s-1" in details else None
    spec = env.input(timeout_s=0.001, max_continuations=3)
    step = env.activities(FakeHarness(delay=60)).agent_step
    return await activity_env.run(heartbeating, lambda: step(spec), 0.01)


async def test_a_session_that_changed_the_workspace_is_stopped_at_its_time_limit_to_be_resumed(
    env: Env, clone: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = await _run_to_the_limit(env, monkeypatch, lambda: _write(clone / "new.py", "half done"))

    limit = limit_of(got.outputs)
    assert limit is not None
    assert limit.resumes
    assert (got.outcome, got.session_id) == (StepOutcome.STOPPED_BY_MONITOR, "s-1")
    assert (got.usage.tokens_in, got.usage.partial) == (STREAMED.tokens_in, True)  # what the events reported
    log = env.log_file("output.log").read_text("utf-8")
    assert "resumed (2 of 4)" in log
    assert "cancelled" not in log
    assert (await env.step())["outputs"]["limit"]["note"] == limit.note  # the run graph's node shows it


@pytest.mark.usefixtures("clone")
async def test_a_session_that_changed_nothing_ends_at_its_limit(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    got = await _run_to_the_limit(env, monkeypatch, lambda: None)

    limit = limit_of(got.outputs)
    assert limit is not None
    assert not limit.resumes
    assert got.outcome == StepOutcome.STOPPED_BY_MONITOR
    assert "changed nothing" in got.summary


async def test_a_session_at_its_turn_limit_goes_through_the_same_guard(env: Env, clone: Path) -> None:
    writes = ["git", "-C", str(clone), "rm", "-q", "--cached", ".fact/prompts/implement.md"]
    limited = FakeHarness(result("no_answer", answer=None, turn_limit_reached=True), commands=[writes])
    got = await env.run(limited, timeout_s=HOUR_S, max_continuations=1)
    limit = limit_of(got.outputs)
    assert limit is not None
    assert (limit.value, limit.resumes, limit.note) == (
        "100 turns",
        True,
        "reached its 100 turn limit, resumed (2 of 2)",
    )


@pytest.mark.parametrize(
    ("reached", "value", "changed", "resumes", "summary"),
    [
        ([], "60 min", True, True, "reached its 60 min limit, resumed (2 of 4)"),
        (["60 min"] * 2, "300 turns", True, True, "reached its 300 turn limit, resumed (4 of 4)"),
        (["60 min"] * 3, "60 min", True, False, "reached its 60 min limit, not resumed: ran 4 × 60 min"),  # noqa: RUF001
        (
            ["60 min"],
            "60 min",
            False,
            False,
            "reached its 60 min limit, not resumed: ran 2 × 60 min; the last 60 min changed nothing",  # noqa: RUF001
        ),
    ],
)
def test_the_guard_resumes_while_there_is_progress_and_room(  # noqa: PLR0913 - the table's columns
    env: Env, reached: list[str], value: str, *, changed: bool, resumes: bool, summary: str
) -> None:
    spec = env.input(limits_reached=reached, max_continuations=3)
    limit = session_limit(spec, value, session_id="s-1", changed=changed)
    assert limit.resumes is resumes
    assert session_summary(spec, limit) == summary


def test_a_harness_that_cannot_resume_ends_at_its_limit(env: Env) -> None:
    once = HARNESS.model_copy(update={"capabilities": []})
    spec = env.input(harness=once, max_continuations=3)
    assert not session_limit(spec, "60 min", session_id="s-1", changed=True).resumes


@pytest.mark.parametrize(
    ("end", "timed_out", "expected"),
    [
        ("interrupted", True, "60 min"),
        ("error", True, "60 min"),  # a harness that knows no stop: its agent was killed under it
        ("answered", True, None),  # it answered as it was stopped: the answer stands
        ("rate_limited", True, None),
        ("interrupted", False, None),  # not the step's limit
    ],
)
def test_what_counts_as_the_time_limit(env: Env, end: str, *, timed_out: bool, expected: str | None) -> None:
    assert reached_limit(env.input(timeout_s=HOUR_S), result(end), timed_out=timed_out) == expected


async def test_the_workspace_state_tells_any_edit_and_any_commit(env: Env, clone: Path) -> None:
    states = [await workspace_state(env.runner, env.handle)]
    _write(clone / "a.py", "1")
    states.append(await workspace_state(env.runner, env.handle))
    assert await workspace_state(env.runner, env.handle) == states[-1]
    _write(clone / "a.py", "2")  # the same file, still uncommitted
    states.append(await workspace_state(env.runner, env.handle))
    _git("add", ".", cwd=clone)
    _git("commit", "-qm", "a", cwd=clone)
    states.append(await workspace_state(env.runner, env.handle))
    assert None not in states
    assert all(states[i] != states[j] for i in range(4) for j in range(i))


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
