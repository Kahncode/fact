"""A process never loses the workers of a version it serves to another project's, and starts lost ones again."""

import pytest
import structlog
from config_world import NEW_SHA, OLD_SHA, World, version
from fact.worker import config_versions
from fact.worker.config_versions import ConfigVersions


async def _acme_and_twin(world: World) -> ConfigVersions:
    """`acme` served at OLD_SHA; `twin` registered (home `o/twin`), whose version at OLD_SHA has acme's build id."""
    world.registry = {"acme": "o/acme", "twin": "o/twin"}
    versions = ConfigVersions(world.ops(), watch=lambda: True)
    await versions.start([version(OLD_SHA)], [], dict(world.registry))
    world.starts.clear()
    return versions


async def test_a_failed_start_of_another_project_sharing_the_build_id_never_stops_its_workers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config_versions, "check_duplicates", lambda *_: None)  # as older code that missed the clash
    world = World()
    versions = await _acme_and_twin(world)
    world.start_failing = [RuntimeError("two workers on one queue and build id")]
    acme = version(OLD_SHA)

    await versions.check()  # twin loads with acme's build id; Temporal refuses its workers

    assert world.starts == [("twin", acme.version)]
    assert world.serving == {("acme", acme.version)}
    assert versions.current == {"acme": acme}


async def test_a_version_clashing_with_a_draining_one_of_another_project_is_refused_before_any_worker() -> None:
    world = World(heads={"o/acme": NEW_SHA, "o/twin": OLD_SHA})
    world.registry = {"acme": "o/acme", "twin": "o/twin"}
    versions = ConfigVersions(world.ops(), watch=lambda: True)
    old, new = version(OLD_SHA), version(NEW_SHA)
    world.current, world.pinned[old.version] = new.version, 1  # a run still pinned to acme's old version
    await versions.start([new], [old], dict(world.registry))

    await versions.check()  # twin at OLD_SHA has the build id of acme's draining version

    assert world.loads == [OLD_SHA]
    assert world.starts == [("acme", new.version), ("acme", old.version)]  # those of start only
    assert [(r.project, r.cause) for r in world.refusals] == [("twin", "shared_home")]
    assert "twin" not in versions.current


async def test_a_served_version_without_workers_gets_them_again_next_round() -> None:
    world = World()
    versions = ConfigVersions(world.ops(), watch=lambda: False)
    acme = version(OLD_SHA)
    await versions.start([acme], [])
    await versions._workers.stop(acme)  # noqa: SLF001 - workers lost by whatever bug

    with structlog.testing.capture_logs() as logs:
        await versions.check()

    assert world.serving == {("acme", acme.version)}
    restarts = [(e["event"], e["log_level"]) for e in logs if e["event"].startswith("version_workers")]
    assert restarts == [("version_workers_restarted", "error")]
