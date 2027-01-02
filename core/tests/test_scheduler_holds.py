"""`queue` reasons, `run_history_hold` (the failure cap) and per-window reserves."""

from datetime import UTC, datetime, timedelta

import pytest
from fact.core.capacity import RunnerSeen
from fact.core.claude_usage import ClaudeUsage, ClaudeWindow
from fact.core.codex_usage import CodexUsage, CodexWindow
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.run_history import RunRecord, run_history_hold
from fact.core.scheduler import Hold, PoolLoad, ProjectLoad, ReadyTask, ReadyTasks
from fact.core.settings_sections import ClaudeReserve, CodexReserve
from fact.core.start_queue import queue
from fact.core.subscription_usage import SubscriptionUsage
from fact.core.usage_reserve import RESET_MARGIN, Reserves, full_reason, paused_until, reserve_windows

RESET = datetime(2026, 11, 26, 18, 0, tzinfo=UTC)
FAILED = RunRecord(status=RunStatus.FINISHED, outcome=RunOutcome.FAILED, trigger=RunTrigger.SCHEDULER)
FAILED_BY_HAND = RunRecord(status=RunStatus.FINISHED, outcome=RunOutcome.FAILED, trigger=RunTrigger.MANUAL)
FAILED_RESTART = RunRecord(status=RunStatus.FINISHED, outcome=RunOutcome.FAILED, trigger=RunTrigger.RESTART)
CHAT = RunRecord(status=RunStatus.FINISHED, outcome=RunOutcome.SUCCEEDED, trigger=RunTrigger.PLAN)
CHATTING = RunRecord(status=RunStatus.RUNNING, trigger=RunTrigger.PLAN)
CODE_ERROR = FAILED.model_copy(update={"code_error": True})


def _task(task_id: str, **extra: object) -> ReadyTask:
    return ReadyTask(project="a", task_key=f"gh:acme/app#{task_id}", task_id=task_id, **extra)


def _ready(tasks: list[ReadyTask]) -> ReadyTasks:
    runner = RunnerSeen(machine_id="m", slots=5, free=5, last_seen=RESET)
    pools = [PoolLoad(pool="p", project="a", pool_type="local", max_concurrent_runs=2, active=0, runners=[runner])]
    return ReadyTasks(tasks=tasks, projects=[ProjectLoad(project="a", active=0)], pools=pools)


def test_the_queue_gives_each_task_its_reason() -> None:
    tasks = [
        _task("1", hold=Hold.DEPENDENCY, waiting_on=["gh:acme/app#9"]),
        _task("2", hold=Hold.FAILURE_CAP, failed_runs=3),
        _task("3"),
        _task("4"),
        _task("5"),
    ]
    got = [(p.task.task_id, p.hold) for p in queue(_ready(tasks))[1]]
    assert got == [
        ("1", Hold.DEPENDENCY),
        ("2", Hold.FAILURE_CAP),
        ("3", None),
        ("4", None),
        ("5", Hold.CAP),
    ]
    _, planned, _ = queue(_ready(tasks))
    assert "gh:acme/app#9" in planned[0].detail
    assert "Run now" in planned[1].detail


@pytest.mark.parametrize(
    ("history", "expected"),
    [
        ([], (True, 0, None)),
        ([RunRecord(status=RunStatus.RUNNING)], (False, 0, None)),
        ([RunRecord(status=RunStatus.WAITING), FAILED], (False, 0, None)),
        # the task's label holds it: a run end that is not `failed` holds nothing in its history
        ([RunRecord(status=RunStatus.FINISHED, outcome=RunOutcome.NEEDS_HUMAN)], (True, 0, None)),
        ([RunRecord(status=RunStatus.FINISHED, outcome=RunOutcome.STOPPED), FAILED], (True, 0, None)),
        ([FAILED, FAILED], (True, 2, None)),
        ([FAILED, FAILED, FAILED], (True, 3, Hold.FAILURE_CAP)),
        # a merged run (then reopened) ends the count
        ([FAILED, FAILED, RunRecord(status=RunStatus.FINISHED, outcome=RunOutcome.SUCCEEDED), FAILED], (True, 2, None)),
        # a run a person started resets the count: it counts itself, nothing older
        ([FAILED, FAILED_BY_HAND, FAILED, FAILED], (True, 2, None)),
        ([FAILED_BY_HAND, FAILED, FAILED, FAILED], (True, 1, None)),
        # an older run still in progress behind a failed manual one: never a second run beside it
        ([FAILED_RESTART, FAILED, FAILED], (True, 3, Hold.FAILURE_CAP)),  # no person started it
        ([FAILED_BY_HAND, RunRecord(status=RunStatus.WAITING)], (False, 0, None)),
        # its workflow's code failed, not the task: neither counted nor the end of the count
        ([CODE_ERROR, CODE_ERROR, CODE_ERROR], (True, 0, None)),
        ([FAILED, CODE_ERROR, FAILED], (True, 2, None)),
        ([CHAT, FAILED, CHATTING, FAILED, FAILED], (True, 3, Hold.FAILURE_CAP)),  # no chat lifts the cap
    ],
)
def test_run_history_hold(history: list[RunRecord], expected: tuple[bool, int, Hold | None]) -> None:
    assert run_history_hold(history, max_failed=3) == expected


