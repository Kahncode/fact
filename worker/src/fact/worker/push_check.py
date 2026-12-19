"""
The check before every push (`docs/spec/secrets.md`, Pushes): no commit leaves the runner holding a secret fact holds.

`check_push(git, branch, held)` reads the commits a push of `branch` would send, those no remote-tracking branch of
`origin` has (`<branch> --not --remotes=origin`: past the remote branch's last known head, or every commit not on the
remote for a new branch), in two ways, through `Runner.exec` like every git command of fact's:

- **betterleaks** (`Runner.fact_betterleaks`: the host's pinned binary, or the read-only one of a `docker` sandbox)
  over that range in git mode, with fact's config in its environment (every other way of naming a config emptied),
  `--ignore-gitleaks-allow`, an empty file as its ignore file and the clone's git directory as what it scans (it reads
  an ignore file in that folder too, so never the worktree): a repository's `.betterleaks.toml`, `.betterleaksignore`
  or `betterleaks:allow` comment, all the agent's to write, change nothing. A finding is a rule's
  (`PushFinding.held` false): the push goes on with a warning (`fact.worker.reporting`).
- **The exact values** in `held` (the secrets the runner holds for the run, by name), each in its encoded forms
  (`fact.core.secrets.find_held`), in the lines the commits add (`git log -p -U0`) and in their messages. A merge's
  own changes are read as its combined diff (`--cc`: one column per parent), and only a line new to every parent counts,
  such as one written while resolving a conflict: a merge without conflicts adds nothing of its own, and what its
  parents brought is never its finding. (`--diff-merges=remerge` would read the same, but needs git 2.36, newer than
  some sandbox images ship.) A finding refuses the push (`fact.worker.git_push.PushSecretError`).

Each finding names the commit, the file and line (or the message's line) and the rule or the held secret, never the
value. A check that cannot run raises `PushCheckError`: nothing is pushed unchecked.
"""

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from fact.core import secrets
from fact.core.betterleaks import BetterleaksError
from fact.core.payload_text import cut_text
from fact.worker.runners.base import ExecExit, ExecLine
from fact.worker.runners.process import DROPPED_LINE
from fact.worker.runners.sandbox_git import TOKEN_ENV
from fact.worker.workspace_git import GIT_ENV, GIT_TIMEOUT_S, WorkspaceGit

COMMIT_PREFIX = "fact-commit "
# every message line indented by one space (`%w`), so no line of a message reads as the next commit's header
LOG_ARGS = (
    "-c", "core.quotePath=false", "log", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames",
    "--unified=0", f"--format={COMMIT_PREFIX}%H%n%w(0,1,1)%B", "-p", "--cc",
)  # fmt: skip
CONFIG_ENV = "BETTERLEAKS_CONFIG_TOML"  # fact's config, as text
OTHER_CONFIG_ENV = ("BETTERLEAKS_CONFIG", "GITLEAKS_CONFIG", "GITLEAKS_CONFIG_TOML")  # emptied: each would win over it
# `@@ -a,b +c,d @@`, or a merge's combined `@@@ -a,b -c,d +e,f @@@` (one `@` and one `-` range more per parent)
_HUNK = re.compile(r"^(@@+) ((?:-\d+(?:,\d+)? )+)\+(\d+)(?:,(\d+))? \1")
_RANGE = re.compile(r"-\d+(?:,(\d+))?")
_DIFF = ("diff --git ", "diff --cc ", "diff --combined ")


class PushCheckError(RuntimeError):
    """The pushed commits could not be checked."""


@dataclass(frozen=True)
class PushFinding:
    """A secret in a pushed commit: in `file` at `line`, or line `line` of its message (`file` None)."""

    commit: str
    file: str | None
    line: int
    secret: str  # the held secret's name, or betterleaks' rule
    held: bool = False

    def __str__(self) -> str:  # noqa: D105
        where = f"{self.file}, line {self.line}" if self.file is not None else f"its message, line {self.line}"
        return f"commit {self.commit[:12]}, {where}: {self.secret}"


@dataclass(frozen=True)
class PushCheck:
    """What the check found: `held` refuses the push, `rules` (betterleaks' alone) warns; `seconds` it took."""

    held: tuple[PushFinding, ...]
    rules: tuple[PushFinding, ...]
    seconds: float


def pushed_range(branch: str) -> list[str]:
    """Return the revisions a push of `branch` sends: its commits no remote-tracking branch of `origin` has."""
    return [f"refs/heads/{branch}", "--not", "--remotes=origin"]


async def check_push(
    git: WorkspaceGit, branch: str, held: secrets.Held, revisions: list[str] | None = None
) -> PushCheck:
    """
    Check the commits a push of `branch` would send (module docstring); `PushCheckError` when it cannot.

    `revisions` names other commits to check instead, such as a dry run's since its base (`fact.worker.activities.result`).
    """
    started = time.monotonic()
    revisions = revisions if revisions is not None else pushed_range(branch)
    rules = await _betterleaks(git, revisions)
    found = await _held(git, revisions, held)
    return PushCheck(held=tuple(found), rules=tuple(rules), seconds=time.monotonic() - started)


