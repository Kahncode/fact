"""
Rework: what became of the lines a day's commits added, 14 and 30 days later.

Each line a day's commit added (as `git blame -w -M -C` attributes it at that commit, so code the commit only moved
keeps its older author) is looked for at the window's end, the branch's last commit of the day `window` days later:

- **survived**: still blamed on the commit, in the file it was added to;
- **moved**: still blamed on the commit, in another file (moved unchanged: refactoring, not rework);
- **reworked**: no longer blamed on it (changed or deleted).

Generated, docs and excluded files count no lines. Repository level only: no split by author.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from tare.config import Config
from tare.detect import ROOT_MODULE
from tare.generated import LOCKFILES
from tare.gitutil import git
from tare.paths import spec

WINDOWS = (14, 30)
OUTCOMES = ("survived", "moved", "reworked")
BLAME = ("blame", "-w", "-M", "-C", "--line-porcelain")
HEX = frozenset("0123456789abcdef")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


@dataclass
class Counts:
    added: int = 0
    survived: int = 0
    moved: int = 0
    reworked: int = 0

    def add(self, other: Counts) -> None:
        for name in ("added", *OUTCOMES):
            setattr(self, name, getattr(self, name) + getattr(other, name))

    def as_dict(self) -> dict[str, int]:
        return {"added": self.added, "survived": self.survived, "moved": self.moved, "reworked": self.reworked}


def day_commits(repo: Path, ref: str, day: date) -> list[str]:
    """The commits reachable from `ref` committed on `day` (UTC), merges left out, as the day's git stats count."""
    start = f"{day.isoformat()}T00:00:00Z"
    end = f"{(day + timedelta(days=1)).isoformat()}T00:00:00Z"
    return git(repo, "log", ref, "--no-merges", "--format=%H", f"--since={start}", f"--until={end}").split()


def _blame(repo: Path, sha: str, path: str) -> Iterable[tuple[str, str]]:
    """Each line of `path` at `sha`: the commit it is blamed on and the file it had in that commit."""
    output = git(repo, *BLAME, sha, "--", path)
    commit = origin = ""
    for line in output.splitlines():
        if line.startswith("\t"):
            yield commit, origin
            continue
        head, _, rest = line.partition(" ")
        if _is_sha(head):
            commit, origin = head, path
        elif head == "filename":
            origin = rest


def _is_sha(word: str) -> bool:
    """Whether a porcelain line opens with a commit (a line's first header) rather than a header name."""
    return len(word) == 40 and all(char in HEX for char in word)  # noqa: PLR2004 (a SHA-1)


def _text_files(repo: Path, old: str, new: str) -> list[str]:
    """The text files `new` changes from `old` and still holds, with lines added; binary files left out."""
    output = git(repo, "diff", "--numstat", "--no-renames", old, new)
    found = []
    for line in output.splitlines():
        plus, _, path = line.split("\t", 2)
        if plus.isdigit() and int(plus) > 0:
            found.append(path)
    return found


def _changed(repo: Path, old: str, new: str) -> list[str]:
    output = git(repo, "diff", "--name-only", "--no-renames", "--diff-filter=AMT", old, new)
    return output.splitlines()


def _parent(repo: Path, sha: str) -> str:
    parents = git(repo, "rev-list", "--parents", "-n", "1", sha).split()[1:]
    return parents[0] if parents else EMPTY_TREE


class Counted:
    """Which paths count lines: neither excluded, generated nor docs (from the day's layout and the config)."""

    def __init__(self, layout: dict[str, Any], config: Config) -> None:
        skipped = [*config.exclude, *config.generated]
        skipped += layout.get("generated", {}).get("paths", [])
        skipped += layout.get("docs", {}).get("paths", [])
        self._skipped = spec(skipped)

    def __call__(self, path: str) -> bool:
        return Path(path).name not in LOCKFILES and not path.endswith(".md") and not self._skipped.match_file(path)


def module_finder(layout: dict[str, Any], config: Config):  # noqa: ANN201 (a function of a path)
    """The module of a path, as detection assigns it, from the modules of the day's layout."""
    regrouped = [(name, spec(patterns)) for name, patterns in config.modules.items()]
    folders = sorted(
        (name for name in layout.get("modules", {}) if name not in config.modules and name != ROOT_MODULE),
        key=len,
        reverse=True,
    )

    def module_of(path: str) -> str:
        for name, matcher in regrouped:
            if matcher.match_file(path):
                return name
        return next((name for name in folders if path.startswith(f"{name}/")), ROOT_MODULE)

    return module_of


def added_lines(repo: Path, sha: str, counted: Counted) -> dict[str, int]:
    """The lines `sha` added, per file, as blame attributes them at `sha`."""
    added: dict[str, int] = {}
    for path in _text_files(repo, _parent(repo, sha), sha):
        if not counted(path):
            continue
        own = sum(1 for commit, _ in _blame(repo, sha, path) if commit == sha)
        if own:
            added[path] = own
    return added


def collect(  # noqa: PLR0913 (what a window needs)
    repo: Path, ref: str, day: date, end: str, *, layout: dict[str, Any], config: Config
) -> dict[str, Any]:
    """
    The fate at commit `end` of the lines `day`'s commits added: the totals, per module, and per file the ones with
    rework (keyed by the file each line was added to).
    """
    counted = Counted(layout, config)
    commits = day_commits(repo, ref, day)
    added = {sha: added_lines(repo, sha, counted) for sha in commits}
    found: dict[str, dict[str, Counts]] = {sha: {} for sha in commits}
    paths: set[str] = set()
    for sha, files in added.items():
        if files:
            paths.update(path for path in _changed(repo, sha, end) if counted(path))
            paths.update(path for path in files if _exists(repo, end, path))
    for path in sorted(paths):
        for commit, origin in _blame(repo, end, path):
            if commit in found:
                counts = found[commit].setdefault(origin, Counts())
                if origin == path:
                    counts.survived += 1
                else:
                    counts.moved += 1
    module_of = module_finder(layout, config)
    total = Counts()
    modules: dict[str, Counts] = {}
    files: dict[str, Counts] = {}
    for sha, per_file in added.items():
        for path, lines in per_file.items():
            seen = found[sha].get(path, Counts())
            survived = min(seen.survived, lines)
            moved = min(seen.moved, lines - survived)
            counts = Counts(lines, survived, moved, lines - survived - moved)
            total.add(counts)
            modules.setdefault(module_of(path), Counts()).add(counts)
            files.setdefault(path, Counts()).add(counts)
    return {
        "end": end,
        **total.as_dict(),
        "modules": {name: counts.as_dict() for name, counts in sorted(modules.items())},
        "files": {path: counts.as_dict() for path, counts in sorted(files.items()) if counts.reworked},
    }


def _exists(repo: Path, sha: str, path: str) -> bool:
    return bool(git(repo, "ls-tree", "--name-only", sha, "--", path).strip())
