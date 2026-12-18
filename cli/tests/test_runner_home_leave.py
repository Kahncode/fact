"""`fact runner leave` and `uninstall`: the pools of this machine's runner leave its runner home, their tokens revoked."""

# ruff: noqa: F811 - the tests take the fixtures imported from runner_home_fakes by name

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fact.cli import runner_home_commands
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.main import app
from fact.core.runner_home import HEARTBEATS_SUBDIR
from runner_home_fakes import (
    TOKENS,
    FakeService,
    StandInApi,
    _config,
    _join,
    api,  # noqa: F401 - fixture
    home,  # noqa: F401 - fixture
    service,  # noqa: F401 - fixture
    started,  # noqa: F401 - fixture
)
from typer.testing import CliRunner


@pytest.mark.usefixtures("started")
def test_leave_revokes_the_pools_token_through_the_api_and_removes_it(home: Path, api: StandInApi) -> None:
    _join("--pool", "acme/docker", "--token", "tok-acme")
    _join("--pool", "beta/box", "--token", "tok-beta")

    result = CliRunner().invoke(app, ["runner", "leave", "acme/docker"])

    assert result.exit_code == 0, result.output
    assert api.revoked == ["tok-acme"]
    assert [e["pool"] for e in _config(home)["runner"]["pools"]] == ["beta/box"]
    env = (home / ".env").read_text(encoding="utf-8")
    assert "tok-acme" not in env
    assert "FACT_POOL_TOKEN_2=tok-beta" in env
    again = CliRunner().invoke(app, ["runner", "leave", "acme/docker"])
    assert again.exit_code == 1


@pytest.mark.usefixtures("started")
def test_leave_refuses_while_the_pool_has_runs_unless_forced(
    home: Path, api: StandInApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    _join("--pool", "acme/docker", "--token", "tok-acme")
    beat = {
        "sent_at": datetime.now(UTC).isoformat(),
        "ok": True,
        "machine_id": "pc",
        "pools": [{"pool": "acme/docker", "slots": 1, "runs": ["r-1"]}],
    }
    (home / HEARTBEATS_SUBDIR).mkdir(parents=True)
    (home / HEARTBEATS_SUBDIR / "source.json").write_text(json.dumps(beat), encoding="utf-8")
    monkeypatch.setattr(
        runner_home_commands, "wait_dropped", lambda *_a, **_k: None
    )  # the runner would drop it at its read
    lock = DevLock(home / LOCK_NAME)
    lock.acquire()
    try:
        refused = CliRunner().invoke(app, ["runner", "leave", "acme/docker"])
        assert refused.exit_code == 1
        assert "r-1" in refused.output
        assert "--force" in refused.output
        assert api.revoked == []
        assert [e["pool"] for e in _config(home)["runner"]["pools"]] == ["acme/docker"]

        forced = CliRunner().invoke(app, ["runner", "leave", "acme/docker", "--force"])
    finally:
        lock.release()
    assert forced.exit_code == 0, forced.output
    assert "ends its 1 run(s) going on (r-1)" in forced.output
    assert "Waiting for the runner to drop acme/docker...\n" in forced.output
    assert api.revoked == ["tok-acme"]


@pytest.mark.usefixtures("started")
def test_uninstall_removes_the_service_revokes_every_token_and_deletes_the_home_once_confirmed(
    home: Path, api: StandInApi, service: FakeService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(TOKENS, "tok-orphan", "acme/docker")
    _join("--pool", "acme/docker", "--token", "tok-acme")
    _join("--pool", "beta/box", "--token", "tok-beta")
    with (home / ".env").open("a", encoding="utf-8") as env:  # a token a failed `leave` kept, its entry gone
        env.write("FACT_POOL_TOKEN_9=tok-orphan\n")

    declined = CliRunner().invoke(app, ["runner", "uninstall"], input="n\n")

    assert declined.exit_code == 0, declined.output
    assert service.calls[-1] == "uninstall"
    assert sorted(api.revoked) == ["tok-acme", "tok-beta", "tok-orphan"]
    assert home.is_dir()  # kept: the person said no
    assert _config(home)["runner"]["pools"] == []  # nothing revoked is left in it
    assert "Last step" in declined.output
    assert "uv tool uninstall fact-cli" in declined.output

    confirmed = CliRunner().invoke(app, ["runner", "uninstall"], input="y\n")
    assert confirmed.exit_code == 0, confirmed.output
    assert not home.exists()
