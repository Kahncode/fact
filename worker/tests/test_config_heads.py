"""
The config round's heads: a recorded `push` instead of `git ls-remote`, which stays a fallback every few minutes.

With webhooks off (no recorded pushes) every round asks, as before.
"""

from typing import Any, cast

from fact.core.project_extends import ExtendsConfig
from fact.worker.bases import Bases
from fact.worker.config_heads import ConfigHeads, RecordedPushes

PROJECT, HOME = "shop", "acme/shop"
FALLBACK = 300.0
A, B, C = "a" * 40, "b" * 40, "c" * 40


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Remote:
    """GitHub as `ls-remote` answers it: each home's head, and how many times it was asked."""

    def __init__(self, sha: str) -> None:
        self.sha, self.asked = sha, 0

    async def __call__(self, project: str, home: str) -> str:
        assert (project, home) == (PROJECT, HOME)
        self.asked += 1
        return self.sha


class FakeBases:
    """`Bases` as the heads use it: the project's repository base, asked through `moved`, primed with `known`."""

    def __init__(self, extends: ExtendsConfig | None, sha: str) -> None:
        self.extends, self.sha, self.asked, self.primed = extends, sha, 0, []

    def extends_of(self, project: str) -> ExtendsConfig | None:
        return self.extends if project == PROJECT else None

    async def moved(self, project: str) -> str | None:
        self.asked += 1
        return self.sha if self.extends_of(project) else None

    def known(self, project: str, sha: str) -> None:
        self.primed.append((project, sha))


def _heads(remote: Remote, clock: Clock, bases: Any = None) -> ConfigHeads:  # noqa: ANN401
    return ConfigHeads(remote, cast("Bases", bases or FakeBases(None, A)), FALLBACK, clock)


async def _round(heads: ConfigHeads, pushes: RecordedPushes | None) -> str:
    heads.read({PROJECT: HOME}, {PROJECT: pushes} if pushes is not None else {})
    return await heads.head(PROJECT, HOME)


async def test_with_webhooks_off_every_round_asks() -> None:
    remote, clock = Remote(A), Clock()
    heads = _heads(remote, clock)
    for _ in range(3):
        assert await _round(heads, None) == A
        clock.now += 30
    assert remote.asked == 3  # noqa: PLR2004


async def test_with_webhooks_on_a_home_is_asked_once_per_fallback_and_a_push_is_taken_at_once() -> None:
    remote, clock = Remote(A), Clock()
    heads = _heads(remote, clock)
    assert await _round(heads, RecordedPushes(home_sha=None)) == A  # first round: asked, the baseline
    for _ in range(5):  # no push: nobody asks before the fallback
        clock.now += 30
        assert await _round(heads, RecordedPushes(home_sha=None)) == A
    assert remote.asked == 1

    clock.now += 30
    remote.sha = B
    assert await _round(heads, RecordedPushes(home_sha=B)) == B  # a push: the new head, unasked
    assert remote.asked == 1

    clock.now = FALLBACK + 1  # the fallback is due
    assert await _round(heads, RecordedPushes(home_sha=B)) == B
    assert remote.asked == 2  # noqa: PLR2004


async def test_a_lost_delivery_is_caught_by_the_fallback_and_never_undone_by_the_older_record() -> None:
    remote, clock = Remote(A), Clock()
    heads = _heads(remote, clock)
    await _round(heads, RecordedPushes(home_sha=A))
    remote.sha = B  # pushed, its delivery lost: the record stays at A
    clock.now = 100
    assert await _round(heads, RecordedPushes(home_sha=A)) == A
    clock.now = FALLBACK
    assert await _round(heads, RecordedPushes(home_sha=A)) == B
    clock.now = FALLBACK + 30
    assert await _round(heads, RecordedPushes(home_sha=A)) == B  # the old record is no newer push


async def test_a_recorded_base_push_is_taken_and_primes_the_bases() -> None:
    extends = ExtendsConfig(repo="acme/shared", ref="v1")
    remote, clock, bases = Remote(A), Clock(), FakeBases(extends, B)
    heads = _heads(remote, clock, bases)
    recorded = RecordedPushes(home_sha=None, base_repo="Acme/Shared", base_ref="v1", base_sha=None)
    heads.read({PROJECT: HOME}, {PROJECT: recorded})
    assert await heads.base(PROJECT) == B  # first round: asked

    clock.now = 30
    heads.read({PROJECT: HOME}, {PROJECT: RecordedPushes(None, "acme/shared", "v1", C)})
    assert await heads.base(PROJECT) == C
    assert bases.asked == 1
    assert bases.primed[-1] == (PROJECT, C)  # a load this round resolves the base at C, asking nothing


async def test_a_base_the_api_has_no_record_of_is_asked_every_round() -> None:
    extends = ExtendsConfig(repo="acme/shared", ref="v1")
    remote, clock, bases = Remote(A), Clock(), FakeBases(extends, B)
    heads = _heads(remote, clock, bases)
    for _ in range(3):
        heads.read({PROJECT: HOME}, {PROJECT: RecordedPushes(home_sha=None)})  # not reported yet
        assert await heads.base(PROJECT) == B
        clock.now += 30
    assert bases.asked == 3  # noqa: PLR2004
