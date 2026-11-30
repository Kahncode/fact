"""API paths are namespaced, never reserved: a path level holds fixed words or one parameter, never both."""

from collections import defaultdict

from test_routes import iter_route_keys


def mixed_levels(paths: set[str]) -> dict[str, set[str]]:
    """Return each path prefix whose next level holds a parameter beside a fixed word or another parameter."""
    children: defaultdict[str, set[str]] = defaultdict(set)
    for path in paths:
        parts = path.strip("/").split("/")
        for depth, part in enumerate(parts):
            children["/" + "/".join(parts[:depth])].add(part)
    return {
        prefix: names for prefix, names in children.items() if any(n.startswith("{") for n in names) and len(names) > 1
    }


def test_no_api_path_level_holds_a_fixed_word_and_a_parameter() -> None:
    mixed = mixed_levels({path for path, _ in iter_route_keys()})
    assert mixed == {}, f"a parameter shares its level with other names: {mixed}"


def test_a_word_beside_a_parameter_is_found() -> None:
    paths = {"/api/v1/projects/{project}/pause", "/api/v1/projects/check", "/api/v1/runs/{run_id}"}
    assert mixed_levels(paths) == {"/api/v1/projects": {"{project}", "check"}}
