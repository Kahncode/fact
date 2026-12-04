"""
A runner holding no GitHub App key runs a run's workspace steps with tokens from the API, and none reaches Temporal.

The runner's activities are the ones `fact runner` registers (`factory_activities`, its `workspace` zone) on a
`LocalRunner`, with `ApiGitHub` against the real API, whose App is a fake minting a recognisable token. A small
workflow prepares the workspace, pushes the task branch and tears it down; then the run's whole history is searched.
"""

import base64
import subprocess
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fact.core.activity_contract import PREPARE_WORKSPACE, PUSH_BRANCH, TEARDOWN_WORKSPACE
from fact.core.activity_inputs import PushBranchInput
from fact.core.github import BotIdentity, GitHubAppConfigError, Installation, InstallationToken
from fact.core.github import app as github_app
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.activity_workers import by_zone
from fact.worker.run_github import ApiGitHub, api_github
from fact.worker.runners import LocalRunner
from fact.worker.version_workers import factory_activities
from standard_env import OPTIONS
from temporal_env import time_skipping_env
from temporalio import workflow
from temporalio.client import WorkflowHandle
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

REPO = "Kahncode/fact"  # the test project's repository (`.fact/project.yaml`)
BRANCH = "fact/task-111"
TOKEN = "ghs_runner_token_never_in_temporal_7c1e"  # noqa: S105 - a fake, looked for where it must never be
QUEUE = "runner-docker-m1"
STEP = timedelta(seconds=60)


class FakeApp:
    """The API's GitHub App: records each token it mints."""

    def __init__(self) -> None:
        self.minted: list[tuple[list[str], dict[str, str]]] = []

    async def repositories_token(
        self, full_names: list[str], permissions: dict[str, str], **_: object
    ) -> InstallationToken:
        self.minted.append((list(full_names), dict(permissions)))
        return InstallationToken(TOKEN, datetime.now(UTC) + timedelta(hours=1), Installation(7, "Kahncode"))

    async def bot_identity(self) -> BotIdentity:
        return BotIdentity(slug="fact", name="fact[bot]", email="7+fact[bot]@users.noreply.github.com")


@workflow.defn(name="runner-token-run", sandboxed=False)
class TokenRun:
    @workflow.run
    async def run(self, spec: WorkspaceSpec) -> str:
        options = {"start_to_close_timeout": STEP, "retry_policy": RetryPolicy(maximum_attempts=1)}
        handle = await workflow.execute_activity(
            PREPARE_WORKSPACE, spec, result_type=WorkspaceHandle, task_queue=QUEUE, **options
        )
        push = PushBranchInput(
            run_id=spec.run_id, handle=handle, repo=REPO, branch=handle.branches[REPO], default_branch="main"
        )
        sha = await workflow.execute_activity(PUSH_BRANCH, push, result_type=str, task_queue=QUEUE, **options)
        await workflow.execute_activity(TEARDOWN_WORKSPACE, handle, task_queue=QUEUE, **options)
        return sha


def _history_text(node: object) -> str:
    """Every string of a history, each payload's `data` decoded from base64 as well."""
    if isinstance(node, dict):
        return "\n".join(_history_text(v) for v in node.values()) + "".join(
            "\n" + base64.b64decode(v).decode("utf-8", "replace")
            for k, v in node.items()
            if k == "data" and isinstance(v, str)
        )
    if isinstance(node, list):
        return "\n".join(_history_text(v) for v in node)
    return str(node)


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    (seed / "README.md").write_text("hello\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", "init", cwd=seed)
    _git("push", "origin", "HEAD:main", cwd=seed)
    return bare


async def test_a_runner_without_the_app_key_runs_and_no_token_reaches_temporal(
    settings: Settings, client: httpx.AsyncClient, run_id: str, remote: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert settings.github_app_private_key_path is None
    assert settings.github_app_private_key is None
    app = FakeApp()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: app)  # the API's App, not the runner's
    run_github = await api_github(client, "http://test")
    assert isinstance(run_github, ApiGitHub)
    handle, sha = await _run_workspace(settings, client, run_id, remote, run_github)

    assert _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remote) == sha
    assert app.minted == [  # from the API: the push's token, then the run's read token its commits are checked for
        ([REPO], {"contents": "write", "workflows": "write"}),
        ([REPO], {"contents": "read"}),
    ]
    history = _history_text((await handle.fetch_history()).to_json_dict())
    assert BRANCH in history  # the search reads the payloads: the push's input names the branch
    assert TOKEN not in history


async def test_a_runner_pushes_without_a_token_when_the_api_has_no_app(
    settings: Settings, client: httpx.AsyncClient, run_id: str, remote: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_app(_settings: object = None) -> object:
        msg = "no GitHub App configured"
        raise GitHubAppConfigError(msg)

    monkeypatch.setattr(github_app, "shared_app", no_app)
    run_github = await api_github(client, "http://test")
    assert run_github is None
    _handle, sha = await _run_workspace(settings, client, run_id, remote, run_github)

    assert _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remote) == sha


async def _run_workspace(
    settings: Settings, client: httpx.AsyncClient, run_id: str, remote: Path, run_github: ApiGitHub | None
) -> tuple[WorkflowHandle[TokenRun, str], str]:
    """Prepare, push and tear down the run's workspace on the runner's activities; the workflow and the commit pushed."""
    runner = LocalRunner(settings, remote_url=lambda _name: remote.as_uri(), github=run_github).on_pool("docker", "m1")
    activities = by_zone(factory_activities(settings, client, runner, None, run_github=run_github))["workspace"]
    env = await time_skipping_env()
    spec = WorkspaceSpec(
        run_id=run_id,
        task_key="gh:Kahncode/fact#111",
        repos=[RepoCheckout(full_name=REPO, default_branch="main", branch=BRANCH)],
    )
    worker = Worker(
        env.client,
        task_queue=QUEUE,
        workflows=[TokenRun],
        activities=activities,
        workflow_runner=UnsandboxedWorkflowRunner(),
        **OPTIONS,
    )
    async with worker:
        handle = await env.client.start_workflow(TokenRun.run, spec, id=f"tokens-{uuid.uuid4()}", task_queue=QUEUE)
        sha = await handle.result()
    return handle, sha


@pytest.mark.parametrize("status", [403, 409])
async def test_a_refused_token_is_not_retried(status: int) -> None:
    def refuse(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"detail": "refused"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as http:
        with pytest.raises(ApplicationError) as raised:
            await ApiGitHub(http, "http://api.test").token("run-1", [REPO], "write")
    assert raised.value.non_retryable


async def test_another_failure_is_left_to_the_retry_policy() -> None:
    def unavailable(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"detail": "GitHub is down"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(unavailable)) as http:
        with pytest.raises(httpx.HTTPStatusError):
            await ApiGitHub(http, "http://api.test").token("run-1", [REPO], "write")
