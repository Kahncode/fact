"""What a config round does with each class of refusal: settle it, notify it at once or once it lasts, resolve it."""

from config_world import NEW_SHA, World, _started, version
from fact.core.refusals import RefusalClass
from fact.worker.load_errors import IncompatibleProjectError, WorkflowLoadError
from fact.worker.refusal_book import TRANSIENT_ROUNDS


async def test_a_factory_problem_is_settled_for_its_sha_and_resolved_once_a_fixed_version_loads() -> None:
    pool = IncompatibleProjectError("names pool gpu", refusal_class=RefusalClass.FACTORY, cause="pool", subject="gpu")
    world = World(failing=[pool])
    versions = await _started(world)
    world.head = NEW_SHA

    await versions.check()
    await versions.check()  # settled for this SHA: not loaded, nor notified, again

    assert world.loads == [NEW_SHA]
    assert [(r.refusal_class, r.cause) for r in world.refusals] == [(RefusalClass.FACTORY, "pool")]
    assert world.resolved == []

    world.head = "4" * 40  # the next commit names a pool the factory has
    await versions.check()

    assert world.resolved == ["factory_refused:pool:gpu"]


async def test_github_refusing_access_is_notified_at_once_and_resolved_once_the_home_answers() -> None:
    denied = WorkflowLoadError("git ls-remote failed: Repository not found", refusal_class=RefusalClass.ACCESS)
    world = World(head_failing=[denied, denied])
    versions = await _started(world)

    await versions.check()
    await versions.check()  # still refused: one notification

    assert [r.refusal_class for r in world.refusals] == [RefusalClass.ACCESS]
    await versions.check()  # the App has access again

    assert world.resolved == ["version_refused:acme:access"]


async def test_a_machine_failure_is_notified_once_it_lasts_and_resolved_once_the_version_loads() -> None:
    world = World(failing=[WorkflowLoadError("git clone failed", cause="git")] * TRANSIENT_ROUNDS)
    versions = await _started(world)
    world.head = NEW_SHA

    for _ in range(TRANSIENT_ROUNDS):
        await versions.check()
    assert [r.refusal_class for r in world.refusals] == [RefusalClass.MACHINE]
    await versions.check()

    assert world.current == version(NEW_SHA).version
    assert world.resolved == ["machine_refused:runner:pc:git"]
