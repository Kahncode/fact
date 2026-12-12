"""
The pools a registered project declares, as the scheduler reads them: a home config kept briefly, the last pool kept.

Every pool is keyed by its owner: `remote/local`, never a bare `local` another project's runs share.
"""

import pytest
from fact.api import pools
from fact.api.pools import read_member
from fact.api.project_home import HomeError
from fact.core.project_config import ProjectConfig, parse_project_config, project_pools
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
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
        assert (await read_member(settings, REMOTE)).pool == "remote/local"
    assert home.reads == 1
    now[0] += pools.HOME_TTL
    await read_member(settings, REMOTE)
    assert home.reads == 1 + 1  # read again once the TTL is over


async def test_an_unreadable_project_keeps_its_last_pool_and_its_tasks_are_held(
    settings: Settings, home: _Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [100.0]
    monkeypatch.setattr(pools.time, "monotonic", lambda: now[0])
    pools_yaml = "pools: [{name: local}, {name: docker}]\nrunner_pool: docker\n"
    home.config = parse_project_config(PROJECT_YAML.replace("runner_pool: local\n", pools_yaml), "project.yaml")
    assert (await read_member(settings, REMOTE)).pool == "remote/docker"
    now[0] += pools.HOME_TTL  # the cached read expired
    home.error = HomeError("GitHub is down")
    got = await read_member(settings, REMOTE)
    assert (got.pool, got.incompatible) == ("remote/docker", "cannot read its settings: GitHub is down")
    assert [p.name for p in got.pools] == ["remote/local", "remote/docker"]  # the pools it last declared


async def test_a_project_never_read_is_on_no_pool(settings: Settings, home: _Home) -> None:
    home.error = HomeError("GitHub is down")
    got = await read_member(settings, REMOTE)
    assert (got.pool, got.pools) == ("", ())
    assert got.incompatible


def test_the_catalog_holds_the_factorys_pool_and_each_projects_own_and_a_pool_counts_its_owner_alone(
    settings: Settings,
) -> None:
    docker = parse_project_config(
        PROJECT_YAML.replace("runner_pool: local\n", "pools: [{name: docker}]\nrunner_pool: docker\n"),
        "project.yaml",
    )
    a = pools.Member("a", "a/docker", pools=tuple(project_pools("a", docker)))
    b = pools.Member("b", "b/docker", pools=tuple(project_pools("b", docker)))
    found = [a, b, pools.Member("c", pools.UNKNOWN, "unread")]

    assert [p.name for p in pools.catalog(settings, found)] == ["_factory/local", "a/docker", "b/docker"]
    assert [m.project for m in pools.counted(found, "a/docker")] == ["a"]  # one owner each, the same pool name
