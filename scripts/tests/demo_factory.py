"""
A made-up factory to make demo snapshots of (`scripts/demo_snapshot.py`): data folder, database, artifacts and `.env`.

Project `fact`, at the moment `AT`: `old` ended five days before (two idle days follow), `left` (two days before, left
out by the edits), `going` (started an hour before: its `implement` ended, its `checks` still going then, a `review`
started later, and the run ended later), `asking` (waiting then at a gate an older fact opened, checks out of fixes,
answered later), `late` (the first run of `#3`, started later); task `#4` has none. Beside it,
what must never reach a bundle: another project and its run, users, an audit row, a webhook delivery, a runner's
heartbeat, and a table no one listed. Things to scrub are planted in a notification, a step's outputs and the logs.
What the Improve tab reads, made before the moment and after it: a benchmark task and its points, `old` a run of the
first, exposures and scores of `old`, `going` and `left`, and scorers (`_improve`).
"""

import asyncio
import gzip
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fact.core import migrate
from fact.core.access_models import User
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun, BenchmarkTask
from fact.core.enums import RunStatus, StepStatus
from fact.core.exposures import RunExposure
from fact.core.models import Notification, Project, Run, RunOutputRow, Step
from fact.core.runner_models import RunnerHeartbeat
from fact.core.score_models import RunScore
from fact.core.scorers import ScorerRow
from fact.core.stage_manifest_models import shape_hash
from fact.core.task_mirror_models import MirroredTask
from fact.core.webhook_models import WebhookDelivery
from sqlalchemy import URL, create_engine, text
from sqlalchemy.orm import Session

AT = datetime(2026, 12, 13, 5, 30, tzinfo=UTC)
USER = "adalove"
MACHINE = "adapc"
PROXY = "kite.proxy.rlwy.net:4242"
EMAIL = "ada.lovelace@example.org"
# written in pieces, so no scanner of this repository takes the file for a leak
TOKEN = "ghp" + "_" + "Zq8Lr2Vx6Nc4Tb1Wm9Ky3Hd7Gf5Js0Pa2Ue8"
ENV_SECRET = "s3cr3t-" + "value-of-the-factory-0042"
UNLISTED = "custom_notes"
OLD_MANIFEST = [{"id": "implement", "executor": "agent"}, {"id": "checks", "executor": "shell"}]
OUT_OF_FIXES = "checks still failing after 1 fix session: test. Approve to try again, reject to end the run."


@dataclass
class Factory:
    home: Path
    data_dir: Path
    env_file: Path
    checkout: Path


def _at(**delta: float) -> datetime:
    return AT + timedelta(**delta)


