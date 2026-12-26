"""`queue`: priority then id per project, fewest active runs first, within the pools' caps."""

from datetime import UTC, datetime, timedelta

from fact.core.capacity import RunnerSeen
from fact.core.pool_pause import PoolPause
from fact.core.scheduler import Hold, PoolLoad, ProjectLoad, ReadyTask, ReadyTasks, SlotRequest
from fact.core.start_queue import queue
from fact.core.types import Priority


def _task(task_id: str, project: str = "a", priority: Priority = "medium") -> ReadyTask:
    return ReadyTask(
        project=project,
        task_key=f"gh:acme/{project}#{task_id}",
        task_id=task_id,
        priority=priority,
    )


SEEN = datetime(2026, 11, 30, tzinfo=UTC)
RUNNER = RunnerSeen(machine_id="m", slots=10, free=10, last_seen=SEEN)  # more free slots than any cap here


def _ready(tasks: list[ReadyTask], requests: tuple[SlotRequest, ...] = (), **projects: tuple[int, int]) -> ReadyTasks:
    """Each project `(slots held, cap)` on a pool of its own, named after it, its runs holding a slot each."""
    loads = [ProjectLoad(project=p, active=a) for p, (a, _) in projects.items()]
    pools = [
        PoolLoad(pool=p, project=p, pool_type="local", max_concurrent_runs=m, active=a, slots=a, runners=[RUNNER])
        for p, (a, m) in projects.items()
    ]
    return ReadyTasks(tasks=tasks, projects=loads, pools=pools, requests=list(requests))


def plan_starts(ready: ReadyTasks) -> list[ReadyTask]:
    """Return what `queue` lets start now."""
    return [p.task for p in queue(ready)[1] if p.hold is None]


def _ids(chosen: list[ReadyTask]) -> list[str]:
    return [t.task_id for t in chosen]


def test_orders_issues_by_number_then_internal_tasks_by_name() -> None:
    issues = [_task(n) for n in ("12", "9", "100")]
    internal = [ReadyTask(project="a", task_key=f"fact:a/{n}", task_id=n) for n in ("nightly", "audit")]
    assert _ids(plan_starts(_ready([*internal, *issues], a=(0, 10)))) == ["9", "12", "100", "audit", "nightly"]


def test_priority_orders_before_id() -> None:
    tasks = [_task("1", priority="low"), _task("2"), _task("39", priority="urgent")]
    assert _ids(plan_starts(_ready(tasks, a=(0, 10)))) == ["39", "2", "1"]


def test_a_due_scheduled_task_goes_first_among_its_priority_alone() -> None:
    due = ReadyTask(project="a", task_key="fact:a/nightly", task_id="nightly", priority="high", due=True)
    tasks = [due, _task("1", priority="high"), _task("2"), _task("39", priority="urgent")]
    assert _ids(plan_starts(_ready(tasks, a=(0, 10)))) == ["39", "nightly", "1", "2"]


def test_pool_cap_counts_runs_holding_a_slot() -> None:
    tasks = [_task("1"), _task("2"), _task("3")]
    assert _ids(plan_starts(_ready(tasks, a=(0, 2)))) == ["1", "2"]
    assert _ids(plan_starts(_ready(tasks, a=(1, 2)))) == ["1"]
    assert plan_starts(_ready(tasks, a=(2, 2))) == []


def test_a_full_pool_leaves_other_projects_free() -> None:
    tasks = [_task("1", project="a"), _task("2", project="a"), _task("3", project="b")]
    chosen = plan_starts(_ready(tasks, a=(1, 2), b=(0, 2)))
    assert [(t.project, t.task_id) for t in chosen] == [("b", "3"), ("a", "1")]  # fewest active runs first


def _pool(name: str, priority: int = 0, **extra: object) -> PoolLoad:
    """Return a pool of project `a` with a runner connected and free, capped at 2."""
    fields = {"pool_type": "local", "max_concurrent_runs": 2, "runners": [RUNNER], **extra}
    return PoolLoad(pool=f"a/{name}", project="a", priority=priority, **fields)


def _on(*pools: PoolLoad, tasks: int = 4) -> list[tuple[Hold | None, str | None]]:
    ready = ReadyTasks(
        tasks=[_task(str(n)) for n in range(1, tasks + 1)],
        projects=[ProjectLoad(project="a", active=0)],
        pools=list(pools),
    )
    return [(p.hold, p.pool) for p in queue(ready)[1]]


