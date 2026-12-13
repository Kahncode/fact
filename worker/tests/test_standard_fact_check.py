"""A run whose change touches `.fact/` checks its workflows (`fact.sdk.check`) among its checks."""

import pytest
from fact.core.activity_contract import FACT_DIR_CHANGED
from fact.core.fact_check import FACT_CHECK
from standard_fakes import FakeActivities
from standard_harness import checks, run_standard
from standard_inputs import REPO


@pytest.mark.parametrize(
    ("fact_changed", "expected"), [(True, ["lint", "test", FACT_CHECK]), (False, ["lint", "test"])]
)
async def test_fact_check_runs_only_when_the_change_touches_fact(
    fact_changed: bool,  # noqa: FBT001 - parametrized
    expected: list[str],
) -> None:
    fakes = FakeActivities(fact_changed=fact_changed)

    result, _ = await run_standard(fakes, f"run-fact-check-{fact_changed}")

    assert result.outcome == "succeeded"
    assert [(s.repo, s.check) for s in checks(fakes)] == [(REPO, c) for c in expected]
    assert {s.repo for s in fakes.of(FACT_DIR_CHANGED)} == {REPO}  # the home repository's `.fact/`
