"""
Bounds and constraints in a file schema of the SDK API snapshot (`fact.sdk.api_snapshot`).

A project writes `.fact/project.yaml` and its schedule files, and fact reads them: a bound fact loosens on a number
(`probability > 0` become `probability >= 0`, a maximum raised, a bound dropped) still accepts every file that loaded,
so it is an addition, as a signature that only adds keyword-only parameters is. `relaxed` gives the published schema
the live bounds of each such node, so the structural compare (`fact.core.schema_diff`) sees no removal there; a bound
made tighter stays a breaking change. So is a constraint added where there was none (`added_constraints`): the
structural compare sees only a new key, yet a file that loaded may now be refused.
"""

from typing import Any

from fact.core import schema_diff

type Json = Any

LOWER = ("minimum", "exclusiveMinimum")
UPPER = ("maximum", "exclusiveMaximum")
BOUNDS = (*LOWER, *UPPER)
CONSTRAINTS = (
    *BOUNDS,
    "multipleOf",
    "minLength",
    "maxLength",
    "pattern",
    "format",
    "enum",
    "const",
    "minItems",
    "maxItems",
    "uniqueItems",
    "minProperties",
    "maxProperties",
)  # and `additionalProperties: false`
NAMED = ("properties", "patternProperties", "$defs")  # their keys are names a schema chooses, not keywords
VALUES = ("default", "examples")  # values, not schemas


def _bound(node: dict[str, Json], keys: tuple[str, str]) -> tuple[float, bool] | None:
    """Return the node's bound of one side, as (value, exclusive), or None without one."""
    inclusive, exclusive = keys
    if isinstance(node.get(exclusive), int | float):
        return float(node[exclusive]), True
    if isinstance(node.get(inclusive), int | float):
        return float(node[inclusive]), False
    return None


def _looser(old: tuple[float, bool] | None, new: tuple[float, bool] | None, *, lower: bool) -> bool:
    """Whether bound `new` accepts every value `old` accepts: none, further out, or as far and no longer exclusive."""
    if new is None:
        return True
    if old is None:
        return False
    (old_value, old_exclusive), (new_value, new_exclusive) = old, new
    if old_value == new_value:
        return old_exclusive or not new_exclusive
    return new_value < old_value if lower else new_value > old_value


def _relaxes(old: dict[str, Json], new: dict[str, Json]) -> bool:
    """Whether node `new` changes `old`'s numeric bounds only to accept more values."""
    if all(old.get(key) == new.get(key) for key in BOUNDS):
        return False
    lower = _looser(_bound(old, LOWER), _bound(new, LOWER), lower=True)
    return lower and _looser(_bound(old, UPPER), _bound(new, UPPER), lower=False)


def relaxed(published: Json, live: Json) -> Json:
    """Return `published` with the bounds of each node `live` only relaxes replaced by the live ones."""
    if isinstance(published, dict) and isinstance(live, dict):
        node = {key: relaxed(value, live.get(key)) for key, value in published.items()}
        if _relaxes(published, live):
            node = {key: value for key, value in node.items() if key not in BOUNDS}
            node |= {key: live[key] for key in BOUNDS if key in live}
        return node
    return published


def added_constraints(published: Json, live: Json, path: str) -> list[str]:
    """
    List each constraint `live` adds to a node `published` already had, as `fact.core.schema_diff` words an addition.

    A new property or definition brings its own constraints, so it is not walked. Lists (`anyOf`) are not either: the
    structural compare already counts any change to one of their items as breaking.
    """
    if not (isinstance(published, dict) and isinstance(live, dict)):
        return []
    added = [key for key in CONSTRAINTS if key in live and key not in published]
    if live.get("additionalProperties") is False and "additionalProperties" not in published:
        added.append("additionalProperties")
    found = [f"added {path}/{key}" for key in added]
    for key, value in published.items():
        child = f"{path}/{schema_diff.escape(key)}"
        if key in NAMED:
            for name, node in value.items():
                found += added_constraints(node, live.get(key, {}).get(name), f"{child}/{schema_diff.escape(name)}")
        elif key not in VALUES:
            found += added_constraints(value, live.get(key), child)
    return found
