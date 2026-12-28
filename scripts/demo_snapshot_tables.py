"""
The demo snapshot's database: copied read only, then cut down to the listed tables and columns of one project.

A table is kept because it is listed here (`KEPT`), with the columns listed for it: every other table is emptied and
named in the report, so a table added later is left out until someone lists it; a column not listed is blanked (NULL),
and one that cannot be is an error naming it. Users, sessions, tokens, the audit log, webhook deliveries, runner and
pool rows are never listed (`docs/spec/demo.md`, The demo).
"""

import sqlite3
from contextlib import closing
from pathlib import Path

# table -> the columns kept; the rows kept are the project's (`_PROJECT_ROWS`)
KEPT: dict[str, frozenset[str]] = {
    "alembic_version": frozenset({"version_num"}),
    # `path` is the server's (the bundle's home), `organization_id` too: the demo's start gives it `default`
    # `first_sync_requested_at` is blanked (no first sync shown as reading); its failure count, not nullable, is kept
    "projects": frozenset({
        "id", "name", "home_repo", "paused", "status", "internal", "visibility", "created_at", "first_sync_failures",
    }),
    "repositories": frozenset({"id", "project_id", "full_name", "role", "default_branch", "merge_order"}),
    "tasks": frozenset({
        "id", "key", "project", "repo", "node_id", "minimal", "title", "state", "close_reason", "closed_at",
        "created_at", "labels", "priority", "work_type", "parent", "sub_issues", "blockers", "depends_on",
        "effective_priority", "depth", "waiting_on", "gated_by", "waits_on_open", "waits_on_sub_issues",
        "hidden_blocker", "hidden_sub_issue", "waits_on_hidden",
        "updated_at", "synced_at", "relations_synced_at", "held_for",
        "trust", "untrusted_by", "untrusted_how", "trust_held_for", "route_held_for", "route_held_build", "body",
        "prompt", "complexity", "cron", "workflow", "source_path", "due_since", "onboarding_choices",
    }),
    "task_links": frozenset({"task_id", "link_type", "named_key", "position"}),
    # `files_deleted_at` is blanked: a local factory never deletes files; `handoff_kept`, not nullable, is kept
    "runs": frozenset({
        "id", "workflow_id", "project_id", "task_key", "workflow_type", "status", "outcome",
        "complexity", "trigger", "started_by", "worker_version", "home_sha", "fact_version", "config_version",
        "created_at", "started_at", "ended_at", "machine_seconds", "human_wait_seconds", "tokens_in", "tokens_out",
        "cache_read_tokens", "cache_write_tokens", "cost_usd", "cost_unknown_steps", "human_touches", "experiments",
        "manifest", "manifest_shape", "end", "task_id", "holds_slot", "wants_slot_at", "dry", "scores_runs", "built_in",
        # which setup of a comparison a run is of
        "handoff_kept", "forced_experiment", "forced_variant", "pool",
    }),
    "steps": frozenset({
        "id", "run_id", "stage_id", "name", "executor", "attempt", "status", "outcome", "harness", "model",
        "provider", "harness_version", "served_model", "served_models", "queued_at", "started_at", "ended_at",
        "wait_seconds", "tokens_in", "tokens_out", "cache_read_tokens", "cache_write_tokens", "cost_usd", "usage_partial", "turns",
        "peak_context_tokens", "log_ref", "transcript_ref", "changes_ref", "inputs", "instructions", "outputs",
    }),
    "run_outputs": frozenset({
        "id", "run_id", "key", "output_type", "state", "pushed", "url", "data", "created_at", "updated_at",
    }),
    "notifications": frozenset({
        "id", "run_id", "project_id", "task_key", "notification_type", "severity", "title", "body", "link",
        "created_at", "read_at", "resolved_at", "dedupe_key", "refusal", "held_reason", "review_reasons",
    }),
    "task_messages": frozenset({
        "id", "project_id", "task_key", "run_id", "key", "stage_id", "author_type", "author", "source", "body",
        "questions", "answers", "at",
    }),
    "pending_instructions": frozenset({"id", "project_id", "task_key", "author", "body", "at", "run_id"}),
    # what the Improve tab reads (`docs/spec/experiments.md`, The Improve tab)
    "benchmark_tasks": frozenset({"id", "project_id", "task_key", "base_sha", "copied_from", "created_at", "deleted_at"}),
    "benchmark_points": frozenset({
        "id", "project_id", "task_key", "config_version", "fact_version", "experiment", "variant", "repetitions",
        "created_at",
    }),
    # who started or stopped one is a person: left out
    "comparisons": frozenset({
        "id", "project_id", "experiment", "variants", "pools", "reference", "runs_each", "scorers", "config_version", "fact_version",
        "started_at", "ended_at", "ending", "end_reason",
    }),
    "comparison_tasks": frozenset({"id", "comparison_id", "task_key", "left_out"}),
    "benchmark_runs": frozenset({"run_id", "point_id", "scorers", "comparison_id"}),
    "run_exposures": frozenset({"id", "run_id", "experiment", "variant", "stage", "recorded_at"}),
    "run_scores": frozenset({
        "id", "run_id", "name", "value", "scorer", "scorer_version", "scoring_run_id", "note", "recorded_at",
    }),
    "scorers": frozenset({
        "id", "project_id", "name", "task_key", "sample", "batch", "version", "ranges", "created_at", "deleted_at",
    }),
}  # fmt: skip

