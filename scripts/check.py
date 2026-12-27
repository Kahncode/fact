"""
Run the checks a change needs: `.fact/repo.yaml`'s `lint` and `test`, the Checks step of a run.

    uv run python scripts/check.py [lint|test] [--paths PATH ...]

No mode runs both. `lint` fixes what it can (ruff, ESLint, Prettier) before the checks that only report; the run's lint
step commits those fixes. CI's own lint never fixes. The changed paths are the diff of `origin/<default branch>...HEAD`
plus uncommitted and untracked files (`--paths` gives them instead); `plan` maps them to commands the way CI's `paths`
job does, so a change that is only docs runs nothing (but the size check of a changed root `AGENTS.md`) and a change to
one package runs its tests and its dependents'. A change to fact's own version alone (`version_only`) runs the tests that
read it, not the whole suite. CI runs the full suite on every PR (`.github/workflows/ci.yaml`); this
is the quick local pass before it, never a replacement.

Each command is printed as `$ ...` before it runs, as the setup step logs its commands (`scripts/setup.py`). A failure
does not stop the others, so one run shows every failure; the exit code is 1 when any failed.
"""

import argparse
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
MODES = ("lint", "test")

# A change to a package runs its tests and those of the packages that import it ([tool.importlinter]).
PACKAGES = ("core", "api", "worker", "sdk", "cli", "harness")
DEPENDENTS = {"core": ("api", "worker", "sdk", "cli", "harness"), "sdk": ("worker",)}
DOC_FILES = {"AGENTS.md", "CLAUDE.md"}
# The web UI and the files it is generated from; site/ has its own CI job and is not set up locally.
WEB = ("web/", "web/design/", "api/openapi.json")
WEB_TEXTS = "core/src/fact/core/rootless_docker/"  # shown by the UI word for word
NOT_PYTHON = ("web/", "site/")
FACT_DIRS = (".fact/", "builtin/.fact/", "sdk/")
# What the docs for agents are written from (scripts/agent_docs.py), and the pages themselves (in core/).
AGENT_DOCS = ("builtin/.fact/prompts/shared/", "sdk/", "core/", "api/", "scripts/agent_docs", "pyproject.toml")
# Where fact's own version is written; a change of nothing else there runs the tests that read it.
VERSION_LINES = {
    "pyproject.toml": re.compile(r'(?<=^name = "fact"\n)version = ".*"$', re.MULTILINE),
    "uv.lock": re.compile(r'(?<=^name = "fact"\n)version = ".*"$', re.MULTILINE),
    ".fact/project.yaml": re.compile(r"^fact: .*$", re.MULTILINE),
}
VERSION_TESTS = ("core/tests/test_version.py", "sdk/tests/test_api_snapshot.py", "sdk/tests/test_check.py")
# Lists the API's tests by name, so any change to them, a removed one included, can break it.
API_TESTS_LIST = "api/tests/test_routes.py"
# Stands for a change git could not tell: one path of each sort that runs every check.
EVERYTHING = ("pyproject.toml", "web/package.json", ".fact/project.yaml")


@dataclass(frozen=True)
class Command:
    argv: tuple[str, ...]
    cwd: str = "."  # relative to the repository root, POSIX

    def __str__(self) -> str:
        """Show the command as the log does: `$ (in web/) pnpm lint`."""
        where = "" if self.cwd == "." else f"(in {self.cwd}/) "
        return f"$ {where}{shlex.join(self.argv)}"


def uv(*argv: str) -> Command:
    return Command(("uv", "run", *argv))


def pnpm(script: str) -> Command:
    # in web/ itself: corepack picks pnpm's version from the nearest package.json (scripts/setup.py says why)
    return Command(("pnpm", script), "web")


def is_docs(path: str) -> bool:
    name = PurePosixPath(path).name
    return path.startswith("docs/") or path in DOC_FILES or (name.startswith("README") and name.endswith(".md"))


