"""Follow-ups: what an agent answers, the one idea they make, and the answer schemas that express nothing else."""

import json
from pathlib import Path

import pytest
from fact.core.enums import StepOutcome
from fact.core.follow_ups import FollowUp
from fact.core.types import PRRef, RunInput, StepResult, Task
from fact.sdk.follow_ups import follow_up_proposal, follow_ups_output

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = [
    f"{folder}/{name}.schema.json"
    for folder in (".fact/prompts", "sdk/src/fact/sdk/template/prompts")
    for name in ("implement", "fix_checks", "fix_ci", "address_review")
]
RUN = RunInput(
    run_id="run-7", project="acme", task=Task(key="gh:acme/widget#3", id="3", title="T"), run_url="http://ui/r"
)


def _answered(*follow_ups: object) -> StepResult:
    return StepResult(outcome=StepOutcome.PASSED, outputs={"follow_ups": list(follow_ups)})


def test_a_follow_up_with_a_status_or_labels_is_refused() -> None:
    kept, rejected = follow_ups_output(
        _answered(
            {"title": "Ready", "body": "b", "status": "ready"},
            {"title": "Labelled", "body": "b", "labels": ["type:chore"]},
            {"title": "Fine", "body": "b"},
        )
    )

    assert kept == [FollowUp(title="Fine", body="b")]
    assert [r.split(" (")[0] for r in rejected] == ["Ready", "Labelled"]


def test_every_follow_up_is_a_section_of_one_idea_naming_the_task_the_run_and_the_prs() -> None:
    pr = PRRef(repo="acme/widget", number=4, url="https://github.com/acme/widget/pull/4", head_sha="abc")
    long_body = "Area.\n\n" + "detail " * 2000  # never cut
    follow_ups = [FollowUp(title=f"Item {i}", body=long_body if i == 1 else f"Body {i}.") for i in range(1, 11)]

    proposal = follow_up_proposal(follow_ups, RUN, [pr])

    [idea] = proposal.create
    assert (idea.ref, idea.title, idea.idea, idea.ready, idea.labels) == (
        "follow-ups",
        "Follow-ups from T",
        True,
        False,
        [],
    )
    origin, *sections = idea.body.split("\n\n## ")
    assert origin == (
        "Left by fact run [run-7](http://ui/r) on [T (`gh:acme/widget#3`)](https://github.com/acme/widget/issues/3)."
        " PR: https://github.com/acme/widget/pull/4."
    )
    assert sections[0] == f"Item 1\n\n{long_body.strip()}"
    assert sections[1:] == [f"Item {i}\n\nBody {i}." for i in range(2, 11)]  # in the order the run kept them


def test_an_untitled_internal_task_is_named_by_its_key() -> None:
    run = RUN.model_copy(update={"task": Task(key="fact:acme/nightly", id="nightly", title=" ")})

    [idea] = follow_up_proposal([FollowUp(title="A")], run, []).create

    assert idea.title == "Follow-ups from fact:acme/nightly"
    assert idea.body == "Left by fact run [run-7](http://ui/r) on `fact:acme/nightly`.\n\n## A"


@pytest.mark.parametrize("path", SCHEMAS)
def test_the_answer_schemas_express_only_a_title_and_a_body(path: str) -> None:
    item = json.loads((ROOT / path).read_text(encoding="utf-8"))["properties"]["follow_ups"]["items"]

    assert set(item["properties"]) == {"title", "body"}
    assert item["required"] == ["title", "body"]
    assert item["additionalProperties"] is False  # no status, no labels
