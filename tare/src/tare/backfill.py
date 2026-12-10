"""
Fill the store: measure every missing day, from the first commit (or `since`) to today.

Then every stored day whose rework windows (14 and 30 days) have matured since gets them: a window is written once its
last day is whole (before today, and not after `until`), so the daily run fills those that matured since the last.

A day's record is the last commit of that UTC day on the branch's first-parent history, or the last one before it on
a day without commits. Each commit is checked out in a temporary worktree; a day whose commit is the previous day's
reuses its metrics. Each day is written as it is measured, so a stopped run resumes where it stopped, and a stored day
is never measured again unless asked (`force`).
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from tare import __version__, store, tools
from tare.collectors import rework
from tare.config import Config
from tare.gitutil import git
from tare.snapshot import day_git, measure_tree, snapshot
from tare.worktree import Worktree, worktree

TREE_KEYS = ("layout", "lines", "functions", "duplication", "markdown", "plugins")


@dataclass
class Result:
    measured: list[date] = field(default_factory=list)
    reused: list[date] = field(default_factory=list)
    rework: list[tuple[date, int]] = field(default_factory=list)


def today() -> date:
    return datetime.now(UTC).date()


def first_day(repo: Path, ref: str) -> date:
    roots = git(repo, "rev-list", "--max-parents=0", ref).split()
    stamps = [int(git(repo, "show", "-s", "--format=%ct", root).strip()) for root in roots]
    return datetime.fromtimestamp(min(stamps), UTC).date()


def commit_of(repo: Path, ref: str, day: date) -> dict[str, str] | None:
    """The last first-parent commit of `ref` committed before the end of `day` (UTC), or None."""
    end = f"{(day + timedelta(days=1)).isoformat()}T00:00:00Z"
    line = git(repo, "log", "-1", "--first-parent", f"--before={end}", "--format=%H %cI", ref).strip()
    if not line:
        return None
    sha, when = line.split(" ", 1)
    return {"sha": sha, "date": when}


def _stored_tree(data: Path, day: date, sha: str, config: Config) -> dict[str, Any] | None:
    """A stored day's tree metrics, when they hold for `sha`: same commit, tare version and config."""
    record = store.read(data, day)
    if not record or record.get("commit", {}).get("sha") != sha or record.get("tare") != __version__:
        return None
    if record.get("layout", {}).get("config") != config.as_dict():
        return None
    return {key: record[key] for key in TREE_KEYS if key in record}


@dataclass
class Backfill:
    repo: Path
    data: Path
    ref: str
    config: Config
    versions: dict[str, str]
    measure: Callable[[Path, Config], dict[str, Any]] = measure_tree
    report: Callable[[date, str], None] = lambda _day, _what: None
    _previous: tuple[str, dict[str, Any]] | None = None

    def tree_metrics(self, tree: Callable[[], Worktree], day: date, sha: str) -> tuple[dict[str, Any], bool]:
        """The tree's metrics at `sha`, and whether they were reused from the day before."""
        if self._previous is None:
            stored = _stored_tree(self.data, day - timedelta(days=1), sha, self.config)
            if stored is not None:
                self._previous = (sha, stored)
        if self._previous is not None and self._previous[0] == sha:
            return self._previous[1], True
        metrics = self.measure(tree().checkout(sha), self.config)
        self._previous = (sha, metrics)
        return metrics, False

    def run(self, days: list[date], result: Result) -> None:
        with ExitStack() as stack:
            opened: list[Worktree] = []

            def tree() -> Worktree:
                """The worktree, added at the first day that needs measuring and removed at the end."""
                if not opened:
                    opened.append(stack.enter_context(worktree(self.repo, self.ref)))
                return opened[0]

            for day in days:
                commit = commit_of(self.repo, self.ref, day)
                if commit is None:
                    continue
                metrics, reused = self.tree_metrics(tree, day, commit["sha"])
                git_stats = day_git(self.repo, self.ref, day, self.config)
                store.write(self.data, day, snapshot(day, commit, self.versions, metrics, git_stats))
                (result.reused if reused else result.measured).append(day)
                self.report(day, "reused" if reused else "measured")


def collect(  # noqa: PLR0913 (the command's options)
    repo: Path,
    data: Path,
    config: Config,
    *,
    since: date | None = None,
    until: date | None = None,
    ref: str = "HEAD",
    force: bool = False,
    measure: Callable[[Path, Config], dict[str, Any]] = measure_tree,
    versions: Callable[[], dict[str, str]] = tools.versions,
    report: Callable[[date, str], None] = lambda _day, _what: None,
) -> Result:
    """Measure each day from `since` (else the first commit) to `until` (else today) that is not stored yet."""
    sha = git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()
    start = max(since, first_day(repo, sha)) if since else first_day(repo, sha)
    end = until or today()
    days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
    missing = [day for day in days if force or not store.has(data, day)]
    result = Result()
    if missing:
        Backfill(repo, data, sha, config, versions(), measure, report).run(missing, result)
    fill_rework(repo, data, sha, config, last_whole=min(end, today() - timedelta(days=1)), result=result, report=report)
    return result


def fill_rework(  # noqa: PLR0913 (what filling needs)
    repo: Path,
    data: Path,
    ref: str,
    config: Config,
    *,
    last_whole: date,
    result: Result,
    report: Callable[[date, str], None] = lambda _day, _what: None,
) -> None:
    """Write each stored day's rework windows that have matured by `last_whole` and are not stored yet."""
    for day in store.days(data):
        if day + timedelta(days=min(rework.WINDOWS)) > last_whole:
            break
        record = store.read(data, day)
        if record is None or "commit" not in record:
            continue
        windows = record.setdefault("rework", {})
        due = [w for w in rework.WINDOWS if str(w) not in windows and day + timedelta(days=w) <= last_whole]
        for window in due:
            end = commit_of(repo, ref, day + timedelta(days=window))
            if end is None:
                continue
            day_sha = record["commit"]["sha"]
            layout = record.get("layout", {})
            windows[str(window)] = rework.collect(repo, day_sha, day, end["sha"], layout=layout, config=config)
            result.rework.append((day, window))
            report(day, f"rework at {window} days")
        if due:
            store.write(data, day, record)
