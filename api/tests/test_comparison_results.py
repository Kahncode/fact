"""What a comparison's numbers are read from (`fact.api.comparison_results`): successful runs, each task on its own."""

import pytest
from fact.api.comparison_results import MeasuredRun, results

BIG, SMALL = "big", "small"
ARMS = ("cheap", "default")


def _run(task: str, arm: str, cost: float | None, *, succeeded: bool = True, score: float = 0.5) -> MeasuredRun:
    seconds = 60 * (cost or 0)
    return MeasuredRun(
        task, arm, ended=True, succeeded=succeeded, cost_usd=cost, machine_seconds=seconds, scores={"q": score}
    )


def test_each_task_is_compared_with_itself_then_the_changes_are_combined() -> None:
    runs = [
        _run(BIG, "default", 100, score=0.5),
        _run(BIG, "cheap", 50, score=0.7),  # half
        _run(SMALL, "default", 1, score=0.5),
        _run(SMALL, "cheap", 2, score=0.4),  # twice
    ]

    cheap, default = results(runs, ARMS, "default", (BIG, SMALL), ["q"])

    assert cheap.cost_usd is not None
    assert cheap.cost_usd.change == pytest.approx(0)  # they cancel out: the large task hides nothing
    assert (cheap.cost_usd.value, cheap.cost_usd.tasks) == (26, 2)
    assert cheap.scores["q"].change == pytest.approx(0.05)
    assert default.cost_usd is not None
    assert default.cost_usd.change is None


def test_a_run_that_failed_counts_against_its_variant_and_measures_nothing() -> None:
    runs = [_run(BIG, "default", 10), _run(BIG, "cheap", 8), _run(BIG, "cheap", 1, succeeded=False)]
    gave_up = [_run(BIG, "default", 10), _run(BIG, "cheap", 1, succeeded=False)]

    half, _ = results(runs, ARMS, "default", (BIG,), ["q"])
    none, _ = results(gave_up, ARMS, "default", (BIG,), ["q"])

    assert half.cost_usd is not None
    assert (half.ended, half.succeeded, half.cost_usd.value) == (2, 1, 8)
    assert (none.ended, none.succeeded) == (1, 0)
    assert (none.cost_usd, none.machine_seconds, none.scores) == (None, None, {})


def test_a_change_is_clear_only_once_the_runs_tell_the_arms_apart() -> None:
    def clear(cheap: list[float], default: list[float]) -> bool:
        runs = [_run(BIG, "cheap", cost) for cost in cheap] + [_run(BIG, "default", cost) for cost in default]
        found = results(runs, ARMS, "default", (BIG,), [])[0].cost_usd
        assert found is not None
        return found.clear

    assert clear([5, 5.2, 5.4], [10, 10.2, 10.4])
    assert not clear([8, 10, 12.5], [9, 10.4, 12])  # they overlap
    assert not clear([5], [10])  # one run each is luck


@pytest.mark.parametrize(
    ("cheap", "clear"),
    [
        ((9, 11, 8, 12, 9), False),  # up and down: chance
        ((9, 9, 8, 9, 11), False),  # four of five down
        ((5, 6, 5, 7, 6), True),  # down on every task
    ],
)
def test_one_run_each_on_many_tasks_is_clear_only_when_they_agree(cheap: tuple[float, ...], clear: bool) -> None:  # noqa: FBT001
    tasks = [f"task-{n}" for n in range(len(cheap))]
    runs = [_run(task, "cheap", cost) for task, cost in zip(tasks, cheap, strict=True)]
    runs += [_run(task, "default", 10) for task in tasks]

    found = results(runs, ARMS, "default", tasks, [])[0].cost_usd

    assert found is not None
    assert found.clear is clear


def test_an_unknown_cost_is_no_cost() -> None:
    cheap, _ = results([_run(BIG, "default", 10), _run(BIG, "cheap", None)], ARMS, "default", (BIG,), [])

    assert cheap.cost_usd is None
