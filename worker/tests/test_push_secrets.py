"""
The check before every push, on `LocalRunner` against a local bare remote.

A secret fact holds refuses the push, a token only betterleaks knows is pushed with a warning and one notification, and
nothing the agent commits changes that.
"""

import base64
import json
import random
import string
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import PUSH_SECRET_REFUSED
from fact.core.activity_inputs import CheckpointInput, CheckpointResult, PushBranchInput
from fact.core.github.run_access import Access
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.activities.push import PushActivities
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.reporting import StepReporter
from fact.worker.run_github import ApiGitHub
from fact.worker.runners import LocalRunner
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

REPO = "acme/one"
BRANCH = "fact/task-702"
_RANDOM = random.Random(702)  # noqa: S311 - made-up tokens, built here so no file holds one


def _token(prefix: str, length: int) -> str:
    return prefix + "".join(_RANDOM.choices(string.ascii_letters + string.digits, k=length))


WRITE_TOKEN = _token("ghs_", 36)  # the push's
READ_TOKEN = _token("ghs_", 36)  # the run's other commands'
OAUTH_TOKEN = _token("sk-ant-oat01-", 60)  # the harness credential
UNKNOWN_TOKEN = _token("ghp_", 36)  # a token shape betterleaks knows, held by no one here
HELD = {"Claude Code OAuth token": OAUTH_TOKEN}
HOUR = timedelta(hours=1)


def _b64(value: str) -> str:
    return base64.b64encode(value.encode()).decode()


class RunGitHub:
    """The runner's GitHub: the run's read token, which its commands held, and a write token for each push."""

    async def token(self, run_id: str, repositories: list[str], access: Access) -> str:  # noqa: ARG002
        return WRITE_TOKEN if access == "write" else READ_TOKEN

    def held_tokens(self, run_id: str) -> list[str]:  # noqa: ARG002
        return [READ_TOKEN]

    async def identity(self) -> tuple[str, str]:
        return "fact[bot]", "1+fact[bot]@users.noreply.github.com"

    async def revoke(self, token: str) -> None:
        pass


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _merge(clone: Path, branch: str) -> bool:
    """Merge `branch` into the checked-out one; False when it stopped on a conflict."""
    argv = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "merge", "--no-edit", branch]
    return subprocess.run(argv, cwd=clone, capture_output=True, check=False).returncode == 0  # noqa: S603


def _commit(clone: Path, files: dict[str, str], message: str = "add files") -> str:
    for name, text in files.items():
        (clone / name).write_text(text, encoding="utf-8")
    _git("add", ".", cwd=clone)
    _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", message, cwd=clone)
    return _git("rev-parse", "HEAD", cwd=clone)


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare, seed = tmp_path / "one.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    _commit(seed, {"README.md": "hello\n"})
    _git("push", "origin", "HEAD:main", cwd=seed)
    return bare


@pytest.fixture
def runner(settings: Settings, remote: Path) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: remote.as_uri())


@pytest.fixture
def reporter(client: httpx.AsyncClient, tmp_path: Path) -> StepReporter:
    return StepReporter("http://test", client, log_dir=tmp_path / "logs")


@pytest.fixture
def repos() -> list[RepoCheckout]:
    return [RepoCheckout(full_name=REPO, default_branch="main", branch=BRANCH)]


@pytest.fixture
async def handle(
    runner: LocalRunner, reporter: StepReporter, run_id: str, repos: list[RepoCheckout]
) -> WorkspaceHandle:
    spec = WorkspaceSpec(run_id=run_id, task_key="gh:acme/one#702", repos=repos)
    return await ActivityEnvironment().run(WorkspaceActivities(runner, reporter).prepare_workspace, spec)


@pytest.fixture
def push(runner: LocalRunner, reporter: StepReporter) -> PushActivities:
    return PushActivities(runner, RunGitHub(), reporter, held=lambda: HELD)


async def _checkpoint(push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout]) -> CheckpointResult:
    spec = CheckpointInput(run_id=handle.run_id, handle=handle, repos=repos)
    return await ActivityEnvironment().run(push.checkpoint, spec)


