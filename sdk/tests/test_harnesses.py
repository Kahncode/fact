"""The harness values fact ships: what `pi()` runs when its provider and model are left out, together or alone."""

import pytest
from fact.sdk import pi


def test_pi_names_its_provider_and_runs_on_openrouters_coding_router_by_default() -> None:
    default, named = pi(), pi(provider="zai", model="glm-5.4")
    assert (default.provider, default.model) == ("openrouter", "openrouter/auto-code")
    assert default.arguments == ("--provider", "openrouter")
    assert default.secret_names() == ["OPENROUTER_API_KEY"]
    assert (named.provider, named.model, named.arguments) == ("zai", "glm-5.4", ("--provider", "zai"))


@pytest.mark.parametrize(
    ("given", "missing"), [({"provider": "openrouter"}, "`model` is missing"), ({"model": "glm-5.4"}, "`provider` is")]
)
def test_pi_refuses_a_provider_or_a_model_alone(given: dict[str, str], missing: str) -> None:
    with pytest.raises(TypeError, match=missing):
        pi(**given)
