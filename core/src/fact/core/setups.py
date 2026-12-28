"""
The setups a comparison compares (`docs/spec/benchmarks.md`, Comparisons): each a variant, or the default, on one pool.

A setup is *named* for its comparison (`named`): by its variant alone when every setup is on the same pool, else with
its pool, `default on cloud`. The name is what its results, its runs and its report's ranking call it.
"""

from collections.abc import Sequence

from fact.core.experiments import DEFAULT_VARIANT
from fact.core.pools import KEY_SEPARATOR
from pydantic import BaseModel, ConfigDict, Field


class Setup(BaseModel):
    """A variant of the comparison's experiment, or the default, on one runner pool."""

    model_config = ConfigDict(frozen=True)

    variant: str = Field(default=DEFAULT_VARIANT, min_length=1, max_length=100)
    pool: str = Field(max_length=200)  # its key, `<project>/<pool>`


class NamedSetup(Setup):
    name: str  # in its comparison: `sonnet`, or `sonnet on studio` when its setups are on several pools


def short_pool(key: str) -> str:
    """Return the pool's name in its project, from its key."""
    return key.rpartition(KEY_SEPARATOR)[2]


def named(setups: Sequence[Setup]) -> tuple[NamedSetup, ...]:
    """Return a comparison's setups with their names, in order."""
    one_pool = len({setup.pool for setup in setups}) == 1
    return tuple(
        NamedSetup(
            variant=setup.variant,
            pool=setup.pool,
            name=setup.variant if one_pool else f"{setup.variant} on {short_pool(setup.pool)}",
        )
        for setup in setups
    )
