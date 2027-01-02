"""The suite's split over CI's shards: each test file in exactly one shard, the same split whatever the order."""

import pytest
import shard

TESTS = {f"pkg/tests/test_{n}.py": n % 7 + 1 for n in range(40)}
DURATIONS = {f"pkg/tests/test_{n}.py": float(n % 11 * 3) for n in range(0, 40, 2)}  # half the files unknown


@pytest.mark.parametrize("shards", [1, 2, 5])
def test_every_file_runs_in_exactly_one_shard_whatever_the_order(shards: int) -> None:
    parts = shard.split(TESTS, DURATIONS, shards)
    assert sorted(file for part in parts for file in part) == sorted(TESTS)
    reversed_tests = dict(reversed(TESTS.items()))
    assert shard.split(reversed_tests, DURATIONS, shards) == parts


def test_balances_by_time_and_counts_an_unknown_file_by_its_tests() -> None:
    tests = {"slow.py": 1, "a.py": 1, "b.py": 1, "new.py": 4}
    durations = {"slow.py": 60.0, "a.py": 10.0, "b.py": 10.0}  # 80 s over 3 tests: new.py counts 4 x 26.7 s
    assert shard.split(tests, durations, 2) == [{"new.py"}, {"slow.py", "a.py", "b.py"}]


@pytest.mark.parametrize("value", ["0/2", "3/2", "2", "a/b"])
def test_refuses_a_shard_outside_its_count(value: str) -> None:
    with pytest.raises(pytest.UsageError):
        shard.parse_shard(value)


def test_warns_of_a_shard_over_five_minutes_and_only_then() -> None:
    warning = shard.slow_shard_warning("2/3", 312.4)
    assert warning is not None
    assert warning.startswith("::warning title=Slow test shard::")
    assert "2/3" in warning
    assert "5 min 12 s" in warning
    assert "\n" not in warning  # GitHub reads one line
    assert shard.slow_shard_warning("2/3", 300) is None
