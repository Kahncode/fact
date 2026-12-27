"""A constraint added to a property of a file a project writes refuses files that loaded: a breaking change."""

import copy

import pytest
from fact.sdk.api_snapshot import FILE_SCHEMAS, live_snapshot, refusal

BASE = "0.1.0"  # the published version these tests move from
CONSTRAINTS = {
    "minimum": 0,
    "exclusiveMinimum": 0,
    "maximum": 1,
    "exclusiveMaximum": 1,
    "multipleOf": 2,
    "minLength": 1,
    "maxLength": 8,
    "pattern": "^a",
    "format": "date",
    "enum": ["a"],
    "const": "a",
    "minItems": 1,
    "maxItems": 8,
    "uniqueItems": True,
    "minProperties": 1,
    "maxProperties": 8,
    "additionalProperties": False,
}


@pytest.fixture(scope="module")
def snapshot() -> dict:
    return live_snapshot(BASE)


def _with_property(snapshot: dict, schema: str, name: str, node: dict) -> dict:
    changed = copy.deepcopy(snapshot)
    changed[schema].setdefault("properties", {})[name] = node
    return changed


@pytest.mark.parametrize("schema", FILE_SCHEMAS)
@pytest.mark.parametrize(("keyword", "value"), CONSTRAINTS.items())
def test_a_constraint_added_to_an_existing_property_needs_the_minor(
    snapshot: dict, schema: str, keyword: str, value: object
) -> None:
    published = _with_property(snapshot, schema, "owner", {"type": "string"})
    live = _with_property(snapshot, schema, "owner", {"type": "string", keyword: value})

    problems = refusal(published, live | {"version": "0.1.1"})

    assert "needs a minor bump" in problems[0]
    assert problems[1:] == [f"  - added /{schema}/properties/owner/{keyword}"]
    assert not refusal(published, live | {"version": "0.2.0"})


@pytest.mark.parametrize(
    "name",
    ["owner", "pattern"],  # a property named as a keyword is still only a property
)
def test_a_new_property_brings_its_constraints_with_the_patch(snapshot: dict, name: str) -> None:
    node = {"type": "string", "maxLength": 8, "pattern": "^a"}
    live = _with_property(snapshot, "project_yaml", name, node) | {"version": "0.1.1"}

    assert not refusal(snapshot, live)
