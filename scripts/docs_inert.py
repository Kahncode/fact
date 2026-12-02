"""
Fail on any reference to a path under `docs/` from code, scripts, tests, configs, Dockerfiles and workflows.

`docs/` is inert (AGENTS.md, Project-specific rules): nothing imports it, reads it at runtime or builds from it, so
deleting it breaks nothing. `uv run python scripts/docs_inert.py` checks every tracked file outside `docs/` (or the
files given) and exits 1 naming each reference; pre-commit and CI's `check` job run it beside `lint-imports`.

It looks at real reads, never prose in comments or docstrings:

- Python, from the syntax tree: an import of `docs`, a path built from `__file__`, `Path(...)`, `open(...)`,
  `os.path`, `joinpath` or `glob` that lands under the repository's `docs/` (`ROOT / "docs" / ...`, `Path("docs/x")`,
  `open(NAME)` with `NAME = "docs/x"`), and a command given to `subprocess` or `os.system` naming a path under it.
- TypeScript, JavaScript, JSON, YAML, TOML, CSS, HTML (`src`, `href`), Astro, shell and Dockerfiles, comments
  removed: a path naming `docs/` or under it, from the file or the repository root (`../docs/x`, `COPY docs ...`).
  A glob of the whole folder (`docs/**`, `!docs/**`) only filters it out, as CI's docs-only filter does; a URL path
  (`/docs/`, `.../main/docs/spec`) or the bare word `docs` names no file. No allowlist.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePath

ROOT = Path(__file__).resolve().parent.parent
DOCS = "docs"

JS_SUFFIXES = {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".json", ".jsonc", ".json5"}
HASH_SUFFIXES = {".yaml", ".yml", ".toml", ".sh", ".bash", ".ini", ".cfg"}
# A path token: optional `./` or `../` steps, then `docs` as the first segment, not inside a word, a URL or a module
# name (`/docs/`, `@/lib/docs`, `acme/docs`, `docs.ts`).
PATH_TOKEN = re.compile(r"""(?<![\w.@/\\$-])((?:\.{1,2}/)*)docs(?![\w.-])(/[^\s"'`,;()<>\[\]{}|\\]*)?""")
GLOB_OF_FOLDER = re.compile(r"(/\*{1,2})+/?")
PATH_CALLS = {"Path", "PurePath", "PosixPath", "PurePosixPath", "WindowsPath", "PureWindowsPath", "open"}
JOIN_CALLS = {"os.path.join", "os.path.abspath", "os.path.realpath"}
GLOB_CALLS = {"glob", "iglob", "glob.glob", "glob.iglob"}
GLOB_METHODS = {"glob", "rglob"}
SUBPROCESS_CALLS = {
    *(f"subprocess.{name}" for name in ("run", "call", "check_call", "check_output", "Popen", "getoutput")),
    *("check_call", "check_output", "Popen", "getoutput", "os.system", "os.popen"),
}
SAME_PATH_METHODS = {"resolve", "absolute", "expanduser"}


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    text: str

    def __str__(self) -> str:
        """Name the file, line and reference, and what to do about it."""
        return f"{self.path}:{self.line}: reads docs/ ({self.text}); docs/ is inert, move the file next to its code"


def normal(path: PurePath | str) -> PurePath:
    """Resolve `..` and `.` lexically: the paths need not exist (a check passes with `docs/` deleted)."""
    return PurePath(os.path.normpath(path))


def under_docs(path: PurePath | str, root: Path) -> bool:
    return normal(path).is_relative_to(normal(root / DOCS))


class PythonPaths(ast.NodeVisitor):
    """Evaluate a module's path expressions statically and record those that land under `docs/`."""

    def __init__(self, file: Path, root: Path) -> None:
        self.file = file
        self.root = root
        self.names: dict[str, PurePath | str] = {}
        self.lines: dict[int, str] = {}

    def evaluate(self, node: ast.AST) -> PurePath | str | None:  # noqa: PLR0911
        """Return a filesystem path, a string constant, or None when it is neither or unknown."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return self.file if node.id == "__file__" else self.names.get(node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            left, right = self.evaluate(node.left), self.evaluate(node.right)
            return normal(left / right) if isinstance(left, PurePath) and right is not None else None
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            base = self.evaluate(node.value)
            return base.parent if isinstance(base, PurePath) else None
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents":
            base, index = self.evaluate(node.value.value), node.slice
            if isinstance(base, PurePath) and isinstance(index, ast.Constant) and isinstance(index.value, int):
                return base.parents[index.value] if index.value < len(base.parents) else None
            return None
        return self.evaluate_call(node) if isinstance(node, ast.Call) else None

    def evaluate_call(self, node: ast.Call) -> PurePath | None:
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
        dotted = ast.unparse(func)
        if isinstance(func, ast.Attribute) and name in SAME_PATH_METHODS and not node.args:
            base = self.evaluate(func.value)
            return base if isinstance(base, PurePath) else None
        if dotted == "os.path.dirname" and node.args:
            base = self.evaluate(node.args[0])
            return base.parent if isinstance(base, PurePath) else None
        base = self.evaluate(func.value) if isinstance(func, ast.Attribute) else None
        if isinstance(base, PurePath) and name in {"joinpath", *GLOB_METHODS} and node.args:
            parts = [self.evaluate(arg) for arg in node.args]
            return None if any(part is None for part in parts) else normal(PurePath(base, *parts))  # type: ignore[arg-type]
        if (name in PATH_CALLS or dotted in JOIN_CALLS or dotted in GLOB_CALLS) and node.args:
            parts = [self.evaluate(arg) for arg in (node.args[:1] if name == "open" else node.args)]
            if any(part is None for part in parts):
                return None
            # a relative path is read from the working directory: the repository root for every script and test here
            return normal(PurePath(self.root, *parts))  # type: ignore[arg-type]
        return None

    def runs_on_docs(self, node: ast.Call) -> bool:
        """Whether a `subprocess` or `os.system` command names a path under `docs/`, from the repository root."""
        if ast.unparse(node.func) not in SUBPROCESS_CALLS:
            return False
        commands = [*node.args[:1], *(keyword.value for keyword in node.keywords if keyword.arg == "args")]
        words = [elt for arg in commands for elt in (arg.elts if isinstance(arg, (ast.List, ast.Tuple)) else [arg])]
        for word in words:
            value = self.evaluate(word)
            if isinstance(value, PurePath) and under_docs(value, self.root):
                return True
            if isinstance(value, str) and any(
                is_reference(match.group(1), match.group(2), self.file, self.root)
                for match in PATH_TOKEN.finditer(value)
            ):
                return True
        return False

    def generic_visit(self, node: ast.AST) -> None:
        if isinstance(node, (ast.BinOp, ast.Call, ast.Attribute, ast.Subscript)):
            value = self.evaluate(node)
            reads = isinstance(value, PurePath) and under_docs(value, self.root)
            if reads or (isinstance(node, ast.Call) and self.runs_on_docs(node)):
                self.lines.setdefault(getattr(node, "lineno", 0), ast.unparse(node))
                return
        super().generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        self.generic_visit(node)
        value = self.evaluate(node.value)
        for target in node.targets:
            if isinstance(target, ast.Name):
                if isinstance(value, (PurePath, str)):
                    self.names[target.id] = value  # a string is a path once Path(...), open(...) or glob takes it
                else:
                    self.names.pop(target.id, None)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name.split(".")[0] == DOCS:
                self.lines.setdefault(node.lineno, f"import {alias.name}")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level == 0 and node.module and node.module.split(".")[0] == DOCS:
            self.lines.setdefault(node.lineno, f"from {node.module} import ...")


def check_python(path: Path, text: str, root: Path) -> dict[int, str]:
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError:
        return {}
    visitor = PythonPaths(path, root)
    visitor.visit(tree)
    return visitor.lines


def blank(text: str) -> str:
    """Keep only the newlines of removed text, so line numbers still hold."""
    return re.sub(r"[^\n]", " ", text)


def strip_js(text: str) -> str:
    """Remove `//` and `/* */` comments from JavaScript, TypeScript or JSON(C), keeping strings."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        if text[i] in "\"'`":
            quote, end = text[i], i + 1
            while end < n and text[end] != quote and (quote == "`" or text[end] != "\n"):
                end += 2 if text[end] == "\\" else 1
            end += 1
            out.append(text[i:end])
        elif text.startswith(("//", "/*"), i):
            end = text.find("\n", i) if text[i + 1] == "/" else text.find("*/", i + 2) + 2
            end = n if end < i + 2 else end
            out.append(blank(text[i:end]))
        else:
            end = i + 1
            out.append(text[i])
        i = end
    return "".join(out)


def strip_css(text: str) -> str:
    return re.sub(r"/\*.*?\*/", lambda match: blank(match.group()), text, flags=re.DOTALL)


def strip_hash(text: str) -> str:
    """Remove `#` comments (YAML, TOML, shell, Dockerfiles): a `#` at a line's start or after a space, outside quotes."""
    lines = []
    for line in text.split("\n"):
        quote, cut = "", len(line)
        for index, char in enumerate(line):
            if quote:
                quote = "" if char == quote else quote
            elif char in "\"'":
                quote = char
            elif char == "#" and (index == 0 or line[index - 1].isspace()):
                cut = index
                break
        lines.append(line[:cut])
    return "\n".join(lines)


def strip_html(text: str) -> str:
    """Keep only what an HTML page loads: its `src` and `href` attribute values."""
    text = re.sub(r"<!--.*?-->", lambda match: blank(match.group()), text, flags=re.DOTALL)
    chars = list(blank(text))
    for match in re.finditer(r"""\b(?:src|href)\s*=\s*("[^"]*"|'[^']*')""", text):
        start, end = match.span(1)
        chars[start:end] = text[start:end]
    return "".join(chars)


def strip_astro(text: str) -> str:
    """Read the frontmatter as TypeScript, the rest as a template."""
    match = re.match(r"---\n.*?\n---\n", text, flags=re.DOTALL)
    return strip_js(match.group()) + strip_html(text[match.end() :]) if match else strip_html(text)


def is_dockerfile(path: Path) -> bool:
    return path.name == "Dockerfile" or path.name.endswith(".Dockerfile") or path.name.startswith("Dockerfile.")


def code_of(path: Path, text: str) -> str | None:
    """Return the file's text with its comments blanked out, or None for a file this check does not read."""
    suffix = path.suffix.lower()
    if suffix in JS_SUFFIXES:
        return strip_js(text)
    if suffix in HASH_SUFFIXES or is_dockerfile(path):
        return strip_hash(text)
    strip = {".css": strip_css, ".html": strip_html, ".htm": strip_html, ".astro": strip_astro}.get(suffix)
    return strip(text) if strip else None


def copy_sources(code: str) -> list[tuple[int, str]]:
    """Return the sources of each COPY and ADD of a Dockerfile, which may name `docs` bare (`COPY docs /srv/docs`)."""
    found = []
    for number, line in enumerate(code.split("\n"), 1):
        words = line.split()
        if words and words[0].upper() in {"COPY", "ADD"}:
            found += [(number, word) for word in words[1:-1] if not word.startswith("--")]
    return found


def is_reference(prefix: str, rest: str | None, file: Path, root: Path) -> bool:
    if not prefix and not rest:
        return False  # the bare word `docs`, not a path
    if rest and GLOB_OF_FOLDER.fullmatch(rest):
        return False  # `docs/**`: the whole folder, as a filter
    relative = f"{prefix}{DOCS}{rest or ''}"
    bases = [file.parent] if prefix else [file.parent, root]
    return any(under_docs(base / relative, root) for base in bases)


def check_text(path: Path, text: str, root: Path) -> dict[int, str]:
    code = code_of(path, text)
    if code is None:
        return {}
    lines: dict[int, str] = {}
    for match in PATH_TOKEN.finditer(code):
        if is_reference(match.group(1), match.group(2), path, root):
            lines.setdefault(code.count("\n", 0, match.start()) + 1, match.group())
    if is_dockerfile(path):
        for number, source in copy_sources(code):
            if under_docs(root / source, root):
                lines.setdefault(number, source)
    return lines


def check_file(path: Path, root: Path) -> list[Finding]:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError, OSError:
        return []
    lines = check_python(path, text, root) if path.suffix == ".py" else check_text(path, text, root)
    shown = path.relative_to(root).as_posix()
    return [Finding(shown, line, found) for line, found in sorted(lines.items())]


def tracked_files(root: Path) -> list[Path]:
    command = ["git", "ls-files", "-z"]
    listed = subprocess.run(command, cwd=root, capture_output=True, text=True, check=True).stdout  # noqa: S603
    return [root / name for name in listed.split("\0") if name]


def check(root: Path, files: list[Path]) -> list[Finding]:
    findings: list[Finding] = []
    for file in files:
        path = file if file.is_absolute() else root / file
        if path.is_file() and not under_docs(path, root):
            findings += check_file(path, root)
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("files", nargs="*", type=Path, help="files to check (default: every tracked file)")
    parser.add_argument("--root", type=Path, default=ROOT, help="the repository root (default: this checkout)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    findings = check(root, [root / file for file in args.files] or tracked_files(root))
    for finding in findings:
        print(finding, file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