def _rows(project_id: int, other_id: int, home: Path) -> list[object]:
    common = {"project_id": project_id, "workflow_type": "standard"}
    tasks = [
        MirroredTask(key=f"gh:example/fact#{n}", project="fact", state="open", labels=["fact:planned"],
                     title=f"Task {n}", created_at=_at(days=-10))
        for n in range(1, 6)
    ]  # fmt: skip
    # filed on a day no run was going (the 10th)
    tasks.append(MirroredTask(key="gh:example/fact#6", project="fact", state="open", title="Task 6",
                              created_at=_at(days=-3)))  # fmt: skip
    runs = [
        Run(id="old", workflow_id="wf-old", task_key="gh:example/fact#1", status=RunStatus.FINISHED,
            outcome="succeeded", created_at=_at(days=-5), started_at=_at(days=-5), ended_at=_at(days=-5, hours=1),
            manifest=OLD_MANIFEST, manifest_shape=shape_hash(OLD_MANIFEST),
            **common),
        Run(id="reviewed", workflow_id="wf-reviewed", task_key="gh:example/fact#1", status=RunStatus.FINISHED,
            outcome="succeeded", created_at=_at(days=-5), started_at=_at(days=-5), ended_at=_at(days=-5, hours=1),
            **common),
        Run(id="left", workflow_id="wf-left", task_key="gh:example/fact#5", status=RunStatus.FINISHED,
            outcome="failed", created_at=_at(days=-2), started_at=_at(days=-2), ended_at=_at(days=-2, hours=1),
            cost_usd=7, **common),
        Run(id="going", workflow_id="wf-going", task_key="gh:example/fact#2", status=RunStatus.FINISHED,
            outcome="succeeded", created_at=_at(hours=-1), started_at=_at(hours=-1), ended_at=_at(hours=1),
            cost_usd=3, **common),
        Run(id="asking", workflow_id="wf-asking", task_key="gh:example/fact#5", status=RunStatus.FINISHED,
            outcome="succeeded", created_at=_at(hours=-1), started_at=_at(hours=-1), ended_at=_at(hours=1), **common),
        Run(id="late", workflow_id="wf-late", task_key="gh:example/fact#3", status=RunStatus.FINISHED,
            outcome="succeeded", created_at=_at(hours=2), started_at=_at(hours=2), ended_at=_at(hours=3), **common),
        Run(id="elsewhere", workflow_id="wf-else", task_key="gh:example/other#1", project_id=other_id,
            workflow_type="standard", created_at=_at(days=-1)),
    ]  # fmt: skip
    steps = [
        Step(id="old-1", run_id="old", stage_id="implement", executor="agent", status=StepStatus.FINISHED,
             outcome="passed", started_at=_at(days=-5), ended_at=_at(days=-5, minutes=30)),
        Step(id="reviewed-1", run_id="reviewed", stage_id="wait_for_review", executor="gate",
             status=StepStatus.FINISHED, outcome="passed", started_at=_at(days=-5), ended_at=_at(days=-5, minutes=30)),
        Step(id="going-1", run_id="going", stage_id="implement", executor="agent", status=StepStatus.FINISHED,
             outcome="passed", started_at=_at(hours=-1), ended_at=_at(minutes=-40), cost_usd=1, harness="claude-code",
             outputs={"summary": f"edited {home.as_posix()}/fact/app.py with {ENV_SECRET}"}),
        Step(id="going-2", run_id="going", stage_id="checks", executor="shell", status=StepStatus.FINISHED,
             outcome="passed", started_at=_at(minutes=-10), ended_at=_at(minutes=10), cost_usd=2, harness="x"),
        Step(id="going-3", run_id="going", stage_id="review", executor="agent", status=StepStatus.FINISHED,
             outcome="passed", started_at=_at(minutes=20), ended_at=_at(minutes=50)),
        Step(id="asking-1", run_id="asking", stage_id="needs_human", executor="gate", attempt=1,
             status=StepStatus.FINISHED, outcome="passed", started_at=_at(minutes=-3), ended_at=_at(minutes=5),
             inputs={"stage": "needs_human", "details": {"summary": OUT_OF_FIXES, "stage": "checks"}},
             outputs={"gate_id": "needs_human-1", "decision": "approve"}),
    ]  # fmt: skip
    merged = [  # both merged before fact recorded how
        RunOutputRow(run_id=run, key="change_set", output_type="change_set", state="merged", data={},
                     created_at=_at(days=-5), updated_at=_at(days=-5))
        for run in ("old", "reviewed")
    ]  # fmt: skip
    notes = [
        Notification(project_id=project_id, run_id="going", notification_type="run_failed", title="Failed",
                     dedupe_key="going:x", created_at=_at(minutes=-5), resolved_at=_at(minutes=30),
                     body=f"See {home}{'/'}notes by {USER} <{EMAIL}>, token {TOKEN}, {MACHINE} at {PROXY}"),
        Notification(project_id=project_id, run_id="asking", notification_type="gate_waiting", title="Waits",
                     dedupe_key="asking:gate:needs_human-1", created_at=_at(minutes=-3), resolved_at=_at(minutes=5),
                     body=f"{OUT_OF_FIXES}\n\nApprove or reject it in the inbox."),
    ]  # fmt: skip
    people = [
        User(supabase_id="u1", github_login="ada", factory_admin=True, created_at=_at(days=-30)),
        WebhookDelivery(id="d1", event="push", received_at=_at(days=-1)),
        RunnerHeartbeat(pool="fact/docker", machine_id="pc", slots=1, free=1, taken=0, last_seen=_at(days=-1)),
    ]  # fmt: skip
    return [*tasks, *runs, *steps, *merged, *notes, *people]


