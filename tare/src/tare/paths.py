"""Path patterns (gitignore syntax) and the compact listing of a set of paths."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import PurePosixPath

import pathspec


def spec(patterns: Iterable[str]) -> pathspec.PathSpec:
    """A matcher for gitignore-style patterns (`vendor/`, `**/fixtures/**`, `*.min.js`)."""
    return pathspec.PathSpec.from_lines("gitignore", patterns)


def parents(path: str) -> list[str]:
    """`a/b/c.py` -> `["a", "a/b"]`."""
    parts = PurePosixPath(path).parts[:-1]
    return ["/".join(parts[: index + 1]) for index in range(len(parts))]


def collapse(selected: Iterable[str], every: Iterable[str]) -> list[str]:
    """
    List `selected` compactly: a folder (`name/`) stands for all its files when every file under it is selected.

    `every` is all the tree's files, so a folder holding anything unselected is never listed whole.
    """
    chosen = set(selected)
    mixed: set[str] = set()
    for path in every:
        if path not in chosen:
            mixed.update(parents(path))
    listed: set[str] = set()
    for path in chosen:
        whole = next((folder for folder in parents(path) if folder not in mixed), None)
        listed.add(f"{whole}/" if whole else path)
    return sorted(listed)
