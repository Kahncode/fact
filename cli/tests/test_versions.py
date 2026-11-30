"""`fact versions` against the real API, and with the API down."""

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import httpx
import psutil
import pytest
from api_bridge import run_fact, serve_api
from fact.cli import api_client
from fact.cli import versions as versions_cli
from fact.cli.main import app
from fact.core import generations
from fact.core.enums import RunStatus
from fact.core.generations import Generation
from fact.core.models import Project, Run
from fact.core.settings import Settings
from typer.testing import CliRunner

OLD, NEW, STRAY = "a" * 40, "b" * 40, "c" * 40
HOME = "d" * 40
CONFIG = "e" * 40  # the git tree hash of its `.fact/`: the build id part
OLD_GEN = Generation(id=f"1-{OLD[:12]}", factory=OLD, projects={"fact": HOME}, configs={"fact": CONFIG})
NEW_GEN = Generation(id=f"2-{NEW[:12]}", factory=NEW, projects={"fact": HOME}, configs={"fact": CONFIG})


def _git(repo: Path, *args: str) -> str:
    argv = ["git", *args]
    return subprocess.run(argv, cwd=repo, check=True, capture_output=True, text=True).stdout.strip()  # noqa: S603


@pytest.fixture
def source_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Make a source tree whose `origin/main` is a commit other than every pin; return its SHA."""
    repo = tmp_path / "source"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "main")
    sha = _git(repo, "rev-parse", "HEAD")
    _git(repo, "update-ref", "refs/remotes/origin/main", sha)
    monkeypatch.setattr(versions_cli, "REPO_ROOT", repo)
    return sha


def _pins(settings: Settings) -> None:
    for sha in (OLD, NEW, STRAY):
        (settings.pinned_dir / "factory" / sha).mkdir(parents=True)
    (settings.pinned_dir / "current").write_text(f"{NEW}\n", encoding="utf-8")


def _generations(settings: Settings) -> None:
    for generation in (OLD_GEN, NEW_GEN):
        generations.write(generations.generations_dir(settings.data_dir), generation)
    me = psutil.Process()  # stands in for the old generation's control worker and runner
    run = settings.data_dir / "run"
    run.mkdir(parents=True, exist_ok=True)
    for role in ("control", "runner"):
        name = f"worker-{OLD_GEN.id}-{role}"
        record = {"role": name, "build": OLD, "pid": me.pid, "started": me.create_time(), "port": None, "command": []}
        (run / f"{name}.json").write_text(json.dumps(record), encoding="utf-8")


async def test_versions_shows_the_current_and_the_draining_generation_and_an_upgrade_due(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, source_tree: str
) -> None:
    _pins(settings)
    _generations(settings)
    old_version = f"{OLD[:12]}+{CONFIG}"

    async def drainage(versions: Sequence[tuple[str, str]]) -> dict[tuple[str, str], str]:
        return {v: "draining" if v[1] == old_version else "current" for v in versions}

    async with serve_api(settings, monkeypatch) as application:
        application.state.drainage = drainage
        async with application.state.sessions() as session:  # a run on the old generation, waiting for review
            project = Project(name="fact", home_repo="Kahncode/fact")
            session.add(project)
            await session.flush()
            session.add(
                Run(
                    workflow_id="run-1",
                    project_id=project.id,
                    task_key="gh:Kahncode/fact#1",
                    workflow_type="standard",
                    status=RunStatus.WAITING,
                    worker_version=old_version,
                )
            )
            await session.commit()
        result = await run_fact("versions")

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    pid = psutil.Process().pid
    new_rows, old_rows = [lines[1].split(), lines[2].split()], [lines[3].split(), lines[4].split()]  # newest first
    assert new_rows[0][:5] == ["*", NEW_GEN.id, NEW[:12], "control", "stopped"]
    assert new_rows[0][-2:] == ["current", "0"]
    assert new_rows[1] == ["runner", "stopped"]  # each generation's two processes, one per row
    assert old_rows[0][:5] == [OLD_GEN.id, OLD[:12], "control", "running", "(pid"]
    assert old_rows[0][-2:] == ["draining", "1"]
    assert old_rows[1] == ["runner", "running", "(pid", f"{pid})"]
    assert f"  pinned/factory/{STRAY}" in lines
    assert f"Current pin: {NEW}" in lines
    assert f"Upgrade due: origin/main is {source_tree}, pinned/current is {NEW}." in lines


def test_versions_with_the_api_down_prints_the_pins_on_disk(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, source_tree: str
) -> None:
    _pins(settings)

    def refuse(request: httpx.Request) -> httpx.Response:
        msg = "refused"
        raise httpx.ConnectError(msg, request=request)

    transport = httpx.MockTransport(refuse)
    monkeypatch.setattr(api_client, "make_client", lambda: httpx.Client(base_url=settings.api_url, transport=transport))
    result = CliRunner().invoke(app, ["versions"])

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0].startswith("The API is down")
    assert [line.strip() for line in lines[2:5]] == [f"pinned/factory/{sha}" for sha in (OLD, NEW, STRAY)]
    assert f"Current pin: {NEW}" in lines
    assert f"Upgrade due: origin/main is {source_tree}, pinned/current is {NEW}." in lines
