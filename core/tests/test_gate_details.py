from fact.core.enums import HumanNeed
from fact.core.gate_details import GateDetails, gate_details


def test_a_projects_details_are_stored_as_given_and_read_without_what_is_malformed() -> None:
    given = {"summary": "Deploy?", "human_need": "aproval", "options": ["blue", "green"], "region": {"name": "eu"}}

    stored = GateDetails.model_validate(given).stored()
    read = gate_details({"details": stored})

    assert stored == given
    assert (read.summary, read.human_need, read.options) == ("Deploy?", None, [])
    assert read.model_extra == {"region": {"name": "eu"}}


def test_details_that_are_no_object_ask_no_need() -> None:
    assert [gate_details(outputs) for outputs in (None, {}, {"details": "Deploy?"})] == [GateDetails()] * 3


def test_facts_own_details_store_only_what_they_say() -> None:
    details = GateDetails(summary="stuck", human_need=HumanNeed.RETRY, stage="lint")

    assert details.stored() == {"summary": "stuck", "human_need": "retry", "stage": "lint"}