def is_web(path: str) -> bool:
    return path.startswith((WEB[0], WEB_TEXTS)) or path == WEB[2]


def is_python(path: str) -> bool:
    return not is_docs(path) and not path.startswith(NOT_PYTHON)


def version_only(path: str, before: str, after: str) -> bool:
    """Tell whether `path` went from `before` to `after` by fact's own version alone."""
    line = VERSION_LINES.get(path)
    return line is not None and before != after and line.sub("", before) == line.sub("", after)


def _test_targets(paths: list[str], exists: Callable[[str], bool], bumped: Collection[str]) -> list[str] | None:
    """Return the pytest arguments the paths need: test folders and files, `None` for the whole suite, `[]` for none."""
    folders: set[str] = set()
    files: list[str] = []
    for path in paths:
        top, _, rest = path.partition("/")
        if is_docs(path):
            continue
        if path in bumped:
            files += VERSION_TESTS
            continue
        if path.startswith("api/tests/"):
            files.append(API_TESTS_LIST)
        if top in (*PACKAGES, "scripts") and rest:
            if not (rest.startswith("tests/") and PurePosixPath(path).name.startswith("test_")):
                folders.update(f"{package}/tests" for package in (top, *DEPENDENTS.get(top, ())))
            elif exists(path):
                files.append(path)
        elif is_python(path):
            return None  # pyproject.toml, uv.lock, conftest.py, .fact/, .github/...: anything may depend on it
    ordered = [f"{package}/tests" for package in (*PACKAGES, "scripts") if f"{package}/tests" in folders]
    return ordered + [file for file in dict.fromkeys(files) if file.split("/", 1)[0] + "/tests" not in folders]


def lint_commands(paths: list[str]) -> list[Command]:
    commands: list[Command] = []
    lengths: list[Command] = []
    if not all(is_docs(path) for path in paths):
        # no code file over 300 lines (AGENTS.md, Quality gates), whatever the change touches; last, on the fixed files
        lengths.append(uv("python", "scripts/file_lengths.py"))
    if "AGENTS.md" in paths:
        # the root AGENTS.md stays within 32 KiB (AGENTS.md, Quality gates), even in a change that is only docs
        lengths.append(uv("python", "scripts/agents_size.py"))
    if any(is_python(path) for path in paths):
        commands += [
            uv("ruff", "check", "--fix", "."),
            uv("ruff", "format", "."),
            uv("ty", "check"),
            uv("lint-imports"),
            uv("python", "scripts/docs_inert.py"),
            uv("python", "scripts/release_downloads.py"),
            uv("python", "scripts/process_liveness.py"),
        ]
        if any(path.startswith(FACT_DIRS) for path in paths):
            commands += [
                uv("python", "-m", "fact.sdk.check", ".fact"),
                uv("python", "-m", "fact.sdk.check", "builtin/.fact"),
            ]
        if any(path.startswith(AGENT_DOCS) for path in paths):
            commands.append(uv("python", "scripts/agent_docs.py", "--check"))
    if any(is_web(path) for path in paths):
        commands += [pnpm("lint:fix"), pnpm("format"), pnpm("typecheck")]
    return commands + lengths


def test_commands(paths: list[str], exists: Callable[[str], bool], bumped: Collection[str]) -> list[Command]:
    commands: list[Command] = []
    targets = _test_targets(paths, exists, bumped)
    if targets is None:
        commands.append(uv("pytest"))
    elif targets:
        commands.append(uv("pytest", *targets))
    if any(is_web(path) for path in paths):
        commands.append(pnpm("test"))
    return commands


def plan(
    paths: Iterable[str],
    modes: Iterable[str] = MODES,
    exists: Callable[[str], bool] = lambda _: True,
    bumped: Collection[str] = (),
) -> list[Command]:
    """
    Return the commands a change to `paths` (repository-relative, POSIX) needs, in order; it runs nothing.

    `exists` tells whether a path is still there: a deleted test file is not run. `bumped` are the paths changed by
    fact's own version alone (`version_only`).
    """
    changed = sorted({path.replace("\\", "/") for path in paths})
    commands: list[Command] = []
    for mode in modes:
        commands += lint_commands(changed) if mode == "lint" else test_commands(changed, exists, bumped)
    return commands