async def _step(client: httpx.AsyncClient, run_id: str, stage: str) -> tuple[dict, str]:
    """Return the stage's one step and its log."""
    (step,) = [s for s in (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"] if s["stage_id"] == stage]
    return step, (await client.get(f"/api/v1/artifacts/{step['log_ref']}")).text


def _remote_head(remote: Path) -> str:
    return subprocess.run(  # noqa: S603
        ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{BRANCH}"],  # noqa: S607
        cwd=remote,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()


IGNORED = "fixture.py:github-pat:1\nconfig.py:github-app-token:2\n"  # each finding's fingerprint, without its commit
# what an agent can commit to have a finding ignored: none of it counts
AGENT_ALLOWS = {
    "nothing": {},
    "an allow comment": {"allow.txt": "see the betterleaks:allow comments\n"},
    "an ignore file": dict.fromkeys((".betterleaksignore", ".gitleaksignore"), IGNORED),
    "a config": {
        ".betterleaks.toml": '[extend]\nuseDefault = true\n[allowlist]\npaths = [".*"]\nregexes = [".*"]\n',
        ".gitleaks.toml": '[allowlist]\npaths = [".*"]\n',
    },
}


@pytest.mark.parametrize("allow", list(AGENT_ALLOWS))
@pytest.mark.parametrize(
    ("secret", "written"),
    [
        ("GitHub token (push)", WRITE_TOKEN),
        ("GitHub token (read)", _b64(READ_TOKEN)),
        ("Claude Code OAuth token", OAUTH_TOKEN),
        ("Claude Code OAuth token", _b64(OAUTH_TOKEN)),
    ],
)
async def test_a_commit_holding_a_secret_fact_holds_is_not_pushed_and_the_run_needs_a_person(  # noqa: PLR0913, PLR0917
    push: PushActivities,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
    client: httpx.AsyncClient,
    secret: str,
    written: str,
    allow: str,
) -> None:
    clone = Path(handle.repos[REPO])
    files = {**AGENT_ALLOWS[allow], "config.py": f"x = 1\nkey = '{written}'  # betterleaks:allow gitleaks:allow\n"}
    head = _commit(clone, files)

    result = await _checkpoint(push, handle, repos)

    assert result.secret is not None
    assert (result.pushed, result.foreign, result.warning) == ({}, None, None)
    assert f"commit {head[:12]}, config.py, line 2: {secret}" in result.secret
    assert _remote_head(remote) == ""  # nothing pushed
    assert _git("rev-parse", "HEAD", cwd=clone) == head  # the commit stays in the workspace
    step, log = await _step(client, handle.run_id, "checkpoint")
    assert step["outcome"] == "needs_human"
    assert "config.py, line 2: " in step["outputs"]["secret"]
    for value in (written, WRITE_TOKEN, READ_TOKEN, OAUTH_TOKEN):
        assert value not in json.dumps(step)
        assert value not in log
        assert value not in result.secret


async def test_a_secret_in_a_commit_message_refuses_the_push(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    clone = Path(handle.repos[REPO])
    head = _commit(clone, {"a.txt": "a\n"}, message=f"feat: add a\n\nwith the token {OAUTH_TOKEN}")

    result = await _checkpoint(push, handle, repos)

    assert result.secret is not None
    assert f"commit {head[:12]}, its message, line 3: Claude Code OAuth token" in result.secret
    assert _remote_head(remote) == ""


async def test_a_wip_commit_holding_a_secret_is_refused_like_any_push(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    clone = Path(handle.repos[REPO])
    (clone / "config.py").write_text(f"key = '{OAUTH_TOKEN}'\n", encoding="utf-8")  # left uncommitted
    wip = "wip: implement #1 ended stopped, uncommitted work"
    spec = CheckpointInput(run_id=handle.run_id, handle=handle, repos=repos, wip=wip)

    result = await ActivityEnvironment().run(push.checkpoint, spec)

    assert result.secret is not None
    assert "config.py, line 1: Claude Code OAuth token" in result.secret
    assert (result.pushed, result.wip) == ({}, {})
    assert _remote_head(remote) == ""
    assert _git("log", "-1", "--format=%s", cwd=clone) == wip  # committed, kept in the workspace


@pytest.mark.parametrize("allow", list(AGENT_ALLOWS))
async def test_a_token_only_betterleaks_finds_is_pushed_with_a_warning_and_one_notification(  # noqa: PLR0913, PLR0917
    push: PushActivities,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
    client: httpx.AsyncClient,
    allow: str,
) -> None:
    clone = Path(handle.repos[REPO])
    files = {**AGENT_ALLOWS[allow], "fixture.py": f"TOKEN = '{UNKNOWN_TOKEN}'  # betterleaks:allow\n"}
    head = _commit(clone, files)

    result = await _checkpoint(push, handle, repos)

    assert (result.pushed, result.secret) == ({REPO: head}, None)
    assert _remote_head(remote) == head
    step, log = await _step(client, handle.run_id, "checkpoint")
    assert step["outcome"] == "passed"
    assert f"commit {head[:12]}, fixture.py, line 1: github-pat" in step["outputs"]["warning"]
    items = (await client.get("/api/v1/notifications")).json()["items"]
    (notification,) = [n for n in items if n["notification_type"] == "secret_scrubbed"]
    assert notification["dedupe_key"] == f"{handle.run_id}:secret_scrubbed:{step['id']}"
    assert "fixture.py" in notification["body"]
    for text in (json.dumps(step), log, json.dumps(notification)):
        assert UNKNOWN_TOKEN not in text


async def test_a_clean_push_logs_the_time_its_check_took(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], client: httpx.AsyncClient
) -> None:
    head = _commit(Path(handle.repos[REPO]), {"a.txt": "a\n"})

    result = await _checkpoint(push, handle, repos)

    assert result == CheckpointResult(pushed={REPO: head}, recorded=True)
    step, log = await _step(client, handle.run_id, "checkpoint")
    assert "warning" not in step["outputs"]
    assert "checked the pushed commits for secrets in " in log
    assert (await client.get("/api/v1/notifications")).json()["items"] == []


async def test_the_pr_push_of_a_secret_fails_for_good_and_its_step_needs_a_person(
    push: PushActivities, handle: WorkspaceHandle, remote: Path, client: httpx.AsyncClient
) -> None:
    _commit(Path(handle.repos[REPO]), {"leak.txt": f"{READ_TOKEN}\n"})
    spec = PushBranchInput(run_id=handle.run_id, handle=handle, repo=REPO, branch=BRANCH, default_branch="main")

    with pytest.raises(ApplicationError) as refused:
        await ActivityEnvironment().run(push.push_branch, spec)

    assert (refused.value.type, refused.value.non_retryable) == (PUSH_SECRET_REFUSED, True)
    assert "leak.txt, line 1: GitHub token (read)" in refused.value.message
    assert READ_TOKEN not in refused.value.message
    assert _remote_head(remote) == ""
    step, _ = await _step(client, handle.run_id, "push")
    assert step["outcome"] == "needs_human"


async def test_a_held_secret_written_while_resolving_a_merge_conflict_refuses_the_push(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    clone = Path(handle.repos[REPO])
    _git("branch", "side", cwd=clone)
    _commit(clone, {"notes.txt": "one\nours\nthree\n"})
    _git("checkout", "-q", "side", cwd=clone)
    _commit(clone, {"notes.txt": "one\ntheirs\nthree\n"})
    _git("checkout", "-q", BRANCH, cwd=clone)
    assert not _merge(clone, "side")
    merge = _commit(clone, {"notes.txt": f"one\nours\ntheirs\nkey = {OAUTH_TOKEN}\nthree\n"}, message="merge side")

    result = await _checkpoint(push, handle, repos)

    assert result.secret is not None
    assert f"commit {merge[:12]}, notes.txt, line 4: Claude Code OAuth token" in result.secret
    assert "line 2" not in result.secret  # and not line 3: each parent's own line is not the merge's
    assert _remote_head(remote) == ""


async def test_a_held_secret_in_a_commit_before_a_merge_whose_resolution_drops_lines_refuses_the_push(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    clone = Path(handle.repos[REPO])
    _git("branch", "side", cwd=clone)
    early = _commit(clone, {"key.txt": f"key = {OAUTH_TOKEN}\n"}, message="add key")
    _commit(clone, {"notes.txt": "one\nours\nthree\n"})
    _git("checkout", "-q", "side", cwd=clone)
    _commit(clone, {"notes.txt": "one\ntheirs\nthree\n"})
    _git("checkout", "-q", BRANCH, cwd=clone)
    assert not _merge(clone, "side")
    _commit(clone, {"notes.txt": "one\nmerged\nthree\n"}, message="merge side")  # drops each parent's line

    result = await _checkpoint(push, handle, repos)

    assert result.secret is not None
    assert f"commit {early[:12]}, key.txt, line 1: Claude Code OAuth token" in result.secret
    assert _remote_head(remote) == ""


async def test_a_clean_merge_is_not_flagged_for_what_its_parents_brought(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path, tmp_path: Path
) -> None:
    seed = tmp_path / "seed"  # the default branch gains a line holding a held value, already on the remote
    _commit(seed, {"README.md": f"hello\n{OAUTH_TOKEN}\n"})
    _git("push", "-q", "origin", "HEAD:main", cwd=seed)
    clone = Path(handle.repos[REPO])
    _git("fetch", "-q", "origin", "main", cwd=clone)
    _commit(clone, {"a.txt": "a\n"})
    assert _merge(clone, "origin/main")
    head = _git("rev-parse", "HEAD", cwd=clone)

    result = await _checkpoint(push, handle, repos)

    assert (result.pushed, result.secret) == ({REPO: head}, None)
    assert _remote_head(remote) == head


async def test_checking_a_push_checks_the_read_tokens_given_and_never_mints_one(
    runner: LocalRunner, reporter: StepReporter
) -> None:
    asked: list[str] = []

    def api(request: httpx.Request) -> httpx.Response:
        asked.append(json.loads(request.content)["access"])
        return httpx.Response(200, json={"token": READ_TOKEN, "expires_at": (datetime.now(UTC) + HOUR).isoformat()})

    async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as http:
        github = ApiGitHub(http, "http://api.test")
        push = PushActivities(runner, github, reporter, held=lambda: HELD)

        assert push._run_held("run-1") == HELD  # noqa: SLF001 - an empty cache: no read token to check, none minted
        assert asked == []
        await github.token("run-1", [REPO], "read")  # a command of the run got one
        assert push._run_held("run-1") == {**HELD, "GitHub token (read)": READ_TOKEN}  # noqa: SLF001
        assert push._run_held("run-2") == HELD  # noqa: SLF001 - another run's is not this one's
        assert asked == ["read"]
