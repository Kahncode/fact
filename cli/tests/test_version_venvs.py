"""`fact runner` installs each fact version it follows as a venv of four packages, with no checkout of fact."""

import json
import os
import sys
import textwrap
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from fact.cli import drained_cleanup, relaunch, runner_credential, runner_follow, runner_run, version_venvs
from fact.cli import generations as cli_generations
from fact.cli.api_follow import ApiFollower
from fact.cli.dev_lock import try_lock
from fact.cli.processes import ChildSpec
from fact.cli.supervisor import Changes, Restarter
from fact.cli.use import PinError
from fact.core import generations
from fact.core.runner_auth import RUNNER_POOLS_VAR
from fact.core.settings import CONFIG_VAR, Settings, config_file, get_settings, reset_settings

OLD, NEW = "a" * 40, "b" * 40
CONFIG = "f" * 40
OLD_BUILD = f"{OLD[:12]}+{CONFIG}"
FOUR = ["fact-cli", "fact-worker", "fact-sdk", "fact-core"]

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake uv is a POSIX script")

# `uv venv` makes the venv; `uv pip install` writes what uv records of a git install: the commit, in direct_url.json
FAKE_UV = """\
#!{python}
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ["FAKE_UV_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
if args[0] == "venv":
    venv = Path(args[-1])
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").symlink_to(sys.executable)
    (venv / "lib" / "python3.15" / "site-packages").mkdir(parents=True)
else:
    venv = Path(args[args.index("--python") + 1]).parent.parent
    rev = args[-1].split("@")[-1].split("#")[0]
    commit = next(s for s in os.environ["FAKE_UV_SHAS"].split(",") if s.startswith(rev))
    info = venv / "lib" / "python3.15" / "site-packages" / "fact_cli-0.1.0.dist-info"
    info.mkdir(parents=True)
    (info / "direct_url.json").write_text(json.dumps({{"url": "git", "vcs_info": {{"vcs": "git", "commit_id": commit}}}}))
"""


@pytest.fixture
def uv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put a fake `uv` alone on PATH (no git, so nothing can clone fact); return its log of argvs."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "uv"
    script.write_text(textwrap.dedent(FAKE_UV.format(python=sys.executable)), encoding="utf-8")
    script.chmod(0o755)
    log = tmp_path / "uv.log"
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("FAKE_UV_LOG", str(log))
    monkeypatch.setenv("FAKE_UV_SHAS", f"{OLD},{NEW}")
    return log


def uv_calls(log: Path) -> list[list[str]]:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def test_a_version_named_by_its_build_id_is_installed_under_its_whole_sha(settings: Settings, uv: Path) -> None:
    version = version_venvs.install(settings, OLD[:12], str(uv.parent / "bin" / "uv"))

    assert version == version_venvs.version_dir(settings, OLD)
    assert version_venvs.ready(version)
    assert version_venvs.install(settings, OLD, "uv") == version  # found again: nothing installed twice
    assert [c[:2] for c in uv_calls(uv)] == [["venv", "--quiet"], ["pip", "install"]]
    assert not list(version_venvs.versions_dir(settings).glob(f"{version_venvs.STAGING_PREFIX}*"))


def test_a_version_uv_cannot_install_leaves_nothing_taken_for_it(settings: Settings, uv: Path) -> None:
    with pytest.raises(PinError):
        version_venvs.install(settings, "c" * 40, "uv")  # not a commit of the repository

    assert version_venvs.find(settings, "c" * 40) is None
    assert version_venvs.versions_dir(settings).joinpath(f"{version_venvs.STAGING_PREFIX}{'c' * 40}").exists()
    assert len(uv_calls(uv)) == 2  # noqa: PLR2004 - the venv, then the failed install


def test_an_install_going_on_elsewhere_keeps_its_staging_folder(settings: Settings, uv: Path) -> None:
    root = version_venvs.versions_dir(settings)
    staging = root / f"{version_venvs.STAGING_PREFIX}{OLD}"
    (staging / ".venv").mkdir(parents=True)  # the supervisor's install of the same commit, half done
    lock = root / version_venvs.LOCK_NAME
    lock.touch()
    with lock.open("r+b") as held:
        assert try_lock(held)
        with pytest.raises(PinError):
            version_venvs.install(settings, OLD, "uv", wait_s=0)

    assert (staging / ".venv").is_dir()
    assert not uv.exists()  # no uv run: nothing replaced under the other install


class Api:
    def __init__(self) -> None:
        self.sha, self.open = OLD, {OLD: [OLD_BUILD]}

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/version"
        found = [
            {
                "factory_sha": sha,
                "pinned": [
                    {"project": "acme", "build_id": b, "home_sha": "c" * 40, "config_version": CONFIG} for b in builds
                ],
            }
            for sha, builds in self.open.items()
        ]
        temporal = {"address": "temporal.example:40123", "server_name": "temporal.example", "ca_cert": "the CA"}
        body = {"fact_version": "0.1.0", "factory_sha": self.sha, "open": found, "temporal": temporal}
        return httpx.Response(200, json=body)


