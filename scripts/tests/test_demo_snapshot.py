"""The demo snapshot (`scripts/demo_snapshot.py`) of a made-up factory: what it keeps, the moment, the edits, the scrub."""

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

import demo_snapshot  # noqa: E402
from demo_factory import (  # noqa: E402
    AT,
    EMAIL,
    ENV_SECRET,
    MACHINE,
    OLD_MANIFEST,
    PROXY,
    TOKEN,
    UNLISTED,
    USER,
    Factory,
    contents,
    make_factory,
)
from demo_snapshot import Options, Outcome, make_bundle  # noqa: E402
from demo_snapshot_tables import SnapshotError  # noqa: E402
from fact.core.secrets import SecretsError  # noqa: E402
from fact.core.stage_manifest_models import shape_hash  # noqa: E402

pytestmark = pytest.mark.real_betterleaks

EDITS = """
leave_out:
  - run: left
    reason: a Claude outage
stage:
  - task: gh:example/fact#4
    stages: [implement, checks]
    state: waiting
"""


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> tuple[Factory, Path, Outcome, dict[str, bytes]]:
    root = tmp_path_factory.mktemp("demo")
    factory = make_factory(root)
    before = contents(factory.data_dir)
    edits = root / "edits.yaml"
    edits.write_text(EDITS, encoding="utf-8")
    out = root / "out" / "bundle"
    outcome = make_bundle(_options(factory, edits, out))
    return factory, out, outcome, before


def _options(factory: Factory, edits: Path, out: Path) -> Options:
    return Options(
        data_dir=factory.data_dir, project="fact", at=AT, edits=edits, out=out, env_file=factory.env_file,
        user=USER, machine=MACHINE, home=factory.home,
    )  # fmt: skip


def _query(bundle: Path, sql: str) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(f"{(bundle / 'fact.db').as_uri()}?mode=ro", uri=True)) as db:
        return db.execute(sql).fetchall()


def test_only_the_project_is_kept_and_an_unlisted_table_is_emptied_and_named(made: tuple) -> None:
    _, bundle, outcome, _ = made
    assert _query(bundle, "SELECT name, path, organization_id FROM projects") == [("fact", None, None)]
    for table in ("users", "audit_log", "webhook_deliveries", "runner_heartbeats", "pool_tokens", UNLISTED):
        assert _query(bundle, f"SELECT count(*) FROM {table}") == [(0,)], table  # noqa: S608
    assert {"users", "audit_log", "webhook_deliveries", "runner_heartbeats", UNLISTED} <= set(outcome.emptied)
    assert ("elsewhere",) not in _query(bundle, "SELECT id FROM runs")
    files = contents(bundle)
    assert "artifacts/runs/elsewhere/implement/1/output.log" not in files
    assert "artifacts/runs/going/sessions/s.jsonl" not in files
    assert "artifacts/runs/going/handoff.md" not in files
    assert "home/.fact/project.yaml" in files
    assert "demo.json" in files


def test_a_runs_manifest_keeps_its_shape_by_which_insights_finds_the_moves(made: tuple) -> None:
    _, bundle, _, _ = made
    assert _query(bundle, "SELECT manifest_shape FROM runs WHERE id = 'old'") == [(shape_hash(OLD_MANIFEST),)]


def test_the_factory_is_left_as_it_was(made: tuple) -> None:
    factory, _, _, before = made
    assert contents(factory.data_dir) == before


def test_the_moment_reopens_what_was_going_and_cuts_what_came_later(made: tuple) -> None:
    _, bundle, _, _ = made
    assert {r for (r,) in _query(bundle, "SELECT id FROM runs")} == {
        "old",
        "reviewed",
        "going",
        "asking",
        _staged(bundle),
    }
    assert _query(bundle, "SELECT status, outcome, ended_at FROM runs WHERE id = 'going'") == [("running", None, None)]
    steps = _query(bundle, "SELECT stage_id, status, ended_at IS NULL FROM steps WHERE run_id = 'going' ORDER BY 1")
    assert steps == [("checks", "running", 1), ("implement", "finished", 0)]  # `review` started later
    assert _query(bundle, "SELECT cost_usd FROM runs WHERE id = 'going'") == [(1,)]  # only its finished step
    assert _query(bundle, "SELECT DISTINCT resolved_at FROM notifications") == [(None,)]
    labels = dict(_query(bundle, "SELECT key, labels FROM tasks"))
    assert "fact:ready" in str(labels["gh:example/fact#3"])  # first run after the moment: in the queue
    assert "fact:ready" not in str(labels["gh:example/fact#1"])
    trust = dict(_query(bundle, "SELECT key, trust FROM tasks"))
    assert (trust["gh:example/fact#3"], trust["gh:example/fact#1"]) == ("trusted", None)  # else the queue holds it


def test_a_gate_open_at_the_moment_asks_in_todays_words(made: tuple) -> None:
    _, bundle, _, _ = made
    asked = "checks still failing after 1 fix session: test."
    [(status, outputs)] = _query(bundle, "SELECT status, outputs FROM steps WHERE id = 'asking-1'")
    details = {"summary": asked, "stage": "checks", "human_need": "retry"}
    assert status == "waiting"
    assert json.loads(str(outputs)) == {"gate_id": "needs_human-1", "stage": "needs_human", "details": details}
    assert _query(bundle, "SELECT body FROM notifications WHERE run_id = 'asking'") == [(asked,)]


