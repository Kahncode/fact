from datetime import date
from pathlib import Path
from typing import Any

import pytest
from repos import commit, init

from tare import store
from tare.backfill import collect
from tare.collectors import gitstats
from tare.config import Config, parse
from tare.gitutil import git

VERSIONS = {"scc": "1.0"}


class Measure:
    """Stands for the collectors: records each tree it is given, and what the tree holds."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, tree: Path, config: Config) -> dict[str, Any]:
        self.calls.append(git(tree, "rev-parse", "HEAD").strip())
        files = sorted(path.name for path in tree.iterdir() if path.name != ".git")
        return {"layout": {"config": config.as_dict()}, "lines": {"files": files}}


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, list[str]]:
    root = init(tmp_path / "repo")
    shas = [
        commit(root, "2026-01-01T08:00:00", {"a.py": "a = 1\n"}),
        commit(root, "2026-01-01T20:00:00", {"b.py": "b = 1\nb = 2\n"}),
        # 2026-01-02: no commit
        commit(root, "2026-01-03T09:00:00", {"vendor/c.py": "c = 1\n"}, removed=("a.py",)),
    ]
    return root, shas


def test_fills_every_day_from_the_first_commit_and_measures_nothing_twice(
    repo: tuple[Path, list[str]], tmp_path: Path
) -> None:
    root, shas = repo
    data = tmp_path / "data"
    measure = Measure()

    first = collect(root, data, Config(), until=date(2026, 1, 4), measure=measure, versions=lambda: VERSIONS)

    assert store.days(data) == [date(2026, 1, day) for day in (1, 2, 3, 4)]
    # each day's last commit, measured once: a day with no new commit reuses the day before
    assert measure.calls == [shas[1], shas[2]]
    assert first.measured == [date(2026, 1, 1), date(2026, 1, 3)]
    assert first.reused == [date(2026, 1, 2), date(2026, 1, 4)]
    day_one = store.read(data, date(2026, 1, 1))
    assert day_one["commit"]["sha"] == shas[1]
    assert day_one["lines"] == {"files": ["a.py", "b.py"]}
    assert store.read(data, date(2026, 1, 3))["lines"] == {"files": ["b.py", "vendor"]}
    assert day_one["tools"] == VERSIONS

    second = collect(root, data, Config(), until=date(2026, 1, 4), measure=measure, versions=lambda: VERSIONS)

    assert (second.measured, second.reused) == ([], [])
    assert measure.calls == [shas[1], shas[2]]
    assert git(root, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_resumes_at_a_missing_day_and_measures_again_when_asked(repo: tuple[Path, list[str]], tmp_path: Path) -> None:
    root, shas = repo
    data = tmp_path / "data"
    collect(root, data, Config(), until=date(2026, 1, 4), measure=Measure(), versions=lambda: VERSIONS)
    store.path_of(data, date(2026, 1, 3)).unlink()
    store.path_of(data, date(2026, 1, 4)).unlink()
    measure = Measure()

    resumed = collect(root, data, Config(), until=date(2026, 1, 4), measure=measure, versions=lambda: VERSIONS)

    assert resumed.measured == [date(2026, 1, 3)]
    assert resumed.reused == [date(2026, 1, 4)]
    forced = collect(
        root,
        data,
        Config(),
        since=date(2026, 1, 2),
        until=date(2026, 1, 2),
        force=True,
        measure=measure,
        versions=lambda: VERSIONS,
    )
    # the day before is stored with the same commit: its metrics hold
    assert forced.reused == [date(2026, 1, 2)]
    assert measure.calls == [shas[2]]


def test_since_starts_later(repo: tuple[Path, list[str]], tmp_path: Path) -> None:
    root, _ = repo
    data = tmp_path / "data"

    collect(
        root,
        data,
        Config(),
        since=date(2026, 1, 3),
        until=date(2026, 1, 3),
        measure=Measure(),
        versions=lambda: VERSIONS,
    )

    assert store.days(data) == [date(2026, 1, 3)]


def test_git_stats_count_the_days_commits_outside_excluded_paths(repo: tuple[Path, list[str]]) -> None:
    root, _ = repo

    assert gitstats.collect(root, "HEAD", date(2026, 1, 1)) == {
        "commits": 2,
        "added": 3,
        "removed": 0,
        "net": 3,
        "files_changed": 2,
        "largest_commit": 2,
    }
    assert gitstats.collect(root, "HEAD", date(2026, 1, 2))["commits"] == 0
    day_three = gitstats.collect(root, "HEAD", date(2026, 1, 3), parse({"exclude": ["vendor/"]}).exclude)
    assert (day_three["added"], day_three["removed"], day_three["net"]) == (0, 1, -1)
