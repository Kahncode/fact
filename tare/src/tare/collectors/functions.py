"""Function length and cyclomatic complexity with lizard, for every language it reads."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import lizard

from tare.detect import APP, TEST, Layout
from tare.stats import COMPLEXITY_BUCKETS, LENGTH_BUCKETS, summary


def _summarize(rows: list[tuple[int, int]]) -> dict[str, Any]:
    return {
        "functions": len(rows),
        "length": summary([length for length, _ in rows], LENGTH_BUCKETS),
        "cyclomatic": summary([ccn for _, ccn in rows], COMPLEXITY_BUCKETS),
    }


def collect(layout: Layout) -> dict[str, Any]:
    """
    Every function of the app and test files (generated ones left out): its length in lines and its cyclomatic
    complexity, summarized for all, per category and per language. One process, in order: lizard's pool is
    unordered, and a repository of 200k lines takes it about 2 s.
    """
    files = [path for path in layout.paths(APP, TEST) if lizard.get_reader_for(path)]
    rows: dict[str, list[tuple[int, int]]] = defaultdict(list)
    by_category: dict[str, list[tuple[int, int]]] = defaultdict(list)
    by_language: dict[str, list[tuple[int, int]]] = defaultdict(list)
    absolute = [str(layout.root / path) for path in files]
    for path, info in zip(files, lizard.analyze_files(absolute), strict=True):
        item = layout.files[path]
        for function in info.function_list:
            row = (function.length, function.cyclomatic_complexity)
            rows["all"].append(row)
            by_category[item.category].append(row)
            by_language[item.language or "other"].append(row)
    return {
        **_summarize(rows["all"]),
        "by_category": {name: _summarize(by_category[name]) for name in (APP, TEST)},
        "by_language": {name: _summarize(found) for name, found in sorted(by_language.items())},
    }
