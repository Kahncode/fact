"""
A change to one task recomputes only the rows it can move (`fact.api.mirror.derived`, `fact.api.mirror.affected`).

Each step below changes one row as a hydrate does, refreshes narrowly, then checks that a full refresh moves nothing:
the narrow refresh left every row as the full one would. Then a hydrate is shown to read only the rows linked to its
issue, never the rest of the mirror.
"""

from typing import Any

from fact.api.mirror.affected import references
from fact.api.mirror.compute import load
from fact.api.mirror.derived import refresh
from fact.api.mirror.hydrate import hydrate
from fact.api.mirror.issue import TRUSTED
from fact.api.mirror.repos import SyncedRepos
from fact.api.mirror.store import find
from fact.core.models import Project, Run
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from issues_env import PROJECT
from mirror_github import REPO, FakeApp, MirrorGitHub
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from test_mirror_reads import loaded_keys


def _key(n: int, repo: str = "fact/app") -> str:
    return f"gh:{repo}#{n}"


def _issue(n: int, *, project: str = "fact", repo: str = "fact/app", **fields: Any) -> MirroredTask:  # noqa: ANN401
    defaults: dict[str, Any] = {
        "labels": ["fact:ready"],
        "state": "open",
        "trust": TRUSTED,
        "priority": "medium",
        "effective_priority": "medium",
        "sub_issues": [],
        "blockers": [],
        "depends_on": [],
        "waiting_on": [],
        "title": f"Issue {n}",
    }
    for name in ("sub_issues", "blockers", "depends_on"):
        fields[name] = [_key(k) for k in fields.get(name, [])]
    if isinstance(fields.get("parent"), int):
        fields["parent"] = _key(fields["parent"])
    return MirroredTask(key=_key(n, repo), project=project, repo=repo, **(defaults | fields))


def _minimal(n: int) -> MirroredTask:
    return _issue(n, project=None, minimal=True, labels=[], state="closed", close_reason="completed")  # type: ignore[arg-type]


def _graph() -> list[MirroredTask]:
    """Build an epic four levels deep beside a closed branch, a cycle, a chain, a second parent, another project."""
    return [
        _issue(1, sub_issues=[2, 9]),
        _issue(2, parent=1, sub_issues=[3]),
        _issue(3, parent=2, sub_issues=[4]),
        _issue(4, parent=3, priority="urgent", depends_on=[30, 31]),
        _issue(9, parent=1, sub_issues=[10], state="closed", close_reason="completed"),
        _issue(10, parent=9, priority="low"),
        _issue(5, priority="low"),
        _issue(7, blockers=[8]),
        _issue(8, blockers=[7], priority="low"),
        _issue(11, blockers=[12]),
        _issue(12, priority="low"),
        _issue(13, priority="urgent", blockers=[14]),
        _issue(14, priority="low", blockers=[15]),
        _issue(15, priority="low"),
        _issue(16, priority="low"),
        _issue(20, project="other", repo="other/app", blockers=[5]),
        _minimal(30),
        _minimal(31),
    ]


Snapshot = dict[str, tuple[object, ...]]


async def _snapshot(session: AsyncSession) -> Snapshot:
    return {
        r.key: (r.minimal, list(r.waiting_on), r.effective_priority, r.gated_by, r.waits_on_open, r.waits_on_sub_issues)
        for r in (await load(session)).values()
    }


async def _change(session: AsyncSession, n: int, **fields: Any) -> None:  # noqa: ANN401
    """Write row `n`'s new fields, then refresh what the change can move, as a hydrate does."""
    row = await find(session, _key(n))
    assert row is not None
    before = references(row)
    for name, value in _issue(n, **fields).__dict__.items():
        if name in fields:
            setattr(row, name, value)
    await refresh(session, [row.key], before | references(row))


