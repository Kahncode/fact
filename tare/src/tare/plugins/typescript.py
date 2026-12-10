"""
The TypeScript and JavaScript plugin, per project (a `package.json` folder, or a `tsconfig.json` one outside any):
cognitive complexity (eslint-plugin-sonarjs), dead code (knip), suppression comments, the functions at the
repository's ESLint `complexity` limit, type looseness (type-coverage, `as` casts and non-null `!` assertions) and
the module graph with its cycles (dependency-cruiser).

ESLint runs with tare's own config (`eslint_metrics.cjs`), never the project's: the numbers are the same whatever the
measured repository's ESLint setup, and with none. The tools are installed ahead, globally (`npm install -g`), never
by tare; the project's own packages are installed first when they are missing (knip and type-coverage read them). A
tool that cannot run is recorded as `{"error": ...}` in its place, and the rest are still measured.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any

from tare.detect import APP, GENERATED, TEST, Layout
from tare.files import read_text
from tare.plugins import import_graph
from tare.stats import COMPLEXITY_BUCKETS, summary

LANGUAGES = ("TypeScript", "JavaScript")
COGNITIVE_LIMIT = 15  # sonarjs's default
ESLINT_DEFAULT_COMPLEXITY = 20  # the `complexity` rule's default `max`
TIMEOUT = 900  # seconds, for each tool and for an install
INSTALL = (
    "`npm install -g eslint eslint-plugin-sonarjs @typescript-eslint/parser typescript@6 knip type-coverage"
    " dependency-cruiser`"
)
# Loaded by tare's ESLint script from the global node_modules folder, or run from PATH; their versions are recorded.
NODE_PACKAGES = (
    "eslint",
    "eslint-plugin-sonarjs",
    "@typescript-eslint/parser",
    "typescript",
    "knip",
    "type-coverage",
    "dependency-cruiser",
)
SCRIPT = Path(__file__).with_name("eslint_metrics.cjs")

SUPPRESSIONS = {
    "eslint_disable": re.compile(r"(?://|/\*)\s*eslint-disable"),
    "ts_ignore": re.compile(r"(?://|/\*)\s*@ts-ignore"),
    "ts_expect_error": re.compile(r"(?://|/\*)\s*@ts-expect-error"),
    "ts_nocheck": re.compile(r"(?://|/\*)\s*@ts-nocheck"),
}
ESLINT_CONFIGS = (
    *(f"eslint.config.{ext}" for ext in ("js", "mjs", "cjs", "ts", "mts", "cts")),
    *(f".eslintrc{ext}" for ext in ("", ".js", ".cjs", ".json", ".yaml", ".yml")),
    "package.json",
)
# `complexity: ["error", 10]`, `"complexity": ["warn", { "max": 10 }]`, `complexity: "error"` (its default, 20);
# never `sonarjs/cognitive-complexity`
COMPLEXITY_RULE = re.compile(
    r"""(?:^|[\s{,])["']?complexity["']?\s*:\s*(?P<value>\[[^\]]*\]|"[a-z]+"|'[a-z]+'|\d)""", re.MULTILINE
)
SEVERITY = re.compile(r"""^\[?\s*(?:["'](?P<word>off|warn|error)["']|(?P<number>[012]))""")
MAX = re.compile(r"""(?:max(?:imum)?["']?\s*:\s*)?(?P<max>\d+)\s*\}?\s*\]$""")
# Install commands by lockfile, in the order they are looked for; npm without one.
LOCKFILES = (
    ("pnpm-lock.yaml", ("pnpm", "install", "--frozen-lockfile", "--ignore-scripts")),
    ("yarn.lock", ("yarn", "install", "--frozen-lockfile", "--ignore-scripts")),
    ("bun.lock", ("bun", "install", "--frozen-lockfile", "--ignore-scripts")),
    ("bun.lockb", ("bun", "install", "--frozen-lockfile", "--ignore-scripts")),
    ("package-lock.json", ("npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund")),
)
NPM_INSTALL = ("npm", "install", "--ignore-scripts", "--no-audit", "--no-fund")
DEPENDENCY_FIELDS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


class ToolFailedError(RuntimeError):
    pass


def _run(argv: list[str], cwd: Path, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    program = shutil.which(argv[0])
    if program is None:
        msg = f"{argv[0]} is not on PATH: install {INSTALL}"
        raise ToolFailedError(msg)
    try:
        return subprocess.run(
            [program, *argv[1:]],
            cwd=cwd,
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        msg = f"{argv[0]} did not finish in {TIMEOUT} s"
        raise ToolFailedError(msg) from error


def _failure(done: subprocess.CompletedProcess[str]) -> str:
    return f"{Path(done.args[0]).name} exited with {done.returncode}: {(done.stderr or done.stdout).strip()[-2000:]}"


def node_modules() -> Path | None:
    """The folder of the globally installed tools: `TARE_NODE_MODULES`, else `npm root -g`."""
    if os.environ.get("TARE_NODE_MODULES"):
        return Path(os.environ["TARE_NODE_MODULES"])
    try:
        done = _run(["npm", "root", "-g"], Path.cwd())
    except ToolFailedError:
        return None
    return Path(done.stdout.strip()) if done.returncode == 0 and done.stdout.strip() else None


def _version(folder: Path | None, package: str) -> str:
    if folder is None:
        return "missing"
    try:
        return json.loads((folder / package / "package.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return "missing"


def _jsonc(text: str) -> Any:  # noqa: ANN401 (any JSON value)
    """Parse JSON with comments and trailing commas (tsconfig.json), strings left whole."""
    token = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.DOTALL)
    stripped = token.sub(lambda match: match.group(0) if match.group(0).startswith('"') else "", text)
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", stripped))


# --- projects


def projects(layout: Layout) -> dict[str, list[str]]:
    """
    Each project's folder (`.` for the root) and its TypeScript and JavaScript app and test files: the folders of a
    `package.json`, and of a `tsconfig.json` outside any; a file belongs to the deepest one holding it.
    """
    names = {path: PurePosixPath(path) for path, item in layout.files.items() if item.category != GENERATED}
    packages = {path.parent.as_posix() for path in names.values() if path.name == "package.json"}

    def holder(path: str, folders: set[str]) -> str | None:
        found = [folder for folder in folders if folder == "." or path.startswith(f"{folder}/")]
        return max(found, key=len, default=None)

    configs = {path.parent.as_posix() for path in names.values() if path.name == "tsconfig.json"}
    folders = packages | {folder for folder in configs if holder(f"{folder}/x", packages) is None}
    found: dict[str, list[str]] = {}
    for language in LANGUAGES:
        for path in layout.paths(APP, TEST, language=language):
            folder = holder(path, folders)
            if folder is not None:
                found.setdefault(folder, []).append(path)
    return {folder: sorted(files) for folder, files in sorted(found.items())}


def _relative(path: str, folder: str) -> str:
    return path if folder == "." else path[len(folder) + 1 :]


# --- the project's packages


def _lockfile(root: Path, folder: Path) -> tuple[Path, tuple[str, ...]] | None:
    """The nearest lockfile at or above the project, within the repository, and its install command."""
    current = folder
    while True:
        for name, command in LOCKFILES:
            if (current / name).is_file():
                return current, command
        if current == root or root not in current.parents:
            return None
        current = current.parent


def install(root: Path, folder: Path) -> dict[str, Any]:
    """
    Install the project's packages when it declares some and has no `node_modules` yet, with its lockfile's package
    manager (lifecycle scripts never run): `present`, `none` (nothing to install), `installed` or `failed`.
    """
    if (folder / "node_modules").is_dir():
        return {"status": "present"}
    try:
        manifest = json.loads(read_text(folder / "package.json") or "{}")
    except ValueError:
        manifest = {}
    if not isinstance(manifest, dict) or not any(manifest.get(field) for field in DEPENDENCY_FIELDS):
        return {"status": "none"}
    found = _lockfile(root, folder)
    where, command = found or (folder, NPM_INSTALL)
    try:
        done = _run(list(command), where)
    except ToolFailedError as error:
        return {"status": "failed", "command": " ".join(command), "error": str(error)}
    if done.returncode != 0:
        return {"status": "failed", "command": " ".join(command), "error": _failure(done)}
    return {"status": "installed", "command": " ".join(command)}


# --- ESLint, with tare's config: cognitive and cyclomatic complexity, casts and non-null assertions


def _eslint(folder: Path, files: list[str], modules: Path | None) -> dict[str, Any]:
    if modules is None or not (modules / "eslint").is_dir():
        msg = f"eslint is not installed globally: install {INSTALL}"
        raise ToolFailedError(msg)
    done = _run(["node", str(SCRIPT), str(modules), str(folder)], folder, stdin=json.dumps(files))
    if done.returncode != 0:
        raise ToolFailedError(_failure(done))
    return json.loads(done.stdout)


def _cognitive(found: dict[str, Any]) -> dict[str, Any]:
    # sonarjs reports every function of a complexity above 0: the others are 0
    values = [*found["cognitive"], *[0] * max(0, found["functions"] - len(found["cognitive"]))]
    return {
        **summary(values, COMPLEXITY_BUCKETS),
        "functions": len(values),
        "limit": COGNITIVE_LIMIT,
        "over_limit": sum(value > COGNITIVE_LIMIT for value in values),
        "unparsed": found["unparsed"],
    }


def eslint_cap(root: Path, folder: Path) -> tuple[int, str] | None:
    """
    The `max` of the `complexity` rule the repository's ESLint config sets for the project, and the file: the nearest
    config at or above the project, read as text (it is never run, so it needs none of its packages).
    """
    current = folder
    while True:
        for name in ESLINT_CONFIGS:
            path = current / name
            if not path.is_file():
                continue
            text = read_text(path)
            if name == "package.json":
                try:
                    data = json.loads(text)
                except ValueError:
                    continue
                if not isinstance(data, dict) or "eslintConfig" not in data:
                    continue
                text = json.dumps(data["eslintConfig"])
            source = path.relative_to(root).as_posix()
            for match in COMPLEXITY_RULE.finditer(text):
                cap = _rule_max(match.group("value"))
                if cap is not None:
                    return cap, source
            return None  # the nearest config sets none
        if current == root or root not in current.parents:
            return None
        current = current.parent


def _rule_max(value: str) -> int | None:
    severity = SEVERITY.match(value)
    if severity is None or severity.group("word") == "off" or severity.group("number") == "0":
        return None
    limit = MAX.search(value) if value.startswith("[") and "," in value else None
    return int(limit.group("max")) if limit else ESLINT_DEFAULT_COMPLEXITY


def _cap(root: Path, folder: Path, found: dict[str, Any]) -> dict[str, Any]:
    values = found["cyclomatic"]
    configured = eslint_cap(root, folder)
    if configured is None:
        return {"cap": None, "source": None, "functions": len(values)}
    cap, source = configured
    return {
        "cap": cap,
        "source": source,
        "functions": len(values),
        "at_cap": sum(value == cap for value in values),
        "over_cap": sum(value > cap for value in values),
    }


# --- knip


def _knip(folder: Path, project: str) -> dict[str, Any]:
    done = _run(["knip", "--reporter", "json", "--no-progress", "--no-exit-code", "--no-config-hints"], folder)
    if done.returncode != 0:
        raise ToolFailedError(_failure(done))
    try:
        issues = json.loads(done.stdout)["issues"]
    except (ValueError, KeyError) as error:
        msg = f"knip printed no JSON report: {done.stdout.strip()[-500:]}"
        raise ToolFailedError(msg) from error

    def names(*fields: str) -> list[str]:
        return sorted({entry["name"] for issue in issues for field in fields for entry in issue.get(field) or ()})

    def count(*fields: str) -> int:
        return sum(len(issue.get(field) or ()) for issue in issues for field in fields)

    prefix = "" if project == "." else f"{project}/"
    return {
        "files": sorted(f"{prefix}{name}" for name in names("files")),
        "exports": count("exports", "nsExports"),
        "types": count("types", "nsTypes"),
        "enum_members": count("enumMembers"),
        "dependencies": names("dependencies", "devDependencies", "optionalPeerDependencies"),
        "unlisted": names("unlisted"),  # imported, not declared
        "unlisted_binaries": names("binaries"),
        "unresolved": count("unresolved"),
    }


# --- type-coverage


def _tsconfigs(folder: Path) -> list[Path]:
    """The project's tsconfig, or each one a solution tsconfig (`files: []` with `references`) names."""
    config = folder / "tsconfig.json"
    try:
        data = _jsonc(read_text(config))
    except ValueError:
        return [config]
    references = data.get("references") if isinstance(data, dict) else None
    if not references or data.get("files") != [] or data.get("include"):
        return [config]
    found = []
    for reference in references:
        path = folder / reference.get("path", "")
        found.append(path / "tsconfig.json" if path.is_dir() else path)
    return found


def _type_coverage(folder: Path) -> dict[str, Any]:
    if not (folder / "tsconfig.json").is_file():
        return {"skipped": "no tsconfig.json"}
    typed = total = 0
    for config in _tsconfigs(folder):
        done = _run(["type-coverage", "-p", config.relative_to(folder).as_posix(), "--json-output"], folder)
        try:
            result = json.loads(done.stdout)
        except ValueError as error:
            raise ToolFailedError(_failure(done)) from error
        if not result.get("succeeded"):
            msg = f"type-coverage -p {config.name}: {result.get('error') or _failure(done)}"
            raise ToolFailedError(msg)
        typed += result["correctCount"]
        total += result["totalCount"]
    return {
        "identifiers": total,
        "typed": typed,
        "any": total - typed,
        "share": round(typed / total, 4) if total else 0,
    }


# --- dependency-cruiser: the module graph


def _graph_tsconfig(folder: Path) -> Path | None:
    """The tsconfig whose paths resolve the project's imports: its own, or the referenced one setting `paths`."""
    if not (folder / "tsconfig.json").is_file():
        return None
    configs = [config for config in _tsconfigs(folder) if config.is_file()]
    for config in configs:
        try:
            options = _jsonc(read_text(config)).get("compilerOptions") or {}
        except (ValueError, AttributeError):
            continue
        if options.get("paths") or options.get("baseUrl"):
            return config
    return configs[0] if configs else folder / "tsconfig.json"


def _module_graph(folder: Path, relative: list[str]) -> dict[str, Any]:
    """
    The imports between the project's own app files (type-only ones included, as grimp counts Python's), from
    dependency-cruiser over their top-level folders and files; packages, tests, generated and untracked files left
    out.
    """
    if not relative:
        return import_graph.summarize([], [], [], [])
    entries = sorted({path.split("/")[0] for path in relative})
    argv = ["depcruise", *entries, "--output-type", "json", "--no-config", "--do-not-follow", "node_modules"]
    argv.append("--ts-pre-compilation-deps")
    config = _graph_tsconfig(folder)
    if config is not None:
        argv += ["--ts-config", config.relative_to(folder).as_posix()]
    done = _run(argv, folder)
    try:
        cruised = json.loads(done.stdout)["modules"]
    except (ValueError, KeyError) as error:
        raise ToolFailedError(_failure(done)) from error
    own = set(relative)
    imports = sorted(
        {
            (module["source"], dependency["resolved"])
            for module in cruised
            if module["source"] in own
            for dependency in module.get("dependencies", ())
            if dependency.get("resolved") in own and dependency["resolved"] != module["source"]
        }
    )
    groups = import_graph.cycles(set(imports))
    return import_graph.summarize(relative, imports, import_graph.nominate(relative, imports), groups)


# --- the plugin


def _suppressions(texts: list[str]) -> dict[str, int]:
    return {name: sum(len(pattern.findall(text)) for text in texts) for name, pattern in SUPPRESSIONS.items()}


def _guarded(measure: Any, *args: Any) -> dict[str, Any]:  # noqa: ANN401
    try:
        return measure(*args)
    except ToolFailedError as error:
        return {"error": str(error)}


def _project(layout: Layout, project: str, files: list[str], modules: Path | None) -> dict[str, Any]:
    root = layout.root
    folder = root / project
    relative = [_relative(path, project) for path in files]
    manifests = [name for name in ("package.json", "tsconfig.json") if (folder / name).is_file()]
    measured: dict[str, Any] = {
        "files": len(files),
        "manifest": f"{project}/{manifests[0]}".removeprefix("./") if manifests else None,
        "packages": install(root, folder) if (folder / "package.json").is_file() else {"status": "none"},
        "suppressions": _suppressions([read_text(root / path) for path in files]),
    }
    try:
        found = _eslint(folder, relative, modules)
    except ToolFailedError as error:
        found = None
        measured["cognitive_complexity"] = measured["complexity_cap"] = {"error": str(error)}
    if found is not None:
        measured["cognitive_complexity"] = _cognitive(found)
        measured["complexity_cap"] = _cap(root, folder, found)
    measured["dead_code"] = _guarded(_knip, folder, project)
    measured["type_looseness"] = {
        "type_coverage": _guarded(_type_coverage, folder),
        "as_casts": found["casts"] if found else None,
        "non_null_assertions": found["non_null"] if found else None,
    }
    app = [_relative(path, project) for path in files if layout.files[path].category == APP]
    measured["import_graph"] = {"tool": "dependency-cruiser", **_guarded(_module_graph, folder, app)}
    return measured


class TypeScriptPlugin:
    languages = LANGUAGES
    name = "typescript"

    def versions(self) -> dict[str, str]:
        modules = node_modules()
        found = {package: _version(modules, package) for package in NODE_PACKAGES}
        try:
            done = _run(["node", "--version"], Path.cwd())
            found["node"] = done.stdout.strip().lstrip("v") or "unknown"
        except ToolFailedError:
            found["node"] = "missing"
        return found

    def collect(self, layout: Layout) -> dict[str, Any]:
        """Per project, over its TypeScript and JavaScript app and test files (generated ones left out)."""
        modules = node_modules()
        return {
            "projects": {
                project: _project(layout, project, files, modules) for project, files in projects(layout).items()
            }
        }