DEFAULTS = Reserves(ClaudeReserve(), CodexReserve())
HOURS_5, WEEK, DAYS_30 = 300, 10_080, 43_200  # minutes


def _claude(**utilization: float) -> SubscriptionUsage:
    windows = tuple(ClaudeWindow(name=n, utilization=u, resets_at=RESET) for n, u in utilization.items())
    return SubscriptionUsage(claude=ClaudeUsage(windows=windows))


def _codex(utilization: dict[int, float], limit: str | None = None) -> SubscriptionUsage:
    """Codex's windows, by their length in minutes."""
    windows = (CodexWindow(minutes=m, utilization=u, resets_at=RESET, limit=limit) for m, u in utilization.items())
    return SubscriptionUsage(codex=CodexUsage(windows=tuple(windows)))


@pytest.mark.parametrize(
    ("usage", "full"),
    [
        (_claude(five_hour=0.89, seven_day=0.5), []),
        (_claude(five_hour=0.90), ["Claude five_hour"]),
        (_claude(seven_day=0.94, seven_day_opus=0.94, seven_day_sonnet=0.94), []),
        (_claude(seven_day=0.95), ["Claude seven_day"]),
        (_claude(seven_day_sonnet=0.95, five_hour=0.2), ["Claude seven_day_sonnet"]),
        (_claude(codex_weekly=0.99), []),  # whatever its name starts with, a window Claude reported is Claude's
        (_codex({HOURS_5: 0.89, WEEK: 0.94, DAYS_30: 0.94}), []),
        (_codex({HOURS_5 - 1: 0.90, WEEK - 1: 0.95}), ["Codex five_hour", "Codex weekly"]),
        (_codex({DAYS_30: 0.95}), ["Codex monthly"]),
        (_codex({DAYS_30 - 60: 0.95}), ["Codex monthly"]),
        (_codex({WEEK: 0.95}, limit="spark"), ["Codex spark weekly"]),
        (_codex({60: 0.99}), []),  # a length fact does not know: only once used up
        (_codex({60: 1.0}), ["Codex 60m"]),
    ],
)
def test_per_window_reserves(usage: SubscriptionUsage, full: list[str]) -> None:
    windows = reserve_windows(usage, DEFAULTS)
    assert [w.name for w in windows if w.full] == full


def test_each_account_is_held_to_its_own_reserve() -> None:
    reserves = Reserves(claude=ClaudeReserve(five_hour=0.7, weekly=0), codex=CodexReserve(five_hour=0, weekly=0.4))
    usage = _claude(five_hour=0.3, seven_day=0.99).merge(_codex({HOURS_5: 0.99, WEEK: 0.6}))
    assert [w.name for w in reserve_windows(usage, reserves) if w.full] == ["Claude five_hour", "Codex weekly"]


def test_rejecting_window_is_full_and_reasons_name_it() -> None:
    window = ClaudeWindow(name="five_hour", utilization=0.1, resets_at=RESET, rejected=True)
    windows = reserve_windows(SubscriptionUsage(claude=ClaudeUsage(windows=(window,))), DEFAULTS)
    assert windows[0].full
    assert full_reason(windows) == "Claude five_hour 10% (reserve 10%)"


def test_an_account_inside_its_reserve_is_paused_until_its_reset() -> None:
    usage = _claude(five_hour=0.95, seven_day=0.2)
    assert paused_until(usage, DEFAULTS, RESET - timedelta(hours=1)) == RESET + RESET_MARGIN
    assert paused_until(usage, DEFAULTS, RESET + RESET_MARGIN) is None  # reset: no longer full
    assert paused_until(_claude(five_hour=0.5), DEFAULTS, RESET - timedelta(hours=1)) is None


def test_a_task_under_a_parent_not_ready_waits_for_it() -> None:
    gated = ReadyTask(project="a", task_key="gh:acme/app#21", task_id="21", hold=Hold.PARENT, gated_by="gh:acme/app#20")
    [planned] = queue(_ready([gated]))[1]
    assert planned.hold == Hold.PARENT
    assert planned.detail == "waits for the ancestor gh:acme/app#20 to be marked ready"
