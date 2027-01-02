"""
Run the checks a change needs: `.fact/repo.yaml`'s `lint` and `test`, the Checks step of a run.

    uv run python scripts/check.py [lint|test] [--paths PATH ...]

No mode runs both. `lint` fixes what it can (Markdown lines, ruff, ESLint, Prettier) before the checks that only report; the run's lint
step commits those fixes. CI's own lint never fixes. The changed paths are the diff of `origin/<default branch>...HEAD`
plus uncommitted and untracked files (`--paths` gives them instead).

`lint` follows the paths the way CI's `paths` job does. In `web/`, ESLint and Prettier read only the changed files (all of
them when what they read their rules from changed, `WEB_LINT_CONFIG`): ESLint's typed rules over the whole UI took most of
a run's lint. CI lints it whole, so an error the change causes in a file it left alone shows there. `test` is a short rule on purpose: the test files the change adds
or edits, and `WHOLE_CODEBASE_TESTS`, the ones a change anywhere can break. It does not guess which other tests a change
could break: the session that wrote it ran those, and CI runs the full suite on every PR (`.github/workflows/ci.yaml`).
In `web/`, Vitest finds the tests that import a changed file. A change that is only docs runs the Markdown limits, which
`lint` fixes in the files the branch changes, and the size check of a changed root `AGENTS.md`.

Each command is printed as `$ ...` before it runs, as the setup step logs its commands (`scripts/setup.py`). A failure
does not stop the others, so one run shows every failure; the exit code is 1 when any failed.
"""

import argparse
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
MODES = ("lint", "test")

# Tests that check the whole codebase (its routes, models, migrations, SDK, workflows), so a change to a file they never
# name can break them. Each one is run by every change to Python: keep the list short and its tests fast.
WHOLE_CODEBASE_TESTS = (
    "api/tests/test_audit.py",
    "api/tests/test_auth.py",
    "api/tests/test_openapi_compat.py",
    "api/tests/test_route_matrix.py",
    "api/tests/test_route_policies.py",
    "api/tests/test_routes.py",
    "api/tests/test_scrubbing.py",
    "core/tests/test_migrations_additive.py",
    "core/tests/test_models.py",
    "core/tests/test_version.py",
    "sdk/tests/test_activities.py",
    "sdk/tests/test_api_snapshot.py",
    "sdk/tests/test_check.py",
    "worker/tests/test_in_process_state.py",
)
DOC_FILES = {"AGENTS.md", "CLAUDE.md"}
# The web UI and the files it is generated from; site/ has its own CI job and is not set up locally.
WEB = ("web/", "web/design/", "api/openapi.json")
WEB_SOURCES = "web/src/"
# What decides how ESLint and Prettier read every file of web/: a change to one lints them all.
WEB_LINT_CONFIG = {
    "web/.prettierignore",
    "web/.prettierrc.json",
    "web/eslint.config.js",
    "web/package.json",
    "web/pnpm-lock.yaml",
    "web/src/styles/index.css",  # Prettier orders the Tailwind classes by it
    "web/tsconfig.app.json",
    "web/tsconfig.json",
    "web/tsconfig.node.json",
}
WEB_TEXTS = "core/src/fact/core/rootless_docker/"  # shown by the UI word for word
NOT_PYTHON = ("web/", "site/")
MASKS = ("web/public/brand/pencil/", "site/src/assets/pencil/")  # committed, made by scripts/pencil_masks.py
FACT_DIRS = (".fact/", "builtin/.fact/", "sdk/")
# What the docs for agents are written from (scripts/agent_docs.py), and the pages themselves (in core/).
AGENT_DOCS = ("builtin/.fact/prompts/shared/", "sdk/", "core/", "api/", "scripts/agent_docs", "pyproject.toml")
# Stands for a change git could not tell: one path of each sort that runs every check.
EVERYTHING = ("pyproject.toml", "web/package.json", ".fact/project.yaml", "README.md")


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


def pnpm(*argv: str) -> Command:
    # in web/ itself: corepack picks pnpm's version from the nearest package.json (scripts/setup.py says why)
    return Command(("pnpm", *argv), "web")