# What a kept table's rows of the project are: a WHERE clause over `:project_id` and `:project`
_PROJECT_ROWS = {
    "projects": "id = :project_id",
    "repositories": "project_id = :project_id",
    "tasks": "project = :project",
    "task_links": "task_id IN (SELECT id FROM tasks WHERE project = :project)",
    "runs": "project_id = :project_id",
    "steps": "run_id IN (SELECT id FROM runs WHERE project_id = :project_id)",
    "run_outputs": "run_id IN (SELECT id FROM runs WHERE project_id = :project_id)",
    "notifications": "project_id = :project_id AND (run_id IS NULL OR run_id IN (SELECT id FROM runs))",
    "task_messages": "project_id = :project_id AND run_id IN (SELECT id FROM runs)",
    "pending_instructions": "project_id = :project_id",
    "benchmark_tasks": "project_id = :project_id",
    "benchmark_points": "project_id = :project_id",
    "comparisons": "project_id = :project_id",
    "comparison_tasks": "comparison_id IN (SELECT id FROM comparisons)",
    "benchmark_runs": "run_id IN (SELECT id FROM runs) AND point_id IN (SELECT id FROM benchmark_points)",
    "run_exposures": "run_id IN (SELECT id FROM runs)",
    "run_scores": "run_id IN (SELECT id FROM runs) AND (scoring_run_id IS NULL OR scoring_run_id IN (SELECT id FROM runs))",
    "scorers": "project_id = :project_id",
}


class SnapshotError(Exception):
    """The snapshot cannot be made; the message says why, never a secret."""


def copy_database(source: Path, target: Path) -> None:
    """Copy `source` to `target` with SQLite's backup API, through a read-only connection: nothing writes `source`."""
    if not source.is_file():
        msg = f"no factory database at {source}"
        raise SnapshotError(msg)
    with closing(sqlite3.connect(_read_only_uri(source), uri=True)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")  # the bundle is one file, no `-wal` beside it


def _read_only_uri(source: Path) -> str:
    """
    Return a read-only URI of the database, which never makes a file beside it.

    While the factory has it open, its write-ahead log (`-wal`) is there, and a read-only connection reads it through
    the index all readers share (`-shm`): a consistent copy, the factory's files written by the factory alone. With no
    log, nothing has the database open (the factory keeps the log while any connection is), and a read-only connection
    would make both files: it is read as immutable instead.
    """
    wal = source.with_name(f"{source.name}-wal")
    return f"{source.as_uri()}?mode=ro" if wal.exists() else f"{source.as_uri()}?mode=ro&immutable=1"


def tables(db: sqlite3.Connection) -> list[str]:
    rows = db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
    return [name for (name,) in rows]


def columns(db: sqlite3.Connection, table: str) -> list[tuple[str, bool]]:
    """Each column of `table` and whether it may be NULL."""
    return [(row[1], not row[3]) for row in db.execute(f'PRAGMA table_info("{table}")')]


def keep_project(db: sqlite3.Connection, project: str) -> list[str]:
    """
    Keep the project's rows of the listed tables and their listed columns; empty every other table.

    Return the tables emptied, by name. The order matters: runs first, as the rows of the tables after them are found
    through the runs kept (and a benchmark run through its point, kept before it).
    """
    found = db.execute("SELECT id FROM projects WHERE name = ?", (project,)).fetchone()
    if found is None:
        msg = f"the factory has no project {project!r}"
        raise SnapshotError(msg)
    params = {"project_id": found[0], "project": project}
    emptied = [t for t in tables(db) if t not in KEPT]
    for table in emptied:
        db.execute(f'DELETE FROM "{table}"')  # noqa: S608 - a table SQLite named
    for table in ("runs", *(t for t in _PROJECT_ROWS if t != "runs")):
        db.execute(f'DELETE FROM "{table}" WHERE NOT ({_PROJECT_ROWS[table]})', params)  # noqa: S608 - our own list
    for table in KEPT:
        _blank_unlisted(db, table)
    db.execute("UPDATE projects SET path = NULL, organization_id = NULL, internal = 0")
    return emptied


def _blank_unlisted(db: sqlite3.Connection, table: str) -> None:
    for name, nullable in columns(db, table):
        if name in KEPT[table]:
            continue
        if not nullable:
            msg = f"{table}.{name} is not listed in demo_snapshot_tables.KEPT and cannot be blanked: list it or not"
            raise SnapshotError(msg)
        db.execute(f'UPDATE "{table}" SET "{name}" = NULL')  # noqa: S608 - a column SQLite named
