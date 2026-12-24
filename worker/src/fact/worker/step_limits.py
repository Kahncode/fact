"""
A step stopped at its limit by the worker: what it says, and whether its agent session goes on (`fact.core.step_limits`).

An agent session goes on past its time or turn limit only while it makes progress (its last stretch changed the
workspace, `workspace_state`) and at most `max_continuations` times (`docs/spec/observability.md`, The guard on
resuming). The step decides it as it ends, so its own log and row say it; the workflow then resumes the session or not
(`fact.sdk.session_limits`). A shell step has no session: it ends there.
"""

import time
from collections import Counter
from collections.abc import Sequence

from fact.core.harness_spec import RESUME
from fact.core.logging import get_logger
from fact.core.step_inputs import AgentStepInput
from fact.core.step_limits import LimitReached, minutes
from fact.core.types import WorkspaceHandle
from fact.worker.path_limit import worktree_state
from fact.worker.runners import Runner, RunnerError
from fact.worker.workspace_git import WorkspaceGit

log = get_logger(__name__)

STOP_GRACE_S = 30.0  # between asking a harness to stop at its limit and killing it: it writes its result meanwhile

type WorkspaceState = dict[
    str, tuple[str, str]
]  # by clone: its head, and the tree of its files when any is uncommitted


async def workspace_state(runner: Runner, handle: WorkspaceHandle) -> WorkspaceState | None:
    """
    Return what every clone holds, to compare two moments: commits and uncommitted changes; None when git cannot say.

    A clean clone, as most are when a session starts, costs a `git status`: only a changed one's files are hashed.
    """
    state: WorkspaceState = {}
    try:
        for name, worktree in handle.repos.items():
            git = WorkspaceGit(runner, handle, worktree)
            head = await git.value("rev-parse", "--verify", "HEAD^{commit}")
            changed = await git.lines("--no-optional-locks", "status", "--porcelain")
            state[name] = (head, await worktree_state(git) if changed else "")
    except (RunnerError, OSError) as exc:
        log.warning("workspace_state_unread", run_id=handle.run_id, error=str(exc))
        return None
    return state


def progressed(before: WorkspaceState | None, after: WorkspaceState | None) -> bool:
    """Whether a stretch changed the workspace; one git could not read counts as changed, as the bound still holds."""
    return before is None or after is None or before != after


def turn_limit(spec: AgentStepInput, turns: int | None) -> str:
    """Return the turn limit a session reached, in words: the step's, else the turns its harness stopped at."""
    return f"{spec.max_turns or turns or 0} turns"


def time_limit(spec: AgentStepInput) -> str:
    return minutes(spec.timeout_s or 0.0)


def time_left(spec: AgentStepInput, started: float) -> float | None:
    """Return the seconds left of the step's time limit since it `started` (`time.monotonic`); None without a limit."""
    return None if spec.timeout_s is None else max(spec.timeout_s - (time.monotonic() - started), 0.0)


def _named(value: str) -> str:
    return f"{value.removesuffix('s')} limit"  # "60 min limit", "300 turn limit"


def _stretches(reached: Sequence[str]) -> str:
    return " and ".join(f"{times} × {value}" for value, times in Counter(reached).items())  # noqa: RUF001 - as people read it


def session_limit(spec: AgentStepInput, value: str, *, session_id: str | None, changed: bool) -> LimitReached:
    """Decide what follows a session that reached the limit `value`: resumed, or ended by the guard and why."""
    reached = [*spec.limits_reached, value]
    if session_id is None or not spec.harness.can(RESUME):
        return LimitReached(value=value, note="its session cannot be resumed")
    if not changed:
        return LimitReached(value=value, note=f"the last {value} changed nothing")
    if len(reached) > spec.max_continuations:
        return LimitReached(value=value, note=f"ran {_stretches(reached)}")
    of = f"{len(reached) + 1} of {spec.max_continuations + 1}"
    return LimitReached(value=value, resumes=True, note=f"reached its {_named(value)}, resumed ({of})")


async def after_limit(
    runner: Runner, spec: AgentStepInput, value: str, before: WorkspaceState | None, session_id: str | None
) -> LimitReached:
    """Compare the clones with what they held as the stretch started (`before`) and decide (`session_limit`)."""
    changed = progressed(before, await workspace_state(runner, spec.handle))
    return session_limit(spec, value, session_id=session_id, changed=changed)


def session_summary(spec: AgentStepInput, limit: LimitReached) -> str:
    """Return the step's line: the limit, and past the guard the stretches that ran and why it stopped."""
    if limit.resumes:
        return limit.note
    ran = f"ran {_stretches([*spec.limits_reached, limit.value])}"
    why = ran if limit.note == ran else f"{ran}; {limit.note}"
    return f"reached its {_named(limit.value)}, not resumed: {why}"


def shell_limit(timeout_s: float) -> LimitReached:
    value = minutes(timeout_s)
    return LimitReached(value=value, note=f"ran past its {_named(value)}")
