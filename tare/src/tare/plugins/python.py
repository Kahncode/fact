"""
The Python plugin: cognitive complexity (complexipy), dead code (vulture), suppression comments, and the functions at
ruff's C901 cap (mccabe's complexity, the one C901 measures).
"""

from __future__ import annotations

import ast
import io
import tokenize
import tomllib
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from typing import Any

import complexipy
import mccabe
import vulture

from tare.detect import APP, TEST, Layout
from tare.files import read_text
from tare.stats import COMPLEXITY_BUCKETS, summary

DEFAULT_CAP = 10  # ruff's default `max-complexity`
COGNITIVE_LIMIT = 15  # complexipy's default
DEAD_CODE_CONFIDENCE = 60  # vulture's default
SUPPRESSIONS = {"noqa": ("noqa",), "type_ignore": ("type: ignore", "type:ignore")}


def _cognitive(root: Path, files: list[str]) -> dict[str, Any]:
    values = []
    for path in files:
        try:
            values += [function.complexity for function in complexipy.file_complexity(str(root / path)).functions]
        except Exception:  # noqa: BLE001, S112 (complexipy raises on a file it cannot parse; it is left out)
            continue
    return {
        **summary(values, COMPLEXITY_BUCKETS),
        "functions": len(values),
        "limit": COGNITIVE_LIMIT,
        "over_limit": sum(value > COGNITIVE_LIMIT for value in values),
    }


def _dead_code(root: Path, files: list[str]) -> dict[str, Any]:
    scavenger = vulture.Vulture()
    scavenger.scavenge([str(root / path) for path in files])
    found = scavenger.get_unused_code(min_confidence=DEAD_CODE_CONFIDENCE)
    return {
        "items": len(found),
        "lines": sum(item.size for item in found),
        "by_type": dict(sorted(Counter(item.typ for item in found).items())),
        "min_confidence": DEAD_CODE_CONFIDENCE,
    }


def _comments(text: str) -> list[str]:
    try:
        return [
            token.string
            for token in tokenize.generate_tokens(io.StringIO(text).readline)
            if token.type == tokenize.COMMENT
        ]
    except (tokenize.TokenError, SyntaxError):
        return []


def _suppressions(texts: dict[str, str]) -> dict[str, int]:
    counts = dict.fromkeys(SUPPRESSIONS, 0)
    for text in texts.values():
        for comment in _comments(text):
            lowered = comment.lower()
            for name, markers in SUPPRESSIONS.items():
                counts[name] += any(marker in lowered for marker in markers)
    return counts


def ruff_cap(root: Path) -> tuple[int, str]:
    """The `max-complexity` of the repository's ruff config (`ruff.toml`, `.ruff.toml`, `pyproject.toml`), and where."""
    for name in ("ruff.toml", ".ruff.toml", "pyproject.toml"):
        path = root / name
        if not path.is_file():
            continue
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (tomllib.TOMLDecodeError, UnicodeDecodeError):
            continue
        ruff = data.get("tool", {}).get("ruff") if name == "pyproject.toml" else data
        if ruff is None:
            continue
        for section in (ruff.get("lint", {}).get("mccabe", {}), ruff.get("mccabe", {})):
            if isinstance(section.get("max-complexity"), int):
                return section["max-complexity"], name
        return DEFAULT_CAP, f"{name} (ruff's default)"
    return DEFAULT_CAP, "ruff's default"


def _cap(root: Path, texts: dict[str, str]) -> dict[str, Any]:
    cap, source = ruff_cap(root)
    values = []
    for text in texts.values():
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            continue
        visitor = mccabe.PathGraphingAstVisitor()
        visitor.preorder(tree, visitor)
        values += [graph.complexity() for graph in visitor.graphs.values()]
    return {
        "cap": cap,
        "source": source,
        "functions": len(values),
        "at_cap": sum(value == cap for value in values),
        "over_cap": sum(value > cap for value in values),
    }


class PythonPlugin:
    language = "Python"
    name = "python"

    def versions(self) -> dict[str, str]:
        return {name: version(name) for name in ("complexipy", "vulture", "mccabe")}

    def collect(self, layout: Layout) -> dict[str, Any]:
        """Over the Python app and test files; dead code over the app files alone, as tests use what they define."""
        files = layout.paths(APP, TEST, language=self.language)
        texts = {path: read_text(layout.root / path) for path in files}
        return {
            "files": len(files),
            "cognitive_complexity": _cognitive(layout.root, files),
            "dead_code": _dead_code(layout.root, layout.paths(APP, language=self.language)),
            "suppressions": _suppressions(texts),
            "complexity_cap": _cap(layout.root, texts),
        }
