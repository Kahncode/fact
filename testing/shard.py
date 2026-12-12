"""
Run one shard of the suite: `pytest --shard K/N` runs the K-th of N parts (1-based), so CI splits it over N jobs.

A shard holds whole test files, so a module's shared setup (a Temporal server, an S3 server) starts in one job only.
The files are spread by their time in `durations.json` (seconds per file, from `pytest --store-durations`): longest
first, each to the shard with the least so far. A file missing from it counts its tests at the known files' average
time per test. The split reads only the collected files and that table, never their order, so every shard (and every
xdist worker in it) computes the same one, whatever the pytest-randomly seed: each test runs in exactly one shard.

`pytest --store-durations` writes the run's files into `durations.json`, each file's setup, call and teardown time
summed, keeping the other files' entries while their file exists. Refresh it from a full run when the shards' times
drift apart; a stale table still runs every test once.
"""

import json
import re
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

import pytest

DURATIONS = Path(__file__).with_name("durations.json")
ROOT = DURATIONS.parent.parent  # the test ids' root


def parse_shard(value: str) -> tuple[int, int]:
    """Return `K/N` as (K, N), for the 1-based K-th of N shards."""
    found = re.fullmatch(r"(\d+)/(\d+)", value)
    if found is None or not 1 <= int(found[1]) <= int(found[2]):
        message = f"--shard takes K/N with 1 <= K <= N, not {value!r}"
        raise pytest.UsageError(message)
    return int(found[1]), int(found[2])


def split(tests: dict[str, int], durations: dict[str, float], shards: int) -> list[set[str]]:
    """
    Return `tests`' files (file: its number of tests) in `shards` sets of about equal time.

    A file's time is its `durations` entry, else its tests at the known files' average time per test (1 s when no file
    is known).
    """
    known = [file for file in tests if file in durations]
    known_tests = sum(tests[file] for file in known)
    per_test = sum(durations[file] for file in known) / known_tests if known_tests else 1.0
    weight = {file: durations.get(file, count * per_test) for file, count in tests.items()}
    parts: list[set[str]] = [set() for _ in range(shards)]
    loads = [0.0] * shards
    for file in sorted(tests, key=lambda file: (-weight[file], file)):
        lightest = loads.index(min(loads))
        parts[lightest].add(file)
        loads[lightest] += weight[file]
    return parts


def _file(nodeid: str) -> str:
    return nodeid.split("::", 1)[0]


def load_durations() -> dict[str, float]:
    return json.loads(DURATIONS.read_text(encoding="utf-8")) if DURATIONS.is_file() else {}


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("shard")
    group.addoption("--shard", metavar="K/N", help="run only the K-th of N shards (whole test files, 1-based)")
    group.addoption("--store-durations", action="store_true", help=f"write each test file's time to {DURATIONS}")


def pytest_configure(config: pytest.Config) -> None:
    value = config.getoption("shard")
    if value:
        parse_shard(value)  # a malformed value fails before collection
    if config.getoption("store_durations") and not hasattr(config, "workerinput"):  # the xdist controller only
        config.pluginmanager.register(DurationRecorder(), "shard-durations")


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    value = config.getoption("shard")
    if not value:
        return
    shard, shards = parse_shard(value)
    tests: dict[str, int] = defaultdict(int)
    for item in items:
        tests[_file(item.nodeid)] += 1
    mine = split(tests, load_durations(), shards)[shard - 1]
    deselected = [item for item in items if _file(item.nodeid) not in mine]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = [item for item in items if _file(item.nodeid) in mine]


class DurationRecorder:
    """Sums each test file's time over the run (the controller receives every worker's reports) and writes it."""

    def __init__(self) -> None:
        self.seconds: dict[str, float] = defaultdict(float)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        self.seconds[_file(report.nodeid)] += report.duration

    def pytest_sessionfinish(self) -> None:
        write_durations(self.seconds.items())


def write_durations(seconds: Iterable[tuple[str, float]]) -> None:
    table = {file: value for file, value in load_durations().items() if (ROOT / file).is_file()}
    table.update((file, round(value, 1)) for file, value in seconds)
    table = dict(sorted(table.items()))
    DURATIONS.write_text(json.dumps(table, indent=2) + "\n", encoding="utf-8")
