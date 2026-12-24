"""The weekly build of a runner's sandbox images: a week old, the stock image first, a failure tried a day later."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fact.core.sandboxes import STOCK_PROJECT, STOCK_SANDBOX
from fact.worker.sandbox_refresh import DockerImages, SandboxRefresh
from fact.worker.sandboxes import SandboxBuild, SandboxError, parse_created

NOW = datetime(2026, 12, 19, 12, tzinfo=UTC)
STOCK = SandboxBuild(STOCK_PROJECT, STOCK_SANDBOX, Path("stock"), "fact-sandbox/fact-stock/stock:1")
ON_STOCK = SandboxBuild("acme", "box", Path("box"), "fact-sandbox/acme/box:1", stock=STOCK.tag)
PLAIN = SandboxBuild("acme", "plain", Path("plain"), "fact-sandbox/acme/plain:1")


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class FakeImages(DockerImages):
    """Docker's images in memory: each tag's image id and creation time, the ids containers use."""

    def __init__(self, clock: Clock, ages: dict[str, timedelta]) -> None:
        super().__init__(Path())
        self.clock = clock
        self.tags = {tag: (f"sha256:{n}", NOW - age) for n, (tag, age) in enumerate(ages.items())}
        self.failing: set[str] = set()
        self.in_use: set[str] = set()
        self.built: list[str] = []
        self.removed: list[str] = []
        self.prunes = 0

    async def created(self, tag: str) -> datetime | None:
        return self.tags[tag][1] if tag in self.tags else None

    async def image_id(self, tag: str) -> str | None:
        return self.tags[tag][0] if tag in self.tags else None

    async def build(self, build: SandboxBuild) -> None:
        if build.tag in self.failing:
            msg = "apt-get: network unreachable"
            raise SandboxError(msg, build.name)
        self.built.append(build.name)
        self.tags[build.tag] = (f"sha256:new-{len(self.built)}", self.clock())

    async def remove(self, ref: str) -> bool:
        if ref in self.in_use:
            return False
        self.removed.append(ref)
        return True

    async def prune_cache(self) -> None:
        self.prunes += 1


def _refresh(tmp_path: Path, images: FakeImages, clock: Clock) -> SandboxRefresh:
    return SandboxRefresh(tmp_path, lambda: [PLAIN, ON_STOCK, STOCK], docker=images, now=clock)


async def test_an_image_a_week_old_is_built_again_the_stock_image_first_then_those_built_on_it(tmp_path: Path) -> None:
    clock = Clock()
    images = FakeImages(
        clock, {STOCK.tag: timedelta(days=8), ON_STOCK.tag: timedelta(days=2), PLAIN.tag: timedelta(days=2)}
    )

    await _refresh(tmp_path, images, clock).check()

    assert images.built == [STOCK_SANDBOX, "box"]  # `plain` starts from another image, and is two days old
    assert images.removed == ["sha256:0", "sha256:1"]  # the images they replaced, no container using them
    assert images.prunes == 1  # once for the pass


async def test_a_failed_build_keeps_the_image_and_is_tried_again_a_day_later_after_a_restart_too(
    tmp_path: Path,
) -> None:
    clock = Clock()
    images = FakeImages(
        clock, {STOCK.tag: timedelta(days=1), ON_STOCK.tag: timedelta(days=1), PLAIN.tag: timedelta(days=9)}
    )
    images.failing.add(PLAIN.tag)

    await _refresh(tmp_path, images, clock).check()
    images.failing.clear()
    clock.now = NOW + timedelta(hours=23)
    await _refresh(tmp_path, images, clock).check()  # a restarted runner: what failed is on disk

    assert (images.built, images.tags[PLAIN.tag][0]) == ([], "sha256:2")
    clock.now = NOW + timedelta(days=1)
    await _refresh(tmp_path, images, clock).check()
    assert images.built == ["plain"]


async def test_an_image_whose_build_on_a_new_stock_image_failed_is_tried_again_a_day_later(tmp_path: Path) -> None:
    clock = Clock()
    images = FakeImages(
        clock, {STOCK.tag: timedelta(days=8), ON_STOCK.tag: timedelta(days=2), PLAIN.tag: timedelta(days=2)}
    )
    images.failing.add(ON_STOCK.tag)

    await _refresh(tmp_path, images, clock).check()
    images.failing.clear()
    clock.now = NOW + timedelta(days=1)  # the stock image is a day old, `box` three days: neither is a week old
    await _refresh(tmp_path, images, clock).check()

    assert images.built == [STOCK_SANDBOX, "box"]


async def test_a_replaced_image_is_removed_once_no_container_uses_it(tmp_path: Path) -> None:
    clock = Clock()
    images = FakeImages(
        clock, {STOCK.tag: timedelta(days=1), ON_STOCK.tag: timedelta(days=1), PLAIN.tag: timedelta(days=7)}
    )
    images.in_use.add("sha256:2")  # a run's container started on it
    refresh = _refresh(tmp_path, images, clock)

    await refresh.check()
    assert (images.built, images.removed) == (["plain"], [])
    images.in_use.clear()  # that run ended
    await refresh.check()

    assert (images.built, images.removed) == (["plain"], ["sha256:2"])


@pytest.mark.parametrize(
    ("text", "parsed"),
    [
        ("2026-12-12T08:30:00.123456789Z", datetime(2026, 12, 12, 8, 30, 0, 123456, tzinfo=UTC)),
        ("2026-12-12T09:30:00+01:00", datetime(2026, 12, 12, 8, 30, tzinfo=UTC)),
        ("2026-12-12T08:30:00.5Z", datetime(2026, 12, 12, 8, 30, 0, 500000, tzinfo=UTC)),
        ("not a time", None),
    ],
)
def test_docker_s_creation_time_is_read_to_the_microsecond(text: str, parsed: datetime | None) -> None:
    assert parse_created(text) == parsed
