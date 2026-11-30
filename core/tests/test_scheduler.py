"""`plan`: priority, depth then id per project, fewest active runs first, within the pools' caps; `depths`."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fact.core.capacity import RunnerSeen
from fact.core.scheduler import Hold, PoolLoad, ProjectLoad, ReadyTask, ReadyTasks, SlotRequest, plan, queue
from fact.core.tasks.files import FileTaskSource
from fact.core.types import Priority


def _task(
    task_id: str, depth: int = 0, project: str = "a", priority: Priority = "medium", waiting_on: tuple[str, ...] = ()
) -> ReadyTask:
    return ReadyTask(
        project=project,
        task_key=f"task:{task_id}",
        task_id=task_id,
        depth=depth,
        priority=priority,
        effective_priority=priority,
        waiting_on=[f"task:{w}" for w in waiting_on],
    )


SEEN = datetime(2026, 11, 30, tzinfo=UTC)
RUNNER = RunnerSeen(machine_id="m", slots=10, free=10, last_seen=SEEN)  # more free slots than any cap here


def _ready(tasks: list[ReadyTask], requests: tuple[SlotRequest, ...] = (), **projects: tuple[int, int]) -> ReadyTasks:
    """Each project `(slots held, cap)` on a pool of its own, named after it, its runs holding a slot each."""
    loads = [ProjectLoad(project=p, pool=p, active=a) for p, (a, _) in projects.items()]
    pools = [
        PoolLoad(pool=p, kind="local", max_concurrent_runs=m, active=a, slots=a, runners=[RUNNER])
        for p, (a, m) in projects.items()
    ]
    return ReadyTasks(tasks=tasks, projects=loads, pools=pools, requests=list(requests))


def plan_starts(ready: ReadyTasks) -> list[ReadyTask]:
    """Return what `plan` lets start now."""
    return [p.task for p in plan(ready) if p.hold is None]


def _ids(chosen: list[ReadyTask]) -> list[str]:
    return [t.task_id for t in chosen]


def test_orders_by_depth_then_id() -> None:
    tasks = [_task("M2-10"), _task("M1-03", depth=1), _task("M2-02"), _task("M10-01"), _task("odd")]
    assert _ids(plan_starts(_ready(tasks, a=(0, 10)))) == ["M2-02", "M2-10", "M10-01", "odd", "M1-03"]


def test_orders_issues_by_number() -> None:
    issues = [ReadyTask(project="a", task_key=f"gh:acme/app#{n}", task_id=n) for n in ("12", "9", "100")]
    assert _ids(plan_starts(_ready(issues, a=(0, 10)))) == ["9", "12", "100"]


def test_priority_orders_before_depth_and_id() -> None:
    tasks = [_task("M1-01", priority="low"), _task("M1-02"), _task("M3-09", depth=2, priority="urgent")]
    assert _ids(plan_starts(_ready(tasks, a=(0, 10)))) == ["M3-09", "M1-02", "M1-01"]


def test_pool_cap_counts_runs_holding_a_slot() -> None:
    tasks = [_task("M1-01"), _task("M1-02"), _task("M1-03")]
    assert _ids(plan_starts(_ready(tasks, a=(0, 2)))) == ["M1-01", "M1-02"]
    assert _ids(plan_starts(_ready(tasks, a=(1, 2)))) == ["M1-01"]
    assert plan_starts(_ready(tasks, a=(2, 2))) == []


def test_a_full_pool_leaves_other_projects_free() -> None:
    tasks = [_task("M1-01", project="a"), _task("M1-02", project="a"), _task("M1-03", project="b")]
    chosen = plan_starts(_ready(tasks, a=(1, 2), b=(0, 2)))
    assert [(t.project, t.task_id) for t in chosen] == [("b", "M1-03"), ("a", "M1-01")]  # fewest active runs first


def test_projects_on_one_pool_share_its_cap_fewest_active_first() -> None:
    tasks = [_task(f"M1-0{n}", project=p) for p in ("a", "b") for n in (1, 2, 3)]
    loads = [ProjectLoad(project="a", pool="p", active=1), ProjectLoad(project="b", pool="p", active=0)]
    pools = [PoolLoad(pool="p", kind="local", max_concurrent_runs=4, active=1, slots=1, runners=[RUNNER])]
    planned = plan(ReadyTasks(tasks=tasks, projects=loads, pools=pools))
    # b (0 active) first, then a and b tied at 1 (by name), then the pool's cap of 4 holds the rest
    assert [(p.task.project, p.task.task_id) for p in planned if p.hold is None] == [
        ("b", "M1-01"),
        ("a", "M1-01"),
        ("b", "M1-02"),
    ]
    assert {p.detail for p in planned if p.hold == "cap"} == {"runner pool p max_concurrent_runs 4 reached"}


def test_runs_asking_for_a_slot_take_the_free_slots_first_oldest_first() -> None:
    asked = datetime(2026, 11, 30, tzinfo=UTC)
    newer = SlotRequest(run_id="r2", project="a", task_key="task:M0-02", asked_at=asked + timedelta(minutes=1))
    older = SlotRequest(run_id="r1", project="a", task_key="task:M0-01", asked_at=asked)
    # three runs hold nothing (waiting), one holds a slot of three: two are free
    requests, tasks = queue(_ready([_task("M1-01")], (newer, older), a=(1, 3)))
    assert [(r.request.run_id, r.hold) for r in requests] == [("r1", None), ("r2", None)]
    assert [t.hold for t in tasks] == [Hold.CAP]
    requests, _ = queue(_ready([], (newer, older), a=(2, 3)))
    assert [(r.request.run_id, r.hold) for r in requests] == [("r1", None), ("r2", Hold.CAP)]


def test_new_tasks_start_only_within_the_free_slots_the_runners_advertise() -> None:
    tasks = [_task("M1-01"), _task("M1-02"), _task("M1-03")]
    ready = _ready(tasks, a=(0, 3))
    one_free = RunnerSeen(machine_id="m", slots=2, free=1, last_seen=SEEN)
    pools = [ready.pools[0].model_copy(update={"runners": [one_free]})]
    planned = plan(ready.model_copy(update={"pools": pools}))
    assert [p.hold for p in planned] == [None, Hold.RUNNERS, Hold.RUNNERS]
    assert planned[1].detail == "the free slots the runners of pool a advertise (1) are taken"


def test_a_pool_without_runners_or_with_every_runner_paused_starts_nothing() -> None:
    ready = _ready([_task("M1-01")], a=(0, 3))
    alone = ready.model_copy(update={"pools": [ready.pools[0].model_copy(update={"runners": []})]})
    assert [(p.hold, p.detail) for p in plan(alone)] == [(Hold.RUNNERS, "no runner of pool a is connected")]
    paused = RunnerSeen(machine_id="m", slots=2, free=0, last_seen=SEEN, paused_until=SEEN + timedelta(hours=1))
    waiting = ready.model_copy(update={"pools": [ready.pools[0].model_copy(update={"runners": [paused]})]})
    assert plan(waiting)[0].detail == "every runner of pool a is paused for its usage limit until 2026-11-30 01:00 UTC"


def test_unknown_project_gets_nothing() -> None:
    assert plan_starts(_ready([_task("M1-01", project="gone")], a=(0, 2))) == []


def _write(root: Path, rel: str, task_id: str, deps: list[str], status: str = "ready") -> None:
    path = root / "tasks" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    front = f"---\nid: {task_id}\ntitle: t\nstatus: {status}\ndepends_on: [{', '.join(deps)}]\n---\n"
    path.write_text(front, encoding="utf-8")


def test_depths(tmp_path: Path) -> None:
    _write(tmp_path, "M1/02-a.md", "M1-02", ["M1-01"])  # M1-01 finished: its file is gone
    _write(tmp_path, "M1/03-b.md", "M1-03", ["M1-02"], status="planned")
    _write(tmp_path, "M1/04-c.md", "M1-04", ["M1-03", "M1-02"])
    _write(tmp_path, "M1/05-x.md", "M1-05", ["M1-06"])  # a cycle is cut, not followed forever
    _write(tmp_path, "M1/06-y.md", "M1-06", ["M1-05"])
    depths = FileTaskSource(tmp_path).depths()
    assert {k: depths[k] for k in ("task:M1-02", "task:M1-03", "task:M1-04")} == {
        "task:M1-02": 0,
        "task:M1-03": 1,
        "task:M1-04": 2,
    }
    assert {depths["task:M1-05"], depths["task:M1-06"]} <= {0, 1}
