"""A runner tells the API which version it serves, once it is current, with the tokens of the pools it serves by then."""

import json
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from fact.cli.api_follow import ApiFollower, ApiVersion
from fact.cli.generations import Generations
from fact.cli.upgrade_served import SERVED_PATH, UpgradeServed, credential
from fact.core.runner_auth import POOL_TOKENS_HEADER, serves_a_pool
from fact.core.runner_home import DATA_DIR_VAR
from fact.core.runner_home_files import Home
from fact.core.settings import CONFIG_VAR, Settings, get_settings, reset_settings
from follow_fakes import HOME, NEW, Clock, make_workers, prepare, started


class Api:
    """The served route: each call's factory SHA; it answers `status`."""

    def __init__(self) -> None:
        self.told: list[str] = []
        self.status = 204

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == SERVED_PATH
        self.told.append(json.loads(request.content)["factory_sha"])
        return httpx.Response(self.status)


def _served(
    settings: Settings, workers: Generations, api: Api, log: Callable[[str], None]
) -> tuple[ApiFollower, Clock, UpgradeServed]:
    clock = Clock()
    follower = ApiFollower(
        settings,
        read=lambda: ApiVersion(NEW, "0.1.0", ()),
        prepare=lambda sha: prepare(settings, sha),
        workers=workers,
        log=log,
        clock=clock,
    )
    http = httpx.Client(base_url="http://api", transport=httpx.MockTransport(api))
    served = UpgradeServed(
        settings,
        http=http,
        headers=lambda: {"Authorization": "Bearer t"},
        follower=follower,
        workers=workers,
        log=log,
        clock=clock,
    )
    return follower, clock, served


def test_the_api_hears_its_version_is_served_only_once_its_runner_is_through_its_start(
    settings: Settings, tmp_path: Path
) -> None:
    api, lines = Api(), list[str]()
    workers = make_workers(settings, tmp_path / "run")  # OLD, started
    follower, clock, served = _served(settings, workers, api, lines.append)

    def poll() -> None:
        clock.now += settings.upgrade.poll_seconds
        follower()
        served()

    poll()  # the API runs NEW: its generation is added
    poll()
    assert api.told == []  # NEW's runner has not made its versions current yet

    started(workers, {"acme": HOME})
    api.status = 503
    poll()
    assert api.told == [NEW]
    assert "503" in lines[-1]
    api.status = 204
    poll()
    assert api.told == [NEW, NEW]  # a call that failed is made again, and so is every check's


@pytest.fixture
def joined(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Home]:
    """Make a runner home this process's settings, as a joined runner's."""
    home = Home(tmp_path / "home")
    monkeypatch.setenv(CONFIG_VAR, str(home.config))
    monkeypatch.setenv(DATA_DIR_VAR, str(home.folder))
    reset_settings()
    yield home
    reset_settings()


def _serve(home: Home, tokens: dict[str, str]) -> None:
    for name, token in tokens.items():
        home.set_env(f"TOKEN_{name.upper()}", token)
    entries = [{"pool": f"{name}/docker", "token_env": f"TOKEN_{name.upper()}"} for name in tokens]
    home.write({"api": {"url": "http://api"}, "runner": {"pools": entries}})


def test_a_pool_joined_or_left_since_the_start_changes_the_tokens_the_api_is_told_with(joined: Home) -> None:
    _serve(joined, {"acme": "tok-a"})
    headers = credential(get_settings(), "pc")
    assert headers()["Authorization"] == "Bearer tok-a"

    _serve(joined, {"acme": "tok-a", "beta": "tok-b"})
    assert (headers()["Authorization"], headers()[POOL_TOKENS_HEADER]) == ("Bearer tok-a", "tok-b")

    joined.config.write_text("runner: [", encoding="utf-8")  # a hand edit half done
    assert headers()[POOL_TOKENS_HEADER] == "tok-b"

    _serve(joined, {"beta": "tok-b"})
    assert headers()["Authorization"] == "Bearer tok-b"
    assert POOL_TOKENS_HEADER not in headers()

    _serve(joined, {})  # its last pool left: no call of its own until one is joined
    assert not serves_a_pool(headers())
