"""A harness's login in a run's container, against real Docker: read and refreshed there, the same in the next one."""

# ruff: noqa: F811 - the tests take the fixtures imported from docker_runner_fixtures by name

from pathlib import Path

import pytest
from docker_env import needs_docker
from docker_runner_fixtures import (
    _out,
    _spec,
    fake_app,  # noqa: F401 - fixture
    image,  # noqa: F401 - fixture
    run_id,  # noqa: F401 - fixture
    runner,  # noqa: F401 - fixture
)
from fact.core.runner_home import DATA_DIR_VAR
from fact.worker.runners import DockerRunner

pytestmark = [needs_docker, pytest.mark.timeout(300)]  # the first test builds the image

# what a refresh does: a new file of the container's user alone takes the login's place, its lock beside it
REFRESH = 'cat "$0" && printf second > "$0.new" && chmod 600 "$0.new" && mv "$0.new" "$0" && : > "$0.lock"'


async def test_a_refresh_in_one_container_is_read_in_the_next(
    runner: DockerRunner, run_id: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(DATA_DIR_VAR, str(tmp_path / "home"))
    login = tmp_path / "home" / "codex" / "auth.json"
    login.parent.mkdir(parents=True, mode=0o700)
    login.write_text("first", encoding="utf-8")
    login.chmod(0o600)  # this account's alone, which is not always the container's user

    first = await runner.prepare(_spec(run_id))
    assert await _out(runner, first, "sh", "-c", REFRESH, await runner.login_file(first, login)) == "first"
    await runner.teardown(first)

    second = await runner.prepare(_spec(run_id))
    assert await _out(runner, second, "cat", await runner.login_file(second, login)) == "second"
