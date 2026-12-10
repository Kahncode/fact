"""Line counts with scc: code, comment and blank lines per language, module and category."""

from __future__ import annotations

import json
from typing import Any

from tare import tools
from tare.detect import APP, CATEGORIES, GENERATED, TEST, Layout
from tare.stats import FILE_BUCKETS, summary

FIELDS = ("files", "lines", "code", "comment", "blank", "bytes")


def _zero() -> dict[str, int]:
    return dict.fromkeys(FIELDS, 0)


def _add(total: dict[str, int], counts: dict[str, int]) -> None:
    for name in FIELDS:
        total[name] += counts[name]


def scc_files(layout: Layout) -> dict[str, dict[str, Any]]:
    """Scc's counts of every file it knows, by path: `Generated` says whether its own header markers matched."""
    output = tools.run(
        "scc", "--by-file", "--format", "json", "--gen", "--no-cocomo", "--no-complexity", ".", cwd=layout.root
    )
    found = {}
    for language in json.loads(output or "[]"):
        for entry in language.get("Files") or []:
            path = entry["Location"].replace("\\", "/").removeprefix("./")
            # with --gen, scc names a generated file's language `Python (gen)`
            language_name = entry["Language"].removesuffix(" (gen)")
            found[path] = {**entry, "language": language_name, "generated": bool(entry.get("Generated"))}
    return found


def collect(layout: Layout) -> dict[str, Any]:
    """
    Counts of every counted file scc knows: excluded files are left out, and a file scc finds generated is. The
    file size summary is over the app and test files, in code lines.
    """
    by_language: dict[str, dict[str, Any]] = {}
    by_module: dict[str, dict[str, int]] = {}
    by_category = {name: _zero() for name in CATEGORIES}
    total = _zero()
    sizes: list[int] = []
    for path, entry in scc_files(layout).items():
        item = layout.files.get(path)
        if item is None:
            continue  # excluded, or not tracked
        category = GENERATED if entry["generated"] else item.category
        counts = {
            "files": 1,
            "lines": entry["Lines"],
            "code": entry["Code"],
            "comment": entry["Comment"],
            "blank": entry["Blank"],
            "bytes": entry["Bytes"],
        }
        language = by_language.setdefault(entry["language"], {**_zero(), "categories": {}})
        _add(language, counts)
        _add(language["categories"].setdefault(category, _zero()), counts)
        _add(by_module.setdefault(item.module, _zero()), counts)
        _add(by_category[category], counts)
        _add(total, counts)
        if category in (APP, TEST):
            sizes.append(entry["Code"])
    return {
        "total": total,
        "by_category": by_category,
        "by_language": dict(sorted(by_language.items(), key=lambda pair: -pair[1]["code"])),
        "by_module": dict(sorted(by_module.items())),
        "file_size": summary(sizes, FILE_BUCKETS),
    }
