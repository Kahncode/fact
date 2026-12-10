"""Duplicated code with jscpd: the share of duplicated lines and the duplicated blocks."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from tare import tools
from tare.detect import APP, TEST, Layout

# jscpd formats that are prose or data, not code: kept in `by_format`, left out of the totals.
NOT_CODE = {"markdown", "text", "json", "yaml", "toml", "ini", "xml", "markup", "mermaid", "go-module", "csv"}
LARGEST = 20


def _ignore(layout: Layout) -> list[str]:
    """Everything but app and test files: excluded, generated and docs files, as jscpd's globs."""
    counted = set(layout.paths(APP, TEST))
    return [*layout.excluded, *(path for path in layout.files if path not in counted)]


def _block(duplicate: dict[str, Any]) -> dict[str, Any]:
    first, second = duplicate["firstFile"], duplicate["secondFile"]
    return {
        "format": duplicate.get("format"),
        "lines": duplicate.get("lines", first["end"] - first["start"] + 1),
        "first": f"{first['name']}:{first['start']}-{first['end']}",
        "second": f"{second['name']}:{second['start']}-{second['end']}",
    }


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    formats = report["statistics"]["formats"]
    code = {name: stats for name, stats in formats.items() if name not in NOT_CODE}
    lines = sum(stats["lines"] for stats in code.values())
    duplicated = sum(stats["duplicatedLines"] for stats in code.values())
    duplicates = [item for item in report["duplicates"] if item.get("format") not in NOT_CODE]
    blocks = sorted((_block(item) for item in duplicates), key=lambda block: -block["lines"])
    return {
        "percentage": round(100 * duplicated / lines, 2) if lines else 0,
        "duplicated_lines": duplicated,
        "lines": lines,
        "blocks": len(duplicates),
        "largest_blocks": blocks[:LARGEST],
        "by_format": {
            name: {
                "percentage": round(stats["percentage"], 2),
                "duplicated_lines": stats["duplicatedLines"],
                "lines": stats["lines"],
                "blocks": stats["clones"],
            }
            for name, stats in sorted(formats.items())
        },
    }


def collect(layout: Layout) -> dict[str, Any]:
    """Jscpd over the app and test files, with its default thresholds (a block is 50 tokens or more)."""
    with tempfile.TemporaryDirectory(prefix="tare-jscpd-") as folder:
        out = Path(folder)
        config = out / "jscpd.json"
        config.write_text(json.dumps({"ignore": _ignore(layout), "gitignore": True}), encoding="utf-8")
        tools.run(
            "jscpd",
            "--config",
            str(config),
            "--silent",
            "--reporters",
            "json",
            "--output",
            str(out),
            ".",
            cwd=layout.root,
        )
        report = json.loads((out / "jscpd-report.json").read_text(encoding="utf-8"))
    return summarize(report)
