"""
The check before every push, on `LocalRunner` against a local bare remote.

A secret fact holds refuses the push, a token only betterleaks knows is pushed with a warning and one notification, and
nothing the agent commits changes that.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from push_secrets_env by name
import base64
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import PUSH_SECRET_REFUSED
from fact.core.git_inputs import CheckpointInput, CheckpointResult, PushBranchInput
from fact.core.types import RepoCheckout, WorkspaceHandle
from fact.worker.activities.push import PushActivities
from fact.worker.reporting import StepReporter
from fact.worker.run_github import ApiGitHub
from fact.worker.runners import LocalRunner, local
from push_secrets_env import (
    BRANCH,
    HELD,
    HOUR,
    OAUTH_TOKEN,
    READ_TOKEN,
    REPO,
    UNKNOWN_TOKEN,
    WRITE_TOKEN,
    _checkpoint,
    _commit,
    _git,
    _remote_head,
    _step,
    handle,  # noqa: F401 - fixture
    push,  # noqa: F401 - fixture
    remote,  # noqa: F401 - fixture
    reporter,  # noqa: F401 - fixture
    repos,  # noqa: F401 - fixture
    runner,  # noqa: F401 - fixture
)
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment


def _b64(value: str) -> str:
    return base64.b64encode(value.encode()).decode()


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


@pytest.mark.parametrize(
    ("secret", "written", "allow"),
    [
        ("GitHub token (push)", WRITE_TOKEN, "nothing"),
        ("GitHub token (read)", _b64(READ_TOKEN), "nothing"),
        ("Claude Code OAuth token", _b64(OAUTH_TOKEN), "nothing"),
        *(("Claude Code OAuth token", OAUTH_TOKEN, allow) for allow in AGENT_ALLOWS),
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
    assert f"commit {head[:12]}, the commit message, line 3: Claude Code OAuth token" in result.secret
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
    assert "TOKEN =" not in notification["body"]  # commits are not scrubbed: their lines are never quoted
    assert notification["step_id"] == step["id"]
    for text in (json.dumps(step), log, json.dumps(notification)):
        assert UNKNOWN_TOKEN not in text


async def test_the_push_check_never_asks_for_validation_or_analysis(
    push: PushActivities,
    runner: LocalRunner,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Betterleaks would send what it finds to the credential's provider."""
    for name in ("BETTERLEAKS_VALIDATE", "BETTERLEAKS_ANALYZE"):
        monkeypatch.setenv(name, "true")
    spawned: list[tuple[list[str], dict[str, str]]] = []
    real = local.spawn

    async def spawn(argv: Sequence[str], cwd: Path, env: Mapping[str, str], **options: object) -> object:
        spawned.append((list(argv), dict(env)))
        return await real(argv, cwd, env, **options)

    monkeypatch.setattr(local, "spawn", spawn)
    head = _commit(Path(handle.repos[REPO]), {"fixture.py": f"TOKEN = '{UNKNOWN_TOKEN}'\n"})

    assert (await _checkpoint(push, handle, repos)).pushed == {REPO: head}

    binary = runner.fact_betterleaks().command[0]
    ((argv, env),) = [(argv, env) for argv, env in spawned if argv[0] == binary]
    assert not {"-v", "--validate", "-a", "--analyze"} & {argument.split("=")[0] for argument in argv}
    assert (env["BETTERLEAKS_VALIDATE"], env["BETTERLEAKS_ANALYZE"]) == ("false", "false")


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
