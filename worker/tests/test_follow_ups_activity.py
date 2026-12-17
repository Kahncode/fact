"""`file_follow_ups`: the run's follow-ups filed as one idea, reported as the `follow_ups` step."""

import re
from pathlib import Path

import httpx
import pytest
from fact.core.follow_ups import CoveredFollowUp, FileFollowUpsInput
from fact.core.proposal import Proposal, ProposedTask, TaskEdit
from fact.worker.activities import task_status
from follow_ups_env import IDEA, FakeWriter, _activities, _file_twice, _spec, _step
from pydantic import ValidationError


async def test_it_files_the_idea_and_lists_the_refused_answers(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = FakeWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)

    result = await _activities(tmp_path, client).file_follow_ups(_spec(run_id, rejected=["Ship it (status: extra)"]))

    assert result.created == {"follow-ups": "gh:acme/widget#11"}
    assert writer.created == [["fact:idea"]]  # and nothing else
    step = await _step(client, run_id)
    assert step["outcome"] == "passed"
    assert step["outputs"]["created"] == result.created
    assert step["outputs"]["tasks"] == {"created": list(result.created.values()), "edited": []}  # the step panel's list
    assert step["outputs"]["rejected"] == ["Ship it (status: extra)"]
    assert "not_created" not in step["outputs"]
    assert "Ship it" in step["outputs"]["warning"] == result.warning


async def test_a_failure_to_create_is_a_warning_on_a_passed_step(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: FakeWriter(fail=RuntimeError("GitHub is down")))

    result = await _activities(tmp_path, client).file_follow_ups(_spec(run_id))

    assert result.created == {}
    step = await _step(client, run_id)
    assert step["outcome"] == "passed"
    assert "GitHub is down" in step["outputs"]["warning"]


@pytest.mark.parametrize(
    "proposal",
    [
        Proposal(create=[ProposedTask(ref="a", title="Ship it", ready=True)]),
        Proposal(create=[ProposedTask(ref="a", title="Plan it")]),  # planned
        Proposal(create=[ProposedTask(ref="a", title="A", idea=True), ProposedTask(ref="b", title="B", idea=True)]),
        Proposal(create=IDEA.create, edit=[TaskEdit(key="gh:acme/widget#3", title="Changed")]),
        Proposal(),
    ],
    ids=["ready", "planned", "two_ideas", "edit", "empty"],
)
def test_its_input_refuses_anything_but_one_idea_and_human_tasks(proposal: Proposal) -> None:
    with pytest.raises(ValidationError, match="at most one idea"):
        FileFollowUpsInput(run_id="r", project="acme", stage_id="follow_ups", attempt=1, proposal=proposal)


MARKER = re.compile(r"<!-- fact:proposed \S+ -->")


class MarkedWriter(FakeWriter):
    """Creates `#11`, `#12`, ... in turn; finds again what an earlier attempt created, as its marker does."""

    def __init__(self, fail: Exception | None = None) -> None:
        super().__init__(fail)
        self.made: dict[str, str] = {}

    async def find_marked(self, markers: list[str]) -> dict[str, str]:
        return {m: self.made[m] for m in markers if m in self.made}

    async def create(self, title: str, body: str, labels: list[str]) -> str:
        key = await super().create(title, body, labels)
        found = MARKER.search(body)
        assert found is not None
        self.made[found.group()] = key
        return key


async def test_the_idea_sends_one_task_filed_and_a_retry_creates_no_second(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = MarkedWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)
    sent = await _file_twice(tmp_path, client, _spec(run_id))

    assert len(writer.made) == 1  # the retry finds the idea again by its marker
    keys = {(n["task_key"], n["dedupe_key"], n["link"]) for n in sent}
    assert keys == {
        ("gh:acme/widget#11", f"{run_id}:task_filed:gh:acme/widget#11", "/projects/acme/tasks/gh%3Aacme%2Fwidget%2311"),
    }  # the retry sends the same key, which the API keeps once
    assert [n["task_key"] for n in sent] == ["gh:acme/widget#11"] * 2
    assert {n["notification_type"] for n in sent} == {"task_filed"}
    assert (sent[0]["title"], sent[0]["body"]) == ("Follow-ups from T", "Left by fact run.\nWhy.")


@pytest.mark.parametrize(
    "case",
    [
        (None, MarkedWriter()),  # nothing to file: every answer was refused
        (IDEA, MarkedWriter(fail=RuntimeError("GitHub is down"))),  # the create fails
    ],
)
async def test_no_follow_up_or_a_failed_create_sends_none(
    tmp_path: Path,
    client: httpx.AsyncClient,
    run_id: str,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[Proposal | None, FakeWriter],
) -> None:
    proposal, writer = case
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)
    assert await _file_twice(tmp_path, client, _spec(run_id, proposal, rejected=["Ship it (status: extra)"])) == []


async def test_a_failed_notification_leaves_the_step_passed(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: MarkedWriter())
    sent = await _file_twice(tmp_path, client, _spec(run_id), status=500)

    assert [n["task_key"] for n in sent] == ["gh:acme/widget#11"] * 2  # tried on each attempt, refused each time
    step = await _step(client, run_id)
    assert step["outcome"] == "passed"
    assert step["outputs"]["created"] == {"follow-ups": "gh:acme/widget#11"}


HUMANS = Proposal(
    create=[
        *IDEA.create,
        *(
            ProposedTask(
                ref=f"human-{n}", title=f"Step {n}", body=f"Do {n}.", human=True, depends_on=["gh:acme/widget#3"]
            )
            for n in (1, 2)
        ),
    ]
)


async def test_each_human_action_is_a_human_task_blocked_by_the_run_s_task_sending_no_task_filed(
    tmp_path: Path, client: httpx.AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = MarkedWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)
    covered = [CoveredFollowUp(title="Step 3", key="gh:acme/widget#8", why="#8 asks for it.")]
    spec = _spec(run_id, HUMANS, rejected_actions=["Label it (labels: extra)"], covered_actions=covered)

    sent = await _file_twice(tmp_path, client, spec)

    assert writer.created == [["fact:idea"], ["type:human", "fact:needs-human"], ["type:human", "fact:needs-human"]]
    assert len(writer.made) == 3  # the retry created nothing twice  # noqa: PLR2004
    assert {(key, blocker) for key, blocker in writer.blockers} == {
        ("gh:acme/widget#12", "gh:acme/widget#3"),
        ("gh:acme/widget#13", "gh:acme/widget#3"),
    }
    assert {n["task_key"] for n in sent} == {"gh:acme/widget#11"}  # the idea's alone
    step = await _step(client, run_id)
    assert step["outputs"]["human_actions"] == {"Step 1": "gh:acme/widget#12", "Step 2": "gh:acme/widget#13"}
    assert step["outputs"]["tasks"]["created"] == ["gh:acme/widget#11", "gh:acme/widget#12", "gh:acme/widget#13"]
    assert step["outputs"]["covered_actions"] == {"Step 3": {"key": "gh:acme/widget#8", "why": "#8 asks for it."}}
    assert step["outputs"]["rejected_actions"] == ["Label it (labels: extra)"]
    assert "Label it" in step["outputs"]["warning"]
