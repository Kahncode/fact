"""The issue trust rule on parsed histories: what the API tests' fake GitHub does not reach."""

from typing import Any

import pytest
from fact.core.tasks.issue_trust import Actor, Distrust, IssueHistory, LabelEventMissingError, decide

MAINTAINER, STRANGER = "maint", "stranger"


async def _trusts(actor: Actor) -> bool:
    return actor.login == MAINTAINER and not actor.bot


def _label(login: str, at: str) -> dict[str, Any]:
    actor = {"__typename": "User", "login": login}
    return {"__typename": "LabeledEvent", "createdAt": at, "actor": actor, "label": {"name": "fact:ready"}}


def _edit(login: str) -> dict[str, Any]:
    return {"editedAt": "2026-11-02T00:00:00Z", "editor": {"__typename": "User", "login": login}}


def _node(
    *labels: dict[str, Any], edits: list[dict[str, Any]] | None = None, total: int | None = None, older: bool = False
) -> dict:
    edits = edits or []
    return {
        "author": {"__typename": "User", "login": MAINTAINER},
        "timelineItems": {"nodes": list(labels), "pageInfo": {"hasPreviousPage": older}},
        "userContentEdits": {"totalCount": len(edits) if total is None else total, "nodes": edits},
    }


async def test_the_latest_ready_label_decides() -> None:
    relabeled = _node(_label(MAINTAINER, "2026-11-01T00:00:00Z"), _label(STRANGER, "2026-11-02T00:00:00Z"))
    assert await decide(IssueHistory.parse(relabeled), _trusts, ready=True) == Distrust("label", STRANGER)


async def test_an_edit_by_a_deleted_account_after_the_label_is_untrusted_naming_nobody() -> None:
    node = _node(_label(MAINTAINER, "2026-11-01T00:00:00Z"), edits=[{"editedAt": "2026-11-02T00:00:00Z"}])
    assert await decide(IssueHistory.parse(node), _trusts, ready=True) == Distrust("edit", None)


async def test_an_edit_history_read_only_in_part_is_untrusted() -> None:
    node = _node(_label(MAINTAINER, "2026-11-01T00:00:00Z"), edits=[_edit(MAINTAINER)], total=150)
    assert await decide(IssueHistory.parse(node), _trusts, ready=True) == Distrust("edit", None)


async def test_no_ready_label_event_decides_nothing_on_a_ready_issue() -> None:
    with pytest.raises(LabelEventMissingError):  # GitHub has not filled the timeline yet
        await decide(IssueHistory.parse(_node()), _trusts, ready=True)


@pytest.mark.parametrize(
    ("node", "expected"),
    [
        (_node(edits=[_edit(MAINTAINER)]), None),
        (_node(edits=[_edit(STRANGER)]), Distrust("edit", STRANGER)),
        (_node(older=True), Distrust("label", None)),  # what was not read may be a stranger's rename
    ],
)
async def test_an_issue_never_marked_ready_is_trusted_when_every_change_is(
    node: dict[str, Any], expected: Distrust | None
) -> None:
    assert await decide(IssueHistory.parse(node), _trusts, ready=False) == expected
