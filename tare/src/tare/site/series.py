"""
The page's data: each stored day reduced to the numbers its charts draw, so the page loads one small file.

A metric a day's record does not hold (an older schema, a language without the plugin that measures it) is None, and
the page leaves a gap rather than drawing a zero.
"""

from __future__ import annotations

from typing import Any

from tare.plugins.import_graph import child_of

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


def _measured_graphs(record: dict[str, Any]) -> list[tuple[str, str, str, dict[str, Any]]]:
    """Each module graph a day measured: its key (`python:<package>`, `typescript:<project>`), label and language."""
    plugins = record.get("plugins", {})
    found = []
    python = (plugins.get("python") or {}).get("import_graph") or {}
    for name, graph in sorted(python.get("packages", {}).items()):
        found.append((f"python:{name}", name, "python", graph))
    for project, measured in sorted(((plugins.get("typescript") or {}).get("projects") or {}).items()):
        label = f"{'root' if project == '.' else project} (TypeScript)"
        found.append((f"typescript:{project}", label, "typescript", measured.get("import_graph") or {}))
    return [entry for entry in found if isinstance(entry[3].get("edges"), int)]


def _dependencies(record: dict[str, Any]) -> dict[str, Any]:
    """Per package and project, the counts charted over time."""
    return {
        key: {
            "label": label,
            "modules": graph.get("modules"),
            "edges": graph["edges"],
            "cycle_breakers": len(graph.get("cycle_breakers", ())),
            "fan_in": (graph.get("fan_in") or {}).get("max"),
            "fan_out": (graph.get("fan_out") or {}).get("max"),
        }
        for key, label, _, graph in _measured_graphs(record)
    }


def _drawn(language: str, graph: dict[str, Any]) -> dict[str, Any]:
    """
    The graph the page draws: a Python package's children (each squashed with its descendants, where grimp nominates
    the cycle breakers), a TypeScript project's files; each link with its number of imports and whether a cycle
    breaker is among them.
    """
    package = graph.get("package")

    def node(module: str) -> str:
        return child_of(package, module) if language == "python" and package else module

    links: dict[tuple[str, str], int] = {}
    members: dict[str, set[str]] = {}
    for importer, imported_modules in graph.get("imports", {}).items():
        members.setdefault(node(importer), set()).add(importer)
        for imported in imported_modules:
            members.setdefault(node(imported), set()).add(imported)
            pair = (node(importer), node(imported))
            if pair[0] != pair[1]:
                links[pair] = links.get(pair, 0) + 1
    breakers = {(node(importer), node(imported)) for importer, imported in graph.get("cycle_breakers", ())}
    return {
        "nodes": [
            {"id": name, "modules": len(modules), "label": _short(language, package, name)}
            for name, modules in sorted(members.items())
        ],
        "links": [
            {"source": source, "target": target, "imports": count, "breaker": (source, target) in breakers}
            for (source, target), count in sorted(links.items())
        ],
    }


def _short(language: str, package: str | None, name: str) -> str:
    if language == "python":
        return "__init__" if name == package else name.rsplit(".", 1)[-1]
    return name.rsplit("/", 1)[-1]


def graphs(record: dict[str, Any]) -> list[dict[str, Any]]:
    """The module graphs of one day (the last stored), as the page draws them, with their cycle breakers."""
    return [
        {
            "key": key,
            "label": label,
            "language": language,
            "modules": graph.get("modules"),
            "edges": graph["edges"],
            "cycle_breakers": graph.get("cycle_breakers", []),
            "cycles": [len(group) for group in graph.get("cycles", [])],
            **_drawn(language, graph),
        }
        for key, label, language, graph in _measured_graphs(record)
    ]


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
        "dependencies": _dependencies(record),
        "layout": _layout(record.get("layout", {})),
    }
