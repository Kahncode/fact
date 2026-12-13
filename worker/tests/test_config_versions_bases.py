"""A project extending a repository base: a new commit on the base is a new version, a refused one keeps the current."""

from config_world import OLD_SHA, World
from fact.core.refusals import RefusalClass
from fact.worker.config_versions import ConfigVersions
from fact.worker.load_errors import IncompatibleProjectError, WorkflowLoadError

B1, B2, B3 = "a" * 40, "b" * 40, "d" * 40


async def _started(world: World) -> ConfigVersions:
    versions = ConfigVersions(world.ops(), watch=lambda: True)
    first = await world.ops().load("acme", "o/acme", OLD_SHA)
    await versions.start([first], [])
    world.current = first.version
    return versions


async def test_a_new_commit_on_the_base_is_a_new_version_and_runs_on_the_old_one_keep_it() -> None:
    world = World(base_heads={"acme": B1})
    versions = await _started(world)
    old = world.current
    assert old is not None
    world.pinned[old] = 1  # a run started before the base moved

    await versions.check()
    assert world.loads == [OLD_SHA]  # nothing moved: nothing loaded
    world.base_heads["acme"] = B2
    await versions.check()

    assert world.loads == [OLD_SHA, OLD_SHA]  # the same home SHA, on the new base
    assert world.current not in {None, old}
    assert world.polling == {old, world.current}  # the old one serves its run until it ends
    assert world.rounds == 2  # noqa: PLR2004 - each round asks each base again


async def test_a_refused_combination_or_an_unreadable_base_keeps_the_current_version() -> None:
    world = World(base_heads={"acme": B1})
    versions = await _started(world)
    current = world.current
    world.base_heads["acme"] = B3
    world.failing.append(IncompatibleProjectError("workflows/x.py imports temporalio", home_sha=OLD_SHA))

    await versions.check()
    await versions.check()  # settled at this home SHA and base: not loaded again
    world.base_failing.append(WorkflowLoadError("no access", refusal_class=RefusalClass.ACCESS))
    await versions.check()

    assert world.current == current
    assert world.loads == [OLD_SHA, OLD_SHA]
    assert [r.refusal_class for r in world.refusals] == [RefusalClass.PROJECT, RefusalClass.ACCESS]