def test_the_highest_priority_pool_fills_before_a_lower_one_starts_anything() -> None:
    got = _on(_pool("mine", 0, max_concurrent_runs=1), _pool("friend", 10))
    assert got == [(None, "a/friend"), (None, "a/friend"), (None, "a/mine"), (Hold.CAP, None)]


def test_equal_pools_take_turns_the_emptier_then_the_one_given_a_run_longest_ago_first() -> None:
    late, early = _pool("p1", granted_at=SEEN + timedelta(hours=1)), _pool("p2", granted_at=SEEN)
    assert [pool for _, pool in _on(late, early)] == ["a/p2", "a/p1", "a/p2", "a/p1"]
    assert [pool for _, pool in _on(_pool("p1", slots=1), _pool("p2"), tasks=2)] == ["a/p2", "a/p1"]


def test_a_task_no_pool_takes_says_why_for_each_and_is_paused_only_when_all_are() -> None:
    pause = PoolPause(pool="a/friend", paused_until=None, reason="holiday", set_by="person ada", set_at=SEEN)
    ready = ReadyTasks(tasks=[_task("1")], pools=[_pool("friend", 10, pause=pause), _pool("mine", runners=[])])
    [planned] = queue(ready)[1]
    assert (planned.hold, planned.pool) == (Hold.RUNNERS, None)
    assert planned.detail == f"{pause.detail()}; no runner of pool a/mine is connected"
    assert _on(_pool("friend", 10, pause=pause), tasks=1) == [(Hold.POOL_PAUSED, None)]


def test_runs_asking_for_a_slot_take_the_free_slots_first_oldest_first() -> None:
    asked = datetime(2026, 11, 30, tzinfo=UTC)
    newer = SlotRequest(run_id="r2", project="a", task_key="gh:acme/a#102", asked_at=asked + timedelta(minutes=1))
    older = SlotRequest(run_id="r1", project="a", task_key="gh:acme/a#101", asked_at=asked)
    # three runs hold nothing (waiting), one holds a slot of three: two are free
    requests, tasks, _ = queue(_ready([_task("1")], (newer, older), a=(1, 3)))
    assert [(r.request.run_id, r.hold) for r in requests] == [("r1", None), ("r2", None)]
    assert [t.hold for t in tasks] == [Hold.CAP]
    requests, _, _ = queue(_ready([], (newer, older), a=(2, 3)))
    assert [(r.request.run_id, r.hold) for r in requests] == [("r1", None), ("r2", Hold.CAP)]


def test_new_tasks_start_only_within_the_free_slots_the_runners_advertise() -> None:
    tasks = [_task("1"), _task("2"), _task("3")]
    ready = _ready(tasks, a=(0, 3))
    one_free = RunnerSeen(machine_id="m", slots=2, free=1, last_seen=SEEN)
    pools = [ready.pools[0].model_copy(update={"runners": [one_free]})]
    _, planned, _ = queue(ready.model_copy(update={"pools": pools}))
    assert [p.hold for p in planned] == [None, Hold.RUNNERS, Hold.RUNNERS]
    assert planned[1].detail == "the runners of pool a have no free slot"


def test_a_pool_without_runners_starts_nothing() -> None:
    ready = _ready([_task("1")], a=(0, 3))
    alone = ready.model_copy(update={"pools": [ready.pools[0].model_copy(update={"runners": []})]})
    assert [(p.hold, p.detail) for p in queue(alone)[1]] == [(Hold.RUNNERS, "no runner of pool a is connected")]


def test_a_paused_pool_starts_no_task_but_grants_a_run_a_person_started_while_it_was_paused() -> None:
    pause = PoolPause(
        pool="a", paused_until=SEEN + timedelta(hours=1), reason="five_hour 91%", set_by="runner m", set_at=SEEN
    )
    asking = SlotRequest(run_id="r1", project="a", task_key="gh:acme/a#9", asked_at=SEEN + timedelta(minutes=2))
    by_person = asking.model_copy(update={"run_id": "r2", "by_person": True})
    ready = _ready([_task("1")], (asking, by_person), a=(0, 3))
    paused = ready.model_copy(update={"pools": [ready.pools[0].model_copy(update={"pause": pause})]})

    requests, tasks, _ = queue(paused)

    assert [(r.request.run_id, r.hold) for r in requests] == [("r1", Hold.POOL_PAUSED), ("r2", None)]
    assert [(t.hold, t.detail) for t in tasks] == [(Hold.POOL_PAUSED, pause.detail())]


def test_unknown_project_gets_nothing() -> None:
    assert plan_starts(_ready([_task("1", project="gone")], a=(0, 2))) == []