def why_nothing(paths: list[str]) -> str:
    if not paths:
        return "nothing changed"
    if all(is_docs(path) for path in paths):
        return "the change is only docs (docs/, AGENTS.md, CLAUDE.md, READMEs)"
    return "no check covers the changed paths (site/ is checked in CI)"


def git(*argv: str) -> str | None:
    program = shutil.which("git")
    if program is None:
        return None
    done = subprocess.run(  # noqa: S603
        [program, "-c", "core.quotepath=off", *argv],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    return done.stdout if done.returncode == 0 else None


def default_branch() -> str | None:
    """`origin`'s default branch, from `origin/HEAD`, else `main` or `master` when `origin` has it."""
    head = git("symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if head:
        return head.strip().removeprefix("origin/")
    for name in ("main", "master"):
        if git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{name}") is not None:
            return name
    return None


def changed_paths() -> list[str] | None:
    """Return the branch's changes against `origin/<default branch>` and the uncommitted ones; `None` when unknown."""
    branch = default_branch()
    if branch is None:
        return None
    outputs = [
        git("diff", "--name-only", "--no-renames", "-z", f"origin/{branch}...HEAD"),
        git("diff", "--name-only", "--no-renames", "-z", "HEAD"),
        git("ls-files", "--others", "--exclude-standard", "-z"),
    ]
    if any(output is None for output in outputs):
        return None
    return sorted({path for output in outputs if output for path in output.split("\0") if path})


def bumped_paths(paths: Iterable[str]) -> set[str]:
    """Return those of `paths` the branch changes by fact's own version alone."""
    base = git("merge-base", f"origin/{default_branch()}", "HEAD")
    bumped = set()
    for path in VERSION_LINES.keys() & set(paths):
        before = git("show", f"{base.strip()}:{path}") if base else None
        file = ROOT / path
        if before is not None and file.is_file() and version_only(path, before, file.read_text(encoding="utf-8")):
            bumped.add(path)
    return bumped


def run(command: Command) -> int:
    print(command, flush=True)
    program = shutil.which(command.argv[0])
    if program is None:
        print(f"error: {command.argv[0]} is not on PATH", file=sys.stderr)
        return 127
    cwd = ROOT / command.cwd
    return subprocess.run([program, *command.argv[1:]], cwd=cwd, check=False).returncode  # noqa: S603


def run_all(commands: list[Command], runner: Callable[[Command], int] = run) -> int:
    """Run every command, a failure included; 1 when any failed."""
    failed = []
    for command in commands:
        code = runner(command)
        if code != 0:
            print(f"command exited with {code}", file=sys.stderr, flush=True)
            failed.append(command)
    if failed:
        print(f"{len(failed)} of {len(commands)} checks failed:", file=sys.stderr)
        for command in failed:
            print(f"  {command}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the lint and test checks a change needs.")
    parser.add_argument("mode", nargs="?", choices=MODES, help="lint or test; both when left out")
    parser.add_argument("--paths", nargs="*", help="the changed paths, instead of reading them from git")
    args = parser.parse_args(argv)
    modes = [args.mode] if args.mode else list(MODES)
    paths = args.paths if args.paths is not None else changed_paths()
    if paths is None:
        print("could not read the change from git (no origin default branch?): running every check", flush=True)
        commands = plan(EVERYTHING, modes)
    else:
        bumped = bumped_paths(paths) if args.paths is None else ()
        commands = plan(paths, modes, exists=lambda path: (ROOT / path).is_file(), bumped=bumped)
        if not commands:
            print(f"no {' or '.join(modes)} check to run: {why_nothing(paths)}", flush=True)
    return run_all(commands)


if __name__ == "__main__":
    sys.exit(main())