@pytest.fixture
def runner_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    config = tmp_path / "home" / "fact.yaml"  # the runner's own settings, outside any checkout
    config.parent.mkdir()
    config.write_text(
        f"data_dir: {(tmp_path / 'data').as_posix()}\napi:\n  url: http://api\nupgrade:\n  poll_seconds: 0.001\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(CONFIG_VAR, str(config))
    monkeypatch.setattr(runner_follow, "runs_from_checkout", lambda: False)  # an installed fact-cli
    reset_settings()
    yield runner_credential.with_credential(get_settings(), None, ["fact/docker"], ["fact_pool_secret"])
    reset_settings()


def test_a_runner_follows_the_api_to_a_version_of_four_packages_and_removes_a_drained_one(
    runner_settings: Settings, uv: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = runner_settings
    api, in_use = Api(), {("wf-acme", OLD_BUILD)}
    client = httpx.Client
    monkeypatch.setattr(
        runner_follow.httpx, "Client", lambda **kw: client(**kw, transport=httpx.MockTransport(api.handle))
    )
    monkeypatch.setattr(
        runner_follow.drainage, "versions_in_use", lambda _s, versions, **_kw: {v for v in versions if v in in_use}
    )
    monkeypatch.setattr(cli_generations, "CHECK_INTERVAL_S", 0.0)
    monkeypatch.setattr(relaunch, "CHECK_INTERVAL_S", 0.0)
    monkeypatch.setattr(drained_cleanup, "in_background", lambda work: work())  # each cleanup pass done at once
    now = [0.0]
    monkeypatch.setattr(runner_follow, "ApiFollower", partial(ApiFollower, clock=lambda: now[0]))
    supervised: dict[str, Any] = {}

    def run_all(specs: list[ChildSpec], _run_dir: object, chained: Restarter, _on_exit: object) -> int:
        def restarter() -> Changes | None:
            now[0] += 1.0  # past the follower's poll interval
            return chained()

        supervised["first"] = specs
        restarter()  # the API's open runs on OLD reach its record
        directory = generations.generations_dir(settings.data_dir)
        for generation in generations.all_generations(directory):
            generations.mark_started(directory, generation.id)  # as its runner does, through its start
        api.sha = NEW  # the API was deployed
        changes = restarter()
        assert changes is not None
        supervised["started"] = list(changes.start)
        os.utime(version_venvs.version_dir(settings, OLD), (0, 0))  # installed long ago: not one being installed
        api.open = {}  # OLD's last run ended: Temporal reports it drained
        in_use.clear()
        changes = restarter()
        supervised["stopped"] = list(changes.stop) if changes else []
        restarter()  # its workers exited: it goes
        return 0

    monkeypatch.setattr(runner_follow, "run_all", run_all)

    assert runner_follow.follow_api(settings, ["--slots", "2"]) == 0

    (first,) = supervised["first"]
    assert first.argv[0] == str(version_venvs.version_dir(settings, OLD) / ".venv" / "bin" / "python")
    (started,) = supervised["started"]
    new_venv = version_venvs.version_dir(settings, NEW)
    assert started.argv[0] == str(new_venv / ".venv" / "bin" / "python")
    assert started.argv[-2:] == ["--slots", "2"]
    assert started.env["FACT_FACTORY_SHA"] == NEW  # no checkout to read it from
    assert started.env[CONFIG_VAR] == str(config_file().resolve())  # the runner's settings, not the version's
    assert (
        started.env["FACT_TEMPORAL__ADDRESS"] == "temporal.example:40123"
    )  # what the API gave, none of it copied here
    assert started.env["FACT_TEMPORAL__SERVER_NAME"] == "temporal.example"
    assert (started.env["FACT_TEMPORAL__TLS"], started.env["FACT_TEMPORAL__JWT"]) == ("true", "true")
    assert Path(started.env["FACT_TEMPORAL__CA_CERT"]).read_text(encoding="utf-8") == "the CA"
    installs = [c for c in uv_calls(uv) if c[0] == "pip"]
    assert [[r.split(" @ ")[0] for r in c if " @ " in r] for c in installs] == [FOUR, FOUR]
    assert all(f"@{NEW}#subdirectory=" in r for r in installs[1] if " @ " in r)
    assert version_venvs.current_file(settings).read_text(encoding="utf-8").strip() == NEW

    assert any(name.endswith("-runner") for name in supervised["stopped"])  # OLD's worker stopped
    assert not version_venvs.version_dir(settings, OLD).exists()  # drained: its venv removed
    assert [g.factory for g in generations.all_generations(generations.generations_dir(settings.data_dir))] == [NEW]
    assert version_venvs.ready(new_venv)


def test_the_installed_fact_runs_the_runner_from_the_current_versions_venv(
    runner_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = runner_settings
    version = version_venvs.version_dir(settings, NEW)
    supervised: list[str] = []

    def supervise(*_a: object, **_k: object) -> int:  # with no version installed: here, until it installs one
        supervised.append("here")
        (version / ".venv" / "bin").mkdir(parents=True)
        (version / ".venv" / "bin" / "python").touch()
        marker = version / ".venv" / "lib" / "python3.15" / "site-packages" / version_venvs.MARKER
        marker.parent.mkdir(parents=True)
        marker.touch()
        version_venvs.set_current(settings, NEW)
        return relaunch.RESTART

    ran: list[tuple[list[str], dict[str, str]]] = []

    def run(argv: list[str], env: dict[str, str], **_: object) -> Any:  # noqa: ANN401
        ran.append((argv, env))
        return type("Done", (), {"returncode": 0})()

    monkeypatch.setattr(relaunch.subprocess, "run", run)
    monkeypatch.setattr(runner_run, "follow_api", supervise)

    assert runner_run.launch_runner(settings, ["--slots", "2"], None) == 0

    assert supervised == ["here"]
    ((argv, env),) = ran
    assert argv[:5] == [str(version / ".venv" / "bin" / "python"), "-m", "fact.cli.main", "runner", "--slots"]
    assert "--in-version" in argv
    assert "fact_pool_secret" not in argv  # the token goes in the environment
    assert '"token": "fact_pool_secret"' in env[RUNNER_POOLS_VAR]
    assert env[CONFIG_VAR] == str(config_file().resolve())
