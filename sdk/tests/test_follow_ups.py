"""Follow-ups: what an agent answers, the proposal they make, and the answer schemas that cannot express a ready one."""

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


def test_a_ready_follow_up_or_a_label_outside_type_and_complexity_is_refused() -> None:
    kept, rejected = follow_ups_output(
        _answered(
            {"title": "Ready", "body": "b", "status": "ready"},
            {"title": "Labelled", "body": "b", "labels": ["fact:ready"]},
            {"title": "Fine", "body": "b", "labels": ["type:chore", "complexity:small"]},
        )
    )

    assert kept == [FollowUp(title="Fine", body="b", labels=["type:chore", "complexity:small"])]
    assert kept[0].status == "idea"  # the default
    assert [r.split(" (")[0] for r in rejected] == ["Ready", "Labelled"]


def test_each_task_names_the_run_and_links_the_prs() -> None:
    pr = PRRef(repo="acme/widget", number=4, url="https://github.com/acme/widget/pull/4", head_sha="abc")
    follow_ups = [FollowUp(title="A", body="What.", status="planned"), FollowUp(title="B")]

    proposal = follow_up_proposal(follow_ups, RUN, [pr])

    assert [(t.ref, t.ready, t.idea) for t in proposal.create] == [
        ("follow-up-1", False, False),
        ("follow-up-2", False, True),
    ]
    footer = (
        "---\n\nLeft by fact run [run-7](http://ui/r) on gh:acme/widget#3. PR: https://github.com/acme/widget/pull/4."
    )
    assert proposal.create[0].body == f"What.\n\n{footer}"
    assert proposal.create[1].body == footer


@pytest.mark.parametrize("path", SCHEMAS)
def test_the_answer_schemas_cannot_express_a_ready_follow_up(path: str) -> None:
    item = json.loads((ROOT / path).read_text(encoding="utf-8"))["properties"]["follow_ups"]["items"]

    assert item["properties"]["status"]["enum"] == ["planned", "idea"]
    assert item["additionalProperties"] is False  # no other field, such as `ready` or free labels
    assert item["properties"]["labels"]["items"]["pattern"] == "^(type|complexity):[A-Za-z0-9._-]+$"