def is_docs(path: str) -> bool:
    name = PurePosixPath(path).name
    return path.startswith("docs/") or path in DOC_FILES or (name.startswith("README") and name.endswith(".md"))


def is_web(path: str) -> bool:
    return path.startswith((WEB[0], WEB_TEXTS)) or path == WEB[2]


def is_python(path: str) -> bool:
    return not is_docs(path) and not path.startswith(NOT_PYTHON)


def is_test(path: str) -> bool:
    name = PurePosixPath(path).name
    return is_python(path) and name.startswith("test_") and name.endswith(".py")


def web_lint_commands(paths: list[str], exists: Callable[[str], bool]) -> list[Command]:
    if not any(is_web(path) for path in paths):
        return []
    if not WEB_LINT_CONFIG.isdisjoint(paths):
        return [pnpm("lint:fix"), pnpm("format"), pnpm("typecheck")]
    commands: list[Command] = []
    files = [path.removeprefix(WEB[0]) for path in paths if path.startswith(WEB[0]) and exists(path)]
    # the files eslint.config.js has rules for; both tools skip the ones their config ignores, though named here
    if typed := [path for path in files if path.endswith((".ts", ".tsx"))]:
        commands.append(pnpm("exec", "eslint", "--fix", "--no-warn-ignored", *typed))
    if files:
        commands.append(pnpm("exec", "prettier", "--write", "--ignore-unknown", *files))
    return [*commands, pnpm("typecheck")]


def markdown_commands(paths: list[str], exists: Callable[[str], bool], since: str | None) -> list[Command]:
    """Return the fix of the Markdown changed since the ref `since`, or of every file when there is none."""
    if not any(path.endswith(".md") and exists(path) for path in paths):
        return []
    changed = ("--changed-since", since) if since else ()
    return [uv("python", "scripts/markdown_lengths.py", "--fix", *changed)]


def lint_commands(paths: list[str], exists: Callable[[str], bool], since: str | None = None) -> list[Command]:
    # first: AGENTS.md's size and the docs for agents are checked on the fixed files
    commands = markdown_commands(paths, exists, since)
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
            uv("lint-imports", "--no-cache", "pyproject.toml", "importlinter-cycles.toml"),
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
    if any(path.startswith(MASKS) for path in paths):
        commands.append(uv("python", "scripts/pencil_masks.py", "--check"))
    return commands + web_lint_commands(paths, exists) + lengths


def test_commands(paths: list[str], exists: Callable[[str], bool]) -> list[Command]:
    commands: list[Command] = []
    if any(is_python(path) for path in paths):
        changed = [path for path in paths if is_test(path) and exists(path)]
        commands.append(uv("pytest", *dict.fromkeys([*changed, *WHOLE_CODEBASE_TESTS])))
    web = [path for path in paths if is_web(path)]
    if web:
        sources = [path.removeprefix(WEB[0]) for path in web if path.startswith(WEB_SOURCES) and exists(path)]
        # a file no test imports (the design, a config, the API's schema, a deleted one) may matter to any of them
        commands.append(
            pnpm("exec", "vitest", "related", "--run", *sources) if len(sources) == len(web) else pnpm("test")
        )
    return commands


def plan(
    paths: Iterable[str],
    modes: Iterable[str] = MODES,
    exists: Callable[[str], bool] = lambda _: True,
    since: str | None = None,
) -> list[Command]:
    """
    Return the commands a change to `paths` (repository-relative, POSIX) needs, in order; it runs nothing.

    `exists` tells whether a path is still there: a deleted file is not linted or run. `since` is the ref the
    change starts from, for a check that reads the changed files from git itself.
    """
    changed = sorted({path.replace("\\", "/") for path in paths})
    commands: list[Command] = []
    for mode in modes:
        commands += lint_commands(changed, exists, since) if mode == "lint" else test_commands(changed, exists)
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
        branch = default_branch()
        since = f"origin/{branch}" if branch else None
        commands = plan(paths, modes, exists=lambda path: (ROOT / path).is_file(), since=since)
        if not commands:
            print(f"no {' or '.join(modes)} check to run: {why_nothing(paths)}", flush=True)
    return run_all(commands)


if __name__ == "__main__":
    sys.exit(main())