def _staged(bundle: Path) -> str:
    return next(r for (r,) in _query(bundle, "SELECT id FROM runs WHERE workflow_id LIKE 'demo-staged-%'"))


def test_an_old_merge_no_one_acted_on_is_recorded_auto_merged(made: tuple) -> None:
    _, bundle, _, _ = made
    recorded = dict(_query(bundle, "SELECT run_id, json_extract(data, '$.merge_review') FROM run_outputs"))
    assert recorded == {"old": "auto_merged", "reviewed": None}  # `reviewed` waited for a person's review


def test_edits_leave_out_and_stage_runs_and_idle_days_go_with_durations_kept(made: tuple) -> None:
    _, bundle, outcome, _ = made
    assert ("left",) not in _query(bundle, "SELECT id FROM runs")
    assert _query(bundle, "SELECT count(*) FROM steps WHERE run_id = 'left'") == [(0,)]
    staged = _staged(bundle)
    assert _query(bundle, f"SELECT task_key, status FROM runs WHERE id = '{staged}'") == [  # noqa: S608
        ("gh:example/fact#4", "waiting")
    ]
    # the tasks were made on the 3rd, `old` ran on the 8th and `going` on the 13th: `left`'s 11th is idle once it is out
    assert outcome.idle_days == [f"2026-12-{d:02}" for d in (4, 5, 6, 7, 9, 10, 11, 12)]
    [(created, ended)] = _query(bundle, "SELECT created_at, ended_at FROM runs WHERE id = 'old'")
    assert str(created).startswith("2026-12-12 05:30")
    assert str(ended).startswith("2026-12-12 06:30")
    [(task,)] = _query(bundle, "SELECT created_at FROM tasks WHERE key = 'gh:example/fact#1'")
    assert str(task).startswith("2026-12-11 05:30")
    # filed on the 10th, idle as no run was going: it moves to the start of the next day kept
    [(filed,)] = _query(bundle, "SELECT created_at FROM tasks WHERE key = 'gh:example/fact#6'")
    assert str(filed).startswith("2026-12-13 00:00")
    [(going,)] = _query(bundle, "SELECT created_at FROM runs WHERE id = 'going'")
    assert str(going).startswith("2026-12-13 04:30")


def test_the_improve_tabs_rows_are_kept_as_at_the_moment_without_a_left_out_runs(made: tuple) -> None:
    _, bundle, _, _ = made
    assert _query(bundle, "SELECT task_key, deleted_at FROM benchmark_tasks") == [("gh:example/fact#1", None)]
    assert _query(bundle, "SELECT id FROM benchmark_points") == [(1,)]
    assert _query(bundle, "SELECT run_id, point_id FROM benchmark_runs") == [("old", 1)]
    assert _query(bundle, "SELECT run_id FROM run_exposures") == [("old",)]
    assert _query(bundle, "SELECT run_id, name FROM run_scores") == [("old", "kept")]
    assert _query(bundle, "SELECT name, deleted_at FROM scorers") == [("before", None)]


def test_planted_secrets_paths_user_and_email_are_absent(made: tuple) -> None:
    factory, bundle, outcome, _ = made
    blob = b"".join(contents(bundle).values()).decode("utf-8", errors="replace")
    for planted in (TOKEN, ENV_SECRET, EMAIL, factory.home.as_posix(), USER, MACHINE, PROXY):
        assert planted not in blob
    [(body,)] = _query(bundle, "SELECT body FROM notifications WHERE run_id = 'going'")
    assert "/home/user" in str(body)
    assert "someone@example.com" in str(body)
    assert "[scrubbed]" in str(body)
    log = (bundle / "artifacts/runs/going/implement/1/output.log").read_text(encoding="utf-8")
    assert log == "cd /home/user\nhello from user someone@example.com\n"
    assert not (bundle / "artifacts/runs/old/implement/1/output.log").exists()  # betterleaks found one: left out
    assert any("runs/old/implement/1/output.log" in why for why in outcome.scrubbed.left_out)
    assert "email" in outcome.scrubbed.by_rule


def test_a_secret_planted_after_the_scrub_deletes_the_bundle(tmp_path: Path) -> None:
    factory = make_factory(tmp_path)
    edits = tmp_path / "edits.yaml"
    edits.write_text("leave_out: []\nstage: []\n", encoding="utf-8")
    out = tmp_path / "out" / "bundle"

    def plant(work: Path) -> None:
        (work / "artifacts" / "planted.log").write_text(f"token={TOKEN}\n", encoding="utf-8")

    with pytest.raises(SnapshotError, match="deleted"):
        make_bundle(_options(factory, edits, out), after_scrub=plant)
    assert not out.exists()
    assert list(out.parent.iterdir()) == []


def test_a_failing_final_scan_leaves_no_bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    factory = make_factory(tmp_path)
    edits = tmp_path / "edits.yaml"
    edits.write_text("leave_out: []\nstage: []\n", encoding="utf-8")
    out = tmp_path / "out" / "bundle"

    def fail(*_: object) -> None:
        msg = "betterleaks timed out"
        raise SecretsError(msg)

    monkeypatch.setattr(demo_snapshot, "scan_bundle", fail)
    with pytest.raises(SnapshotError, match="no bundle was written"):
        make_bundle(_options(factory, edits, out))
    assert not out.exists()
    assert list(out.parent.iterdir()) == []
