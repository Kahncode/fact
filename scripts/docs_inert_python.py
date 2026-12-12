"""
`docs_inert.py`'s check of Python, from the syntax tree: an import of `docs`, or a path or command that reads it.

A path built from `__file__`, `Path(...)`, `open(...)`, `os.path`, `joinpath` or `glob` that lands under the
repository's `docs/` (`ROOT / "docs" / ...`, `Path("docs/x")`, `open(NAME)` with `NAME = "docs/x"`), and a command given
to `subprocess` or `os.system` naming a path under it.
"""

from __future__ import annotations

import ast
from pathlib import Path, PurePath

from docs_inert_text import DOCS, PATH_TOKEN, is_reference, normal, under_docs

PATH_CALLS = {"Path", "PurePath", "PosixPath", "PurePosixPath", "WindowsPath", "PureWindowsPath", "open"}
JOIN_CALLS = {"os.path.join", "os.path.abspath", "os.path.realpath"}
GLOB_CALLS = {"glob", "iglob", "glob.glob", "glob.iglob"}
GLOB_METHODS = {"glob", "rglob"}
SUBPROCESS_CALLS = {
    *(f"subprocess.{name}" for name in ("run", "call", "check_call", "check_output", "Popen", "getoutput")),
    *("check_call", "check_output", "Popen", "getoutput", "os.system", "os.popen"),
}
SAME_PATH_METHODS = {"resolve", "absolute", "expanduser"}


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
