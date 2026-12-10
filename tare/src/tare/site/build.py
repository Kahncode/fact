"""
Build the static dashboard: the page's files beside `data.json`, the series of every stored day and the module graphs
of the last one.

The output depends only on the data folder and the title (no build time, keys and days in order), so building again
from the same data writes the same site, byte for byte.
"""

from __future__ import annotations

import json
from html import escape
from importlib import resources
from pathlib import Path

from tare import store
from tare.site.series import graphs, point

STATIC = ("index.html", "style.css", "charts.js", "graph.js", "app.js")


def records(data: Path) -> list[dict]:
    """Every stored day's record, oldest first."""
    return [record for day in store.days(data) if (record := store.read(data, day)) is not None]


def build(data: Path, out: Path, title: str) -> Path:
    """Write the site into `out` (created when missing); the files it writes are replaced, nothing else is touched."""
    out.mkdir(parents=True, exist_ok=True)
    static = resources.files("tare.site") / "static"
    for name in STATIC:
        text = (static / name).read_text(encoding="utf-8")
        if name == "index.html":
            text = text.replace("{{title}}", escape(title))
        (out / name).write_text(text, encoding="utf-8", newline="\n")
    stored = records(data)
    # every day's counts, but only the last day's module graphs: they are what the page draws
    payload = {
        "title": title,
        "days": [point(record) for record in stored],
        "graphs": graphs(stored[-1]) if stored else [],
    }
    (out / "data.json").write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return out
