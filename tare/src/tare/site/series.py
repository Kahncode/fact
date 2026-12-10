"""
The page's data: each stored day reduced to the numbers its charts draw, so the page loads one small file.

A metric a day's record does not hold (an older schema, a language without the plugin that measures it) is None, and
the page leaves a gap rather than drawing a zero.
"""

from __future__ import annotations

from typing import Any

SUMMARY = ("avg", "p95", "max")


def _ratio(part: float, whole: float, scale: float = 1, digits: int = 3) -> float | None:
    return round(scale * part / whole, digits) if whole else None


def _summary(found: dict[str, Any] | None) -> dict[str, Any] | None:
    if not found:
        return None
    return {name: found.get(name) for name in SUMMARY}


def _growth(lines: dict[str, Any]) -> dict[str, Any]:
    categories = lines.get("by_category", {})
    code = {name: categories.get(name, {}).get("code", 0) for name in ("app", "test", "docs", "generated")}
    return {
        **code,
        "test_ratio": _ratio(code["test"], code["app"]),
        "modules": {name: counts.get("code", 0) for name, counts in lines.get("by_module", {}).items()},
    }


def _slop(record: dict[str, Any]) -> dict[str, Any]:
    categories = record.get("lines", {}).get("by_category", {})
    measured = [categories.get(name, {}) for name in ("app", "test")]
    comment = sum(counts.get("comment", 0) for counts in measured)
    code = sum(counts.get("code", 0) for counts in measured)
    markdown = record.get("markdown", {})
    git = record.get("git", {})
    python = record.get("plugins", {}).get("python")
    return {
        "markdown_lines": markdown.get("lines"),
        "comment_share": _ratio(comment, comment + code, scale=100, digits=2),
        "agent_tokens": markdown.get("agent_instructions", {}).get("tokens"),
        "duplication": record.get("duplication", {}).get("percentage"),
        "duplicated_lines": record.get("duplication", {}).get("duplicated_lines"),
        "churn": git.get("added", 0) + git.get("removed", 0) if git else None,
        "net": git.get("net"),
        "commits": git.get("commits"),
        "suppressions": python.get("suppressions") if python else None,
    }


def _structure(record: dict[str, Any]) -> dict[str, Any]:
    functions = record.get("functions", {})
    python = record.get("plugins", {}).get("python") or {}
    file_size = record.get("lines", {}).get("file_size")
    return {
        "functions": functions.get("functions"),
        "cyclomatic": _summary(functions.get("cyclomatic")),
        "cognitive": _summary(python.get("cognitive_complexity")),
        "length": _summary(functions.get("length")),
        "file_size": _summary(file_size),
        "length_distribution": functions.get("length", {}).get("distribution"),
        "cyclomatic_distribution": functions.get("cyclomatic", {}).get("distribution"),
        "file_size_distribution": file_size.get("distribution") if file_size else None,
    }


def _layout(layout: dict[str, Any]) -> dict[str, Any]:
    return {
        "languages": {name: found.get("files", 0) for name, found in layout.get("languages", {}).items()},
        "modules": {name: found.get("files", 0) for name, found in layout.get("modules", {}).items()},
        "tests": layout.get("tests", {}).get("files"),
        "generated": layout.get("generated", {}).get("files"),
        "docs": layout.get("docs", {}).get("files"),
        "excluded": layout.get("excluded", {}).get("files"),
        "config": layout.get("config"),
    }


REWORK_COUNTS = ("added", "survived", "moved", "reworked")


def _rework(record: dict[str, Any]) -> dict[str, Any]:
    """Each matured window: its line counts, per module, and the reworked lines of each file that has some."""
    found = {}
    for window, fate in sorted(record.get("rework", {}).items(), key=lambda pair: int(pair[0])):
        found[window] = {
            **{name: fate.get(name, 0) for name in REWORK_COUNTS},
            "modules": {
                name: {key: counts.get(key, 0) for key in ("added", "reworked")}
                for name, counts in fate.get("modules", {}).items()
            },
            "files": {path: counts.get("reworked", 0) for path, counts in fate.get("files", {}).items()},
        }
    return found


def point(record: dict[str, Any]) -> dict[str, Any]:
    """One day of the series: its commit and versions, and the numbers of each section of the page."""
    return {
        "date": record["date"],
        "commit": record.get("commit", {}).get("sha"),
        "tare": record.get("tare"),
        "tools": record.get("tools", {}),
        "growth": _growth(record.get("lines", {})),
        "slop": _slop(record),
        "structure": _structure(record),
        "rework": _rework(record),
        "layout": _layout(record.get("layout", {})),
    }
