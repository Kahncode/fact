"""`fact dev`'s runner serves the factory's pools with pool tokens `fact dev` keeps, never the factory's credential."""

import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fact.cli.dev_pool_tokens import DevPoolTokens
from fact.core.runner_auth import RUNNER_POOLS_VAR
from fact.core.settings import CONFIG_VAR, Settings, get_settings, reset_settings

SERVICE = "dev-local-token"


class StandInApi:
    """Makes `_factory` pool tokens with `fact dev`'s credential and takes each until it is revoked."""

    def __init__(self) -> None:
        self.valid: set[str] = set()
        self.made = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        bearer = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if request.method == "POST" and request.url.path == "/api/v1/pools/_factory/docker/tokens":
            if bearer != SERVICE:
                return httpx.Response(403)
            self.made += 1
            token = f"fact_pool_{self.made}"
            self.valid.add(token)
            return httpx.Response(201, json={"token": token})
        if request.method == "GET" and request.url.path == "/api/v1/runner/projects":
            return httpx.Response(200, json=[]) if bearer in self.valid else httpx.Response(401)
        return httpx.Response(404)


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """Load the factory's `docker` pool, with `fact.yaml`'s `runner.pools` entry saying how `fact dev`'s runner runs it."""
    config = tmp_path / "fact.yaml"
    config.write_text(
        f"data_dir: {(tmp_path / 'data').as_posix()}\n"
        f"service_token: {SERVICE}\n"
        "pools: [{name: docker, max_concurrent_runs: 3}]\nfactory: {runner_pool: docker}\n"
        "runner:\n  pools: [{pool: _factory/docker, type: docker, slots: 3, memory: 8g}]\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield get_settings()
    reset_settings()


def _pools(env: dict[str, str] | None) -> list[dict]:
    assert env is not None
    return json.loads(env[RUNNER_POOLS_VAR])


def test_the_same_token_serves_the_factorys_pool_across_starts_as_fact_yaml_runs_it(settings: Settings) -> None:
    api = StandInApi()

    first = _pools(DevPoolTokens(settings, transport=httpx.MockTransport(api)).runner_env())
    again = _pools(DevPoolTokens(settings, transport=httpx.MockTransport(api)).runner_env())  # `fact dev` restarted

    assert api.made == 1
    assert first == again
    (entry,) = first
    assert (entry["pool"], entry["token"], entry["type"], entry["slots"], entry["memory"]) == (
        "_factory/docker",
        "fact_pool_1",
        "docker",
        3,
        "8g",
    )


def test_a_token_the_api_refuses_is_replaced_and_kept(settings: Settings) -> None:
    api = StandInApi()
    tokens = DevPoolTokens(settings, transport=httpx.MockTransport(api))
    tokens.runner_env()
    api.valid.clear()  # revoked, or the database was reset

    (entry,) = _pools(tokens.runner_env())
    (kept,) = _pools(tokens.runner_env())

    assert (entry["token"], kept["token"], api.made) == ("fact_pool_2", "fact_pool_2", 2)


def test_the_runner_waits_while_the_api_makes_no_token(settings: Settings) -> None:
    lines: list[str] = []
    down = httpx.MockTransport(lambda _request: httpx.Response(503))

    assert DevPoolTokens(settings, lines.append, transport=down).runner_env() is None
    assert lines == [
        "runner waits for the factory's pool tokens: the API answered 503 making a token of _factory/docker: "
    ]
