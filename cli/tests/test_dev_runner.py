"""`fact dev`'s runner starts once a pool and its token are there, and holds up no upgrade until then."""

from pathlib import Path

import pytest
from fact.cli.dev_runner import NO_POOLS, DevRunner
from fact.core import generations
from fact.core.dev_home_files import DEV_CHECKOUT_VAR
from fact.core.runner_auth import API_URL_VAR
from fact.core.settings import CONFIG_VAR, Settings


def test_the_runner_starts_by_itself_once_a_pool_and_its_token_are_there(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines: list[str] = []
    directory = generations.generations_dir(settings.data_dir)
    generation = generations.create(directory, "a" * 40)
    ready = DevRunner(settings, lines.append, tmp_path).prepare(generation)

    assert (ready(), ready()) == (None, None)
    assert lines == [NO_POOLS]  # said once, however often it is asked
    assert generations.started(directory, generation.id)  # no runner to wait for: `--follow` upgrades past it

    config = tmp_path / "with-a-pool.yaml"
    config.write_text("runner:\n  pools: [{pool: acme/docker, token_env: ACME_TOKEN, memory: 6g}]\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(config))
    assert ready() is None
    assert "acme/docker" in lines[-1]  # which pool lacks its token

    monkeypatch.setenv("ACME_TOKEN", "tok")
    # not its pools: they would win over the files it reads again, and a second pool would need a restart
    assert ready() == {API_URL_VAR: Settings().api_url, DEV_CHECKOUT_VAR: str(tmp_path)}