async def _betterleaks(git: WorkspaceGit, revisions: list[str]) -> list[PushFinding]:
    try:
        tool = git.runner.fact_betterleaks()
        config = secrets.CONFIG.read_text(encoding="utf-8")
    except (BetterleaksError, OSError) as exc:
        msg = f"betterleaks cannot run here: {exc}"
        raise PushCheckError(msg) from exc
    argv = [
        *tool.command, "git", f"--log-opts={' '.join(revisions)}", "--ignore-gitleaks-allow",
        "--gitleaks-ignore-path", tool.null, "--report-format", "json", "--report-path", "-", "--exit-code", "0",
        "--no-banner", "--no-color", "--log-level", "error", await _git_dir(git),
    ]  # fmt: skip
    # no read token for it (`TOKEN_ENV` given), and fact's config the only one it can find
    env = {**GIT_ENV, **tool.env, TOKEN_ENV: "", **dict.fromkeys(OTHER_CONFIG_ENV, ""), CONFIG_ENV: config}
    out: list[str] = []
    err: list[str] = []
    code = -1
    stream = git.runner.exec(git.handle, argv, git.worktree, env, GIT_TIMEOUT_S, merge_stderr=False)
    async for item in stream:
        if isinstance(item, ExecLine):
            (err if item.stderr else out).append(item.text)
        elif isinstance(item, ExecExit):
            code = item.exit_code
    if code != 0:
        msg = f"betterleaks exited {code}: {cut_text(' '.join(err), secrets.STDERR_MAX_BYTES)}"
        raise PushCheckError(msg)
    try:
        return [_rule_finding(found) for found in json.loads("\n".join(out) or "[]") or []]
    except (ValueError, KeyError, TypeError) as exc:
        msg = f"betterleaks wrote a report fact cannot read: {type(exc).__name__}"
        raise PushCheckError(msg) from exc


async def _git_dir(git: WorkspaceGit) -> str:
    """
    Return the clone's git directory, the folder betterleaks scans.

    Never the worktree: betterleaks reads a `.betterleaksignore` in the folder it scans whatever its ignore path says,
    and the worktree holds the files the agent committed.
    """
    code, lines = await git("rev-parse", "--absolute-git-dir")
    if code != 0 or not lines:
        msg = f"git rev-parse --absolute-git-dir failed ({code})"
        raise PushCheckError(msg)
    return lines[0].strip()


def _rule_finding(found: dict[str, Any]) -> PushFinding:
    """One betterleaks finding by its commit, file, line and rule: its `Secret` and `Match` are never read."""
    return PushFinding(str(found["Commit"]), str(found["File"]), int(found["StartLine"]), str(found["RuleID"]))


async def _held(git: WorkspaceGit, revisions: list[str], held: secrets.Held) -> list[PushFinding]:
    code, lines = await git(*LOG_ARGS, *revisions)
    if code != 0:  # its output is the commits' content: never repeated
        msg = f"git log of the pushed commits failed ({code})"
        raise PushCheckError(msg)
    texts, places = added_texts(lines)
    found = secrets.find_held("\n".join(texts), held)
    unique = dict.fromkeys(PushFinding(*places[f.line - 1], secret=str(f.held), held=True) for f in found)
    return list(unique)


def added_texts(lines: list[str]) -> tuple[list[str], list[tuple[str, str | None, int]]]:
    """
    Read `git log` with `LOG_ARGS`: each message line and added line, with where it is (commit, file or None, line).

    `PushCheckError` on a line the runner dropped as too long, which could not be checked.
    """
    reader = _LogReader()
    for line in lines:
        if line == DROPPED_LINE:
            msg = "a line of the pushed commits is too long to check"
            raise PushCheckError(msg)
        reader.feed(line)
    return reader.texts, reader.places


@dataclass
class _LogReader:
    texts: list[str] = field(default_factory=list)
    places: list[tuple[str, str | None, int]] = field(default_factory=list)
    commit: str = ""
    file: str | None = None
    in_diff: bool = False
    message_line: int = 0
    new_line: int = 0
    new_left: int = 0  # lines of the hunk being read still to come: of the result, and of each parent
    old_left: list[int] = field(default_factory=list)

    def feed(self, line: str) -> None:
        if self.new_left or any(self.old_left):  # in a hunk (no context at -U0, a merge's aside), `\ No newline`
            self._hunk_line(line)
        elif line.startswith(COMMIT_PREFIX):
            self.commit, self.file, self.in_diff = line.removeprefix(COMMIT_PREFIX).strip(), None, False
            self.message_line = 0
        elif not self.in_diff and line.startswith(" "):
            self.message_line += 1
            self._add(line[1:], None, self.message_line)
        elif line.startswith(_DIFF):
            self.in_diff, self.file = True, None
        elif self.in_diff:
            self._header_line(line)

    def _hunk_line(self, line: str) -> None:
        """
        Read a hunk's line: one column per parent (one for a commit), each `+` (not in that parent), `-` or ` `.

        A line with a `-` is in the parents whose column is `-` alone (a space there is not in that parent); any other
        is the result's, in the parents whose column is a space, and added by this commit only when every column is `+`
        (a merge's line from one parent is that parent's, read in its own commit).
        """
        columns = line[: len(self.old_left)]
        if len(columns) < len(self.old_left) or not set(columns) <= {"+", "-", " "}:
            return  # `\ No newline at end of file`
        removed = "-" in columns
        for parent, column in enumerate(columns):
            if column == ("-" if removed else " "):
                self.old_left[parent] = max(self.old_left[parent] - 1, 0)
        if not removed:
            if columns == "+" * len(columns):
                self._add(line[len(columns) :], self.file, self.new_line)
            self.new_line, self.new_left = self.new_line + 1, self.new_left - 1

    def _header_line(self, line: str) -> None:
        if line.startswith("+++ "):
            path = line[4:].rstrip("\t")
            self.file = path.removeprefix("b/") if path != "/dev/null" else None
        elif hunk := _HUNK.match(line):
            self.old_left = [int(old.group(1) or "1") for old in _RANGE.finditer(hunk.group(2))]
            self.new_line, self.new_left = int(hunk.group(3)), int(hunk.group(4) or "1")

    def _add(self, text: str, file: str | None, line: int) -> None:
        self.texts.append(text)
        self.places.append((self.commit, file, line))
