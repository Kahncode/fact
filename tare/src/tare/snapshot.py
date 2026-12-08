"""Measure one checked-out tree: the layout tare detects, every core collector and the plugins of its languages."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from tare import __version__, plugins
from tare.collectors import duplication, functions, gitstats, lines, markdown
from tare.config import Config
from tare.detect import detect

SCHEMA = 1


def measure_tree(tree: Path, config: Config) -> dict[str, Any]:
    """The metrics of a tree that do not depend on the day: its layout, sizes, complexity, duplication, plugins."""
    layout = detect(tree, config)
    active = plugins.active(layout)
    return {
        "layout": layout.as_dict(),
        "lines": lines.collect(layout),
        "functions": functions.collect(layout),
        "duplication": duplication.collect(layout),
        "markdown": markdown.collect(layout),
        "plugins": {plugin.name: plugin.collect(layout) for plugin in active},
    }


def snapshot(
    day: date, commit: dict[str, str], versions: dict[str, str], tree_metrics: dict[str, Any], git_stats: dict[str, Any]
) -> dict[str, Any]:
    """One day's record: the commit measured, tare's and every tool's version, the tree's metrics and the day's git."""
    return {
        "schema": SCHEMA,
        "date": day.isoformat(),
        "commit": commit,
        "tare": __version__,
        "tools": versions,
        **tree_metrics,
        "git": git_stats,
    }


def day_git(repo: Path, ref: str, day: date, config: Config) -> dict[str, Any]:
    return gitstats.collect(repo, ref, day, config.exclude)
