import pytest
from fact.core.enums import HumanNeed
from fact.core.gate_details import GateDetails
from fact.core.notification_titles import gate_title, merge_refused_title, prs_ready_title, run_end_title, task_name
from fact.core.types import PRRef

PRS = [PRRef(repo="acme/app", number=n, url=f"https://github.com/acme/app/pull/{n}", head_sha="abc") for n in (7, 8)]


@pytest.mark.parametrize(
    ("title", "says"),
    [
        (gate_title("Export runs", GateDetails(human_need=HumanNeed.ACTION)), "Export runs needs you to do something"),
        (gate_title("Export runs", GateDetails(human_need=HumanNeed.INSTRUCTION)), "Export runs needs your answer"),
        (
            gate_title("Export runs", GateDetails(human_need=HumanNeed.RETRY)),
            "Export runs is stuck: the checks still fail",
        ),
        (gate_title("Export runs", GateDetails()), "Export runs needs your decision"),
        (prs_ready_title("Export runs", PRS[:1]), "Export runs: PR #7 is ready for your review"),
        (prs_ready_title("Export runs", PRS), "Export runs: 2 PRs are ready for your review"),
        (prs_ready_title("Export runs", []), "Export runs is ready for your review"),
        (merge_refused_title("Export runs", PRS[0]), "Export runs: PR #7 is approved, but GitHub refused the merge"),
        (run_end_title("Export runs", "needs_human", None), "Export runs stopped and needs you"),
        (run_end_title("Export runs", "failed", None), "Export runs: the run failed"),
        (run_end_title("Export runs", "stopped", None), "Export runs: the run was stopped"),
        (run_end_title("Export runs", "nothing_to_do", None), "Export runs: there was nothing to do"),
        (run_end_title("Export runs", "succeeded", None), "Export runs: the run succeeded"),
        (run_end_title("Export runs", "succeeded", "merged"), "Export runs: the change was merged"),
        (run_end_title("Export runs", "succeeded", "closed"), "Export runs: the change was closed without merging"),
    ],
)
def test_a_title_says_what_happened_or_what_is_needed(title: str, says: str) -> None:
    assert title == says


def test_a_task_is_called_by_its_title_else_its_key() -> None:
    assert task_name("gh:acme/app#1", "Export\n runs") == "Export runs"
    assert task_name("gh:acme/app#1", " ") == "gh:acme/app#1"
    assert task_name("gh:acme/app#1", "x" * 400) == "x" * 199 + "…"  # what is needed follows, in a title of 300
