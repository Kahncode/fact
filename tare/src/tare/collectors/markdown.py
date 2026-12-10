"""Markdown in the tree, and the size of the instruction files coding agents read."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

from tare.detect import Layout

AGENT_FILES = {"AGENTS.md", "CLAUDE.md"}
BYTES_PER_TOKEN = 4  # the usual estimate for English text and code


def collect(layout: Layout) -> dict[str, Any]:
    markdown = {"files": 0, "lines": 0, "bytes": 0}
    agents: dict[str, dict[str, int]] = {}
    for path, item in layout.files.items():
        if item.language != "Markdown":
            continue
        data = (layout.root / path).read_bytes()
        lines = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
        markdown["files"] += 1
        markdown["lines"] += lines
        markdown["bytes"] += len(data)
        if PurePosixPath(path).name in AGENT_FILES:
            agents[path] = {"bytes": len(data), "lines": lines, "tokens": len(data) // BYTES_PER_TOKEN}
    return {
        **markdown,
        "agent_instructions": {
            "files": dict(sorted(agents.items())),
            "bytes": sum(item["bytes"] for item in agents.values()),
            "tokens": sum(item["tokens"] for item in agents.values()),
            "token_estimate": f"bytes / {BYTES_PER_TOKEN}",
        },
    }
