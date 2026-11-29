"""
Pick the harness and model of an agent step.

Each field comes from the first that sets it: the step override, the stage in its workflow file
(`.fact/workflows/<name>.yaml`), that file's `*` stage, then the project's `defaults` (`.fact/project.yaml`).
"""

from collections.abc import Mapping

from fact.core.types import ANY_STAGE, Route, RouteOverride, StageSettings


def candidates(
    stage: str, stages: Mapping[str, StageSettings], override: RouteOverride | None = None
) -> list[RouteOverride]:
    """Return the entries that apply to `stage`, most specific first: override, the stage's own, then `*`."""
    found = [stages[k] for k in (stage, ANY_STAGE) if k in stages]
    return [override, *found] if override is not None else found


def choose(
    stage: str, stages: Mapping[str, StageSettings], defaults: Route, override: RouteOverride | None = None
) -> Route:
    """Return the route for a step: each field from the most specific entry that sets it, else `defaults`."""
    chain = candidates(stage, stages, override)
    harness = next((c.harness for c in chain if c.harness), defaults.harness)
    model = next((c.model for c in chain if c.model), defaults.model)
    return Route(harness=harness, model=model)
