"""Routing resolution order: the step override, the stage in the workflow file, its `*`, then the project's defaults."""

from fact.core.types import Route, RouteOverride, StageSettings
from fact.worker.routing import choose

DEFAULTS = Route(harness="claude-code", model="sonnet")
STAGES = {
    "*": StageSettings(harness="any-harness"),
    "implement": StageSettings(model="implement-model"),
    "review": StageSettings(harness="review-harness", model="review-model"),
}


def test_the_override_beats_the_stage() -> None:
    route = choose("review", STAGES, DEFAULTS, RouteOverride(model="haiku"))
    assert route == Route(harness="review-harness", model="haiku")  # the harness falls through to the stage


def test_the_stage_beats_the_wildcard_and_each_field_falls_through_on_its_own() -> None:
    assert choose("implement", STAGES, DEFAULTS) == Route(harness="any-harness", model="implement-model")


def test_the_project_defaults_fill_what_no_stage_sets() -> None:
    assert choose("learn", STAGES, DEFAULTS) == Route(harness="any-harness", model="sonnet")
    assert choose("learn", {}, DEFAULTS) == DEFAULTS