def _improve(project_id: int) -> list[object]:
    """Return the Improve tab's rows, each named `before`/`kept` or `after`/`later` by when it was made, or after `left`."""
    bench = {"project_id": project_id, "task_key": "gh:example/fact#1"}
    point = {**bench, "config_version": "c1", "fact_version": "0.1.0"}
    scorer = {"project_id": project_id, "task_key": "fact:fact/scorer-x", "version": "c1"}
    return [
        BenchmarkTask(**bench, created_at=_at(days=-10), deleted_at=_at(hours=1)),  # deleted later: still there then
        BenchmarkTask(project_id=project_id, task_key="gh:example/fact#2", created_at=_at(hours=1)),
        BenchmarkPoint(id=1, **point, created_at=_at(days=-5)),
        BenchmarkPoint(id=2, **point, experiment="e", variant="v", created_at=_at(hours=1)),
        BenchmarkRun(run_id="old", point_id=1),
        BenchmarkRun(run_id="late", point_id=2),
        RunExposure(run_id="old", experiment="e", variant="default", recorded_at=_at(days=-5)),
        RunExposure(run_id="going", experiment="e", variant="v", recorded_at=_at(minutes=30)),
        RunExposure(run_id="left", experiment="e", variant="v", recorded_at=_at(days=-2)),
        RunScore(run_id="old", name="kept", value=1, scorer="x", recorded_at=_at(days=-5)),
        RunScore(run_id="old", name="later", value=2, scorer="x", recorded_at=_at(minutes=30)),
        RunScore(run_id="left", name="of_left", value=3, scorer="x", recorded_at=_at(days=-2)),
        RunScore(run_id="old", name="by_left", value=4, scorer="x", scoring_run_id="left", recorded_at=_at(days=-5)),
        ScorerRow(**scorer, name="before", created_at=_at(days=-10), deleted_at=_at(hours=1)),
        ScorerRow(**{**scorer, "task_key": "fact:fact/scorer-y"}, name="after", created_at=_at(hours=1)),
    ]


def _database(path: Path, home: Path, checkout: Path) -> None:
    asyncio.run(asyncio.to_thread(migrate.upgrade, URL.create("sqlite+aiosqlite", database=path.as_posix())))
    engine = create_engine(URL.create("sqlite", database=path.as_posix()))
    with Session(engine) as session, session.begin():
        fact = Project(name="fact", home_repo="example/fact", path=checkout.as_posix())
        other = Project(name="other", home_repo="example/other")
        session.add_all([fact, other])
        session.flush()
        session.add_all(_rows(fact.id, other.id, home))
        session.flush()
        session.add_all(_improve(fact.id))
        session.flush()
        session.execute(text(f"CREATE TABLE {UNLISTED} (note TEXT)"))
        session.execute(text(f"INSERT INTO {UNLISTED} VALUES ('private')"))  # noqa: S608 - the test's own table
        session.execute(
            text("INSERT INTO audit_log (at, actor, action, subject) VALUES (:at, 1, 'run.stop', 'going')"),
            {"at": _at(days=-1).strftime("%Y-%m-%d %H:%M:%S.%f")},
        )
    engine.dispose()
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")  # as the running factory has it


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def make_factory(root: Path) -> Factory:
    home = root / "home" / USER
    data_dir, checkout = home / ".fact", home / "code" / "fact"
    data_dir.mkdir(parents=True)
    _database(data_dir / "fact.db", home, checkout)
    runs = data_dir / "artifacts" / "runs"
    going = runs / "going" / "implement" / "1" / "output.log"
    going.parent.mkdir(parents=True)
    going.write_bytes(gzip.compress(f"cd {home}\nhello from {USER} {EMAIL}\n".encode()))  # as a runner stores it
    _write(runs / "going" / "sessions" / "s.jsonl", "a session file\n")
    _write(runs / "going" / "handoff.md", "the note\n")
    _write(runs / "old" / "implement" / "1" / "output.log", f"export GITHUB_TOKEN={TOKEN}\n")
    _write(runs / "elsewhere" / "implement" / "1" / "output.log", "another project's\n")
    _write(checkout / ".fact" / "project.yaml", "name: fact\nrepositories:\n  - full_name: example/fact\n")
    env_file = root / "factory.env"
    _write(env_file, f"FACT_ENV=production\nFACT_SOMETHING={ENV_SECRET}\n")
    return Factory(home, data_dir, env_file, checkout)


def contents(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}
