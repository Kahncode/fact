"""The pool a registered project names, as the scheduler reads it: a home config kept briefly, the last pool kept."""

import pytest
from fact.api import pools
from fact.api.pools import read_member
from fact.api.project_home import HomeError
from fact.core.project_config import ProjectConfig, parse_project_config
from fact.core.settings import ProjectRef, Settings
from task_repo import PROJECT_YAML

REMOTE = ProjectRef(name="remote", home="acme/remote")  # no checkout: its config is read from GitHub


class _Home:
    """A fake home read: the config it returns, or the error it raises, counting the reads."""

    def __init__(self) -> None:
        self.reads = 0
        self.error: HomeError | None = None
        self.config = parse_project_config(PROJECT_YAML, ".fact/project.yaml")

    async def __call__(self, _settings: Settings, _ref: ProjectRef) -> ProjectConfig:
        self.reads += 1
        if self.error is not None:
            raise self.error
        return self.config


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch) -> _Home:
    fake = _Home()
    monkeypatch.setattr(pools, "project_settings", fake)
    return fake


async def test_a_home_config_is_read_once_per_ttl(
    settings: Settings, home: _Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [100.0]
    monkeypatch.setattr(pools.time, "monotonic", lambda: now[0])
    for _ in range(3):
        assert (await read_member(settings, REMOTE)).pool == "local"
    assert home.reads == 1
    now[0] += pools.HOME_TTL
    await read_member(settings, REMOTE)
    assert home.reads == 1 + 1  # read again once the TTL is over


async def test_an_unreadable_project_keeps_its_last_pool_and_its_tasks_are_held(
    settings: Settings, home: _Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [100.0]
    monkeypatch.setattr(pools.time, "monotonic", lambda: now[0])
    home.config = home.config.model_copy(update={"runner_pool": "docker"})
    assert (await read_member(settings, REMOTE)).pool == "docker"
    now[0] += pools.HOME_TTL  # the cached read expired
    home.error = HomeError("GitHub is down")
    got = await read_member(settings, REMOTE)
    assert (got.pool, got.incompatible) == ("docker", "cannot read its settings: GitHub is down")


async def test_a_project_never_read_is_on_no_pool(settings: Settings, home: _Home) -> None:
    home.error = HomeError("GitHub is down")
    got = await read_member(settings, REMOTE)
    assert got.pool == ""
    assert got.incompatible


def test_a_project_on_no_known_pool_counts_against_every_cap() -> None:
    found = [pools.Member("a", "local"), pools.Member("b", "docker"), pools.Member("c", pools.UNKNOWN, "unread")]
    assert [m.project for m in pools.counted(found, "local")] == ["a", "c"]
    assert [m.project for m in pools.in_pool(found, "local")] == ["a"]  # but its tasks are offered to none
