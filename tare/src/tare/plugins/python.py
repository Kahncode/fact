"""
The Python plugin: cognitive complexity (complexipy), dead code (vulture), suppression comments, the functions at
ruff's C901 cap (mccabe's complexity, the one C901 measures), type looseness (annotation coverage, `Any` and `cast(`)
and unused or undeclared dependencies (deptry, per project).
"""

from __future__ import annotations

import ast
import io
import json
import subprocess
import sys
import tempfile
import tokenize
import tomllib
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from typing import Any

import complexipy
import mccabe
import vulture

from tare.detect import APP, GENERATED, TEST, Layout
from tare.files import read_text
from tare.stats import COMPLEXITY_BUCKETS, summary

DEFAULT_CAP = 10  # ruff's default `max-complexity`
COGNITIVE_LIMIT = 15  # complexipy's default
DEAD_CODE_CONFIDENCE = 60  # vulture's default
SUPPRESSIONS = {"noqa": ("noqa",), "type_ignore": ("type: ignore", "type:ignore")}
DEPTRY_MODULE = "deptry"
DEPTRY_TIMEOUT = 600  # seconds
# deptry's issue codes, by what they mean
DEPTRY_CODES = {
    "DEP001": "missing",  # imported, not declared
    "DEP002": "unused",  # declared, never imported
    "DEP003": "transitive",  # imported, only installed through another dependency
    "DEP004": "misplaced_dev",  # a dev dependency imported by the app
    "DEP005": "standard_library",  # a standard library module declared as a dependency
}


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


def _annotated(function: ast.FunctionDef | ast.AsyncFunctionDef, *, method: bool) -> bool:
    """Every parameter (but a method's `self` or `cls`) and the return value annotated."""
    arguments = function.args
    positional = [*arguments.posonlyargs, *arguments.args]
    if method and positional and positional[0].arg in {"self", "cls"}:
        positional = positional[1:]
    every = [*positional, *arguments.kwonlyargs, *(item for item in (arguments.vararg, arguments.kwarg) if item)]
    return function.returns is not None and all(argument.annotation is not None for argument in every)


def _type_looseness(texts: dict[str, str]) -> dict[str, Any]:
    """The share of functions with complete annotations, and the uses of `Any` and calls to `cast(`."""
    functions = annotated = any_count = casts = 0
    for text in texts.values():
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            continue
        methods = {
            id(item)
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef)
            for item in node.body
            if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                functions += 1
                annotated += _annotated(node, method=id(node) in methods)
            elif isinstance(node, ast.Name | ast.Attribute):
                name = node.id if isinstance(node, ast.Name) else node.attr
                any_count += name == "Any"
            if isinstance(node, ast.Call):
                callee = node.func
                casts += (isinstance(callee, ast.Name) and callee.id == "cast") or (
                    isinstance(callee, ast.Attribute) and callee.attr == "cast"
                )
    return {
        "functions": functions,
        "annotated": annotated,
        "annotated_share": round(annotated / functions, 4) if functions else 0,
        "any": any_count,
        "casts": casts,
    }


def _projects(layout: Layout) -> list[str]:
    """The folders holding a `pyproject.toml`, `.` for the root; the generated ones left out."""
    found = {
        str(Path(path).parent.as_posix())
        for path, item in layout.files.items()
        if Path(path).name == "pyproject.toml" and item.category != GENERATED
    }
    return sorted(found)


def _deptry_project(root: Path, project: str, nested: list[str]) -> dict[str, Any]:
    """Deptry's findings over one project, its nested projects left to their own run."""
    folder = root / project
    with tempfile.TemporaryDirectory(prefix="tare-deptry-") as scratch:
        output = Path(scratch) / "deptry.json"
        argv = [sys.executable, "-m", DEPTRY_MODULE, ".", "--no-ansi", "--json-output", str(output)]
        for inner in nested:
            argv += ["--extend-exclude", f"{Path(inner).relative_to(project).as_posix()}/"]
        try:
            done = subprocess.run(
                argv, cwd=folder, capture_output=True, text=True, errors="replace", timeout=DEPTRY_TIMEOUT, check=False
            )
        except subprocess.TimeoutExpired:
            return {"error": f"deptry did not finish in {DEPTRY_TIMEOUT} s"}
        if not output.is_file():
            return {"error": f"deptry exited with {done.returncode}: {(done.stderr or done.stdout).strip()[-2000:]}"}
        issues = json.loads(output.read_text(encoding="utf-8"))
    modules: dict[str, set[str]] = {name: set() for name in DEPTRY_CODES.values()}
    for issue in issues:
        name = DEPTRY_CODES.get(issue["error"]["code"])
        if name:
            modules[name].add(issue["module"])
    return {name: sorted(found) for name, found in modules.items()}


def _dependencies(layout: Layout) -> dict[str, Any]:
    """
    Deptry over each Python project (a `pyproject.toml` folder): the modules imported but not declared and the
    declared dependencies never imported, among its other findings. It maps modules to packages from tare's own
    environment, not the project's, so a package whose module has another name may show as both missing and unused.
    """
    projects = _projects(layout)
    found = {}
    for project in projects:
        nested = [
            other for other in projects if other != project and (project == "." or other.startswith(f"{project}/"))
        ]
        found[project] = _deptry_project(layout.root, project, nested)
    return {"tool": "deptry", "projects": found}


class PythonPlugin:
    languages = ("Python",)
    name = "python"

    def versions(self) -> dict[str, str]:
        return {name: version(name) for name in ("complexipy", "vulture", "mccabe", "deptry")}

    def collect(self, layout: Layout) -> dict[str, Any]:
        """Over the Python app and test files; dead code over the app files alone, as tests use what they define."""
        files = layout.paths(APP, TEST, language="Python")
        texts = {path: read_text(layout.root / path) for path in files}
        return {
            "files": len(files),
            "cognitive_complexity": _cognitive(layout.root, files),
            "dead_code": _dead_code(layout.root, layout.paths(APP, language="Python")),
            "suppressions": _suppressions(texts),
            "complexity_cap": _cap(layout.root, texts),
            "type_looseness": _type_looseness(texts),
            "dependencies": _dependencies(layout),
        }