STEPS: list[tuple[int, dict[str, Any]]] = [
    (1, {"blockers": [5]}),  # every descendant inherits it; #4's urgent priority reaches #5
    (5, {"state": "closed", "close_reason": "completed"}),  # the blocker done: no one waits, across projects too
    (5, {"state": "open", "close_reason": None}),  # reopened
    (4, {"priority": "low"}),  # the priority it raised drops
    (3, {"depends_on": [10]}),  # waits on a task of the closed branch
    (7, {"priority": "urgent"}),  # a cycle
    (15, {"blockers": [16]}),  # #13's urgent priority reaches #16 through rows that did not change
    (13, {"blockers": []}),  # and leaves the whole chain
    (3, {"parent": 11}),  # leaves its parent for another, its sub-issue with it
    (2, {"sub_issues": []}),
    (11, {"sub_issues": [3]}),
    (1, {"labels": ["fact:planned"]}),  # not ready: it gates the generations left below it
    (1, {"labels": ["fact:ready"]}),
    (4, {"depends_on": []}),  # #30 and #31 referenced by no one: #30 dropped, #31 kept for its run
]


async def test_each_narrow_refresh_leaves_every_row_as_a_full_refresh_would(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        session.add_all(_graph())
        await session.flush()
        project_id = await session.scalar(select(Project.id).where(Project.name == "fact"))
        row = await find(session, _key(31))
        assert row is not None
        session.add(
            Run(workflow_id="wf-31", project_id=project_id, task_key=row.key, workflow_type="std", task_id=row.id)
        )
        await refresh(session)

        for n, fields in STEPS:
            before = await _snapshot(session)
            await _change(session, n, **fields)
            narrow = await _snapshot(session)
            await refresh(session)

            assert narrow != before, (n, fields)  # each step moves something
            assert narrow == await _snapshot(session), (n, fields)
        assert _key(30) not in narrow
        assert _key(31) in narrow


async def test_a_parent_marked_ready_or_not_gates_every_generation_below_it(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        session.add_all(_graph())
        await refresh(session)
        below = [row for n in (2, 3, 4, 10) if (row := await find(session, _key(n))) is not None]

        await _change(session, 1, labels=["fact:planned"])
        assert [row.gated_by for row in below] == [_key(1)] * 4
        await _change(session, 3, labels=[])
        assert [row.gated_by for row in below] == [_key(1), _key(1), _key(3), _key(1)]  # the nearest one
        await _change(session, 3, labels=["fact:ready"])
        await _change(session, 1, labels=["fact:ready"])
        assert [row.gated_by for row in below] == [None] * 4


async def test_a_hydrate_reads_only_the_rows_linked_to_its_issue(app: FastAPI) -> None:
    github = MirrorGitHub()
    github.add(1, "fact:ready", parent=2, body="Depends on #5\n")
    github.add(2, "fact:ready")
    github.add(3, "fact:ready", parent=2, state="closed", reason="completed")
    github.add(5, "fact:ready")
    seeded = [
        _issue(1, project=PROJECT, repo=REPO, parent=2, depends_on=[]),
        _issue(2, project=PROJECT, repo=REPO, sub_issues=[1, 3]),
        _issue(3, project=PROJECT, repo=REPO, parent=2, sub_issues=[4], state="closed", close_reason="completed"),
        _issue(4, project=PROJECT, repo=REPO, parent=3, state="closed", close_reason="completed"),  # another branch
        _issue(5, project=PROJECT, repo=REPO),
        _issue(6, project=PROJECT, repo=REPO),  # unrelated
        _issue(7, project="other", repo="other/app"),
    ]
    for row in seeded:  # `_issue` writes references in `fact/app`
        for name in ("sub_issues", "blockers", "depends_on"):
            setattr(row, name, [k.replace("fact/app", REPO) for k in getattr(row, name)])
        row.parent = row.parent.replace("fact/app", REPO) if row.parent else None
    async with app.state.sessions() as session:
        session.add_all(seeded)
        await refresh(session)
        await session.commit()
    async with app.state.sessions() as session:
        with loaded_keys() as keys:
            row = await hydrate(session, FakeApp(github), SyncedRepos({REPO.lower(): (REPO, PROJECT)}), _key(1, REPO))

        assert row is not None
        assert row.waiting_on == [_key(5, REPO)]
        assert keys == {_key(n, REPO) for n in (1, 2, 3, 5)}  # its parent's sub-issues, never below them
