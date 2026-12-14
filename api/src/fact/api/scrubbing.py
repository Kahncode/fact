"""
Database text is scrubbed before it is stored (`docs/spec/19-cloud.md`, Secrets are scrubbed on write).

`listen(session_class, held)` hooks the API's sessions (`fact.api.events.session_class`): before each flush, every
column of `SCRUBBED` that a new or changed row sets (the text of a JSON value, each string in it) goes through
`fact.core.secrets.scrub` with the secrets the process holds, so no route forgets and a person's text is stored
scrubbed, never refused. The strings of one flush share one scan. A text column's length still holds: a scrubbed text
longer than its column is cut to it. `EXEMPT` names every other text and JSON column with why it needs none;
`api/tests/test_scrubbing.py` fails on a column in neither. A bulk `UPDATE` bypasses the hook: none sets these columns.
"""

from collections.abc import Iterable
from typing import Any

from fact.core.secrets import Held, scrub
from sqlalchemy import JSON, String, event, inspect
from sqlalchemy.orm import Session, UOWTransaction

# `table.column` of what agents and people wrote
SCRUBBED = frozenset({
    "audit_log.detail",  # a person's gate note, instructions, a stop reason
    "factory_halt.reason",  # a person's reason for halting the factory
    "lost_runs.note",  # a refused restart's error
    "notifications.title",
    "notifications.body",
    "notifications.refusal",  # a refused version's error, from the project's code
    "pending_instructions.body",
    "pool_pauses.reason",
    "run_outputs.url",
    "run_outputs.data",  # outputs and proposals
    "run_scores.note",  # a judge's reason
    "runs.end",  # the run's summary and outputs
    "steps.inputs",  # what a step was given: task text, a person's message
    "steps.instructions",  # a person's instructions an agent step received
    "steps.outputs",  # summaries, answers, a gate's note
    "task_messages.body",  # the conversation
    "tasks.title",  # the tracker's text, a person's
    "tasks.body",
    "tasks.route_held_for",  # a routing error, from the project's code
    "upgrade_restarts.note",
})  # fmt: skip

_ID = "an id or key fact makes"
_NAME = "a name or reference a person chose, shown as an identifier"
_ENUM = "one of fact's fixed values"
_HASH = "a hash, never the secret"
_LOGIN = "a GitHub login or an account name"

EXEMPT: dict[str, str] = {
    "audit_log.via": _ENUM,
    "audit_log.action": _ENUM,
    "audit_log.subject": _ID,
    "chat_reads.task_key": _ID,
    "factory_halt.set_by": _LOGIN,
    "factory_versions.factory_sha": "a git SHA",
    "factory_versions.fact_version": "fact's version",
    "github_dispatches.run_id": _ID,
    "github_dispatches.repository": _NAME,
    "github_dispatches.actions_run_id": "GitHub's id",
    "lost_runs.run_id": _ID,
    "lost_runs.restart_run_id": _ID,
    "notifications.run_id": _ID,
    "notifications.task_key": _ID,
    "notifications.notification_type": _ENUM,
    "notifications.severity": _ENUM,
    "notifications.link": "a link fact builds to its own pages or a PR",
    "notifications.dedupe_key": _ID,
    "organizations.name": _NAME,
    "pending_instructions.task_key": _ID,
    "pending_instructions.author": _LOGIN,
    "pending_instructions.run_id": _ID,
    "pool_locks.pool": _NAME,
    "pool_locks.holder": _ID,
    "pool_pauses.pool": _NAME,
    "pool_pauses.set_by": _LOGIN,
    "pool_requests.pool": _NAME,
    "pool_tokens.pool": _NAME,
    "pool_tokens.name": _NAME,
    "pool_tokens.token_hash": _HASH,
    "pool_tokens.machine_id": _NAME,
    "project_access.role": _ENUM,
    "project_access.source": _ENUM,
    "projects.name": _NAME,
    "projects.home_repo": _NAME,
    "projects.path": "a folder on the factory's machine",
    "projects.status": _ENUM,
    "projects.visibility": _ENUM,
    "projects.home_pushed_sha": "a git SHA",
    "projects.base_repo": _NAME,
    "projects.base_ref": _NAME,
    "projects.base_pushed_sha": "a git SHA",
    "repositories.full_name": _NAME,
    "repositories.role": _NAME,
    "repositories.default_branch": _NAME,
    "run_outputs.run_id": _ID,
    "run_outputs.key": _ID,
    "run_outputs.output_type": _ENUM,
    "run_outputs.state": _ENUM,
    "run_exposures.run_id": _ID,
    "run_exposures.experiment": _NAME,
    "run_exposures.variant": _NAME,
    "run_exposures.stage": _ID,
    "run_scores.run_id": _ID,
    "run_scores.name": "a score's name, its scorer's identifier",
    "run_scores.scorer": _NAME,
    "run_scores.scorer_version": "a git tree hash",
    "run_scores.scoring_run_id": _ID,
    "runs.scores_runs": "the ids of the runs a scoring run scores",
    "scorers.name": _NAME,
    "branch_checks.full_name": _NAME,
    "branch_checks.branch": _NAME,
    "branch_checks.sha": "a git SHA",
    "branch_checks.failed": "check names and links to their runs, as GitHub reports them",
    "benchmark_tasks.task_key": _ID,
    "benchmark_tasks.base_sha": "git SHAs by repository name",
    "benchmark_tasks.copied_from": _ID,
    "benchmark_points.task_key": _ID,
    "benchmark_points.config_version": "a git tree hash",
    "benchmark_points.fact_version": "fact's version",
    "benchmark_points.experiment": "an experiment's name, from the project's config",
    "benchmark_points.variant": "a variant's name, from the project's config",
    "benchmark_runs.run_id": _ID,
    "benchmark_runs.scorers": "scorers' names, from the project's config",
    "benchmark_fills.points": "the ids of benchmark points",
    "benchmark_fills.triggers": _ENUM,
    "benchmark_fills.scorers": "scorers' names, from the project's config",
    "benchmark_states.config_version": "a git tree hash",
    "benchmark_states.fact_version": "fact's version",
    "scorers.task_key": _ID,
    "scorers.version": "a git tree hash",
    "scorers.ranges": "dates, the Score past runs ranges",
    "run_tokens.run_id": _ID,
    "run_tokens.token_hash": _HASH,
    "runner_heartbeats.pool": _NAME,
    "runner_heartbeats.machine_id": _NAME,
    "runner_heartbeats.hold": "fact's own text: why a runner has no free slot",
    "runner_heartbeats.type": _ENUM,  # docker or local
    "runner_heartbeats.runs": "the ids of the runs holding a slot",
    "runner_heartbeats.version": "fact's version",
    "runner_heartbeats.missing_secrets": "the names of secrets, never their values",
    "runs.id": _ID,
    "runs.workflow_id": _ID,
    "runs.task_key": _ID,
    "runs.workflow_type": _NAME,
    "runs.status": _ENUM,
    "runs.outcome": _ENUM,
    "runs.complexity": _ENUM,
    "runs.trigger": _ENUM,
    "runs.started_by": _ENUM,
    "runs.worker_version": "a build id",
    "runs.home_sha": "a git SHA",
    "runs.fact_version": "fact's version",
    "runs.config_version": "a git tree hash",
    "runs.experiments": "the variants fact assigned, from the project's config",
    "runs.manifest": "the workflow's stage graph, from its code",
    "sign_in_codes.code_hash": _HASH,
    "steps.id": _ID,
    "steps.run_id": _ID,
    "steps.stage_id": _ID,
    "steps.name": _NAME,
    "steps.executor": _ENUM,
    "steps.status": _ENUM,
    "steps.outcome": _ENUM,
    "steps.harness": _NAME,
    "steps.model": _NAME,
    "steps.harness_version": "a harness CLI's version",
    "steps.served_model": "a model id the provider reported",
    "steps.log_ref": "an artifact key",
    "steps.transcript_ref": "an artifact key",
    "steps.changes_ref": "an artifact key",
    "task_cursors.repo": _NAME,
    "task_cursors.etag": "GitHub's ETag",
    "task_cursors.budgets": "GitHub's rate limit numbers",
    "task_messages.task_key": _ID,
    "task_messages.run_id": _ID,
    "task_messages.key": _ID,
    "task_messages.stage_id": _ID,
    "task_messages.author_type": _ENUM,
    "task_messages.author": _LOGIN,
    "task_messages.source": _ENUM,
    "tasks.key": _ID,
    "tasks.project": _NAME,
    "tasks.repo": _NAME,
    "tasks.node_id": "GitHub's id",
    "tasks.state": _ENUM,
    "tasks.close_reason": _ENUM,
    "tasks.labels": "label names",
    "tasks.priority": _ENUM,
    "tasks.work_type": _ENUM,
    "tasks.parent": _ID,
    "tasks.sub_issues": "task keys",
    "tasks.blockers": "task keys",
    "tasks.depends_on": "task keys",
    "tasks.effective_priority": _ENUM,
    "tasks.waiting_on": "task keys",
    "tasks.held_for": "task keys",
    "tasks.trust": _ENUM,
    "tasks.untrusted_by": _LOGIN,
    "tasks.untrusted_how": _ENUM,
    "tasks.trust_held_for": "a login and how",
    "tasks.route_held_build": "a build id: git SHAs",
    "tasks.prompt": "a prompt file's name",
    "tasks.complexity": _ENUM,
    "tasks.cron": "a cron expression",
    "tasks.workflow": _NAME,
    "tasks.source_path": "a file's path in the repository",
    "tasks.subject": _NAME,
    "tasks.onboarding_choices": "New project's choices: enum values (`OnboardingChoices`)",
    "upgrade_restarts.run_id": _ID,
    "upgrade_restarts.cause": _ENUM,
    "usage_gate.answer": "usage windows: numbers and times",
    "users.supabase_id": "Supabase's id",
    "users.github_login": _LOGIN,
    "webhook_deliveries.id": "GitHub's delivery id",
    "webhook_deliveries.event": "GitHub's event name",
}

_SEPARATOR = "\n\x00fact-scrub-separator\x00\n"  # between the strings of one flush, scanned at once


def is_text(column: Any) -> bool:  # noqa: ANN401 - a SQLAlchemy column of any type
    """Whether a column holds text or JSON: what the scrubbed and exempt lists must cover."""
    return isinstance(column.type, String | JSON)


def unlisted(columns: Iterable[Any]) -> list[str]:
    """Return `table.column` of each text or JSON column in neither `SCRUBBED` nor `EXEMPT`."""
    names = (f"{c.table.name}.{c.name}" for c in columns if is_text(c))
    return sorted(name for name in names if name not in SCRUBBED and name not in EXEMPT)


def _strings(value: Any, out: list[str]) -> None:  # noqa: ANN401 - a column's value
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict | list | tuple):
        for item in value.values() if isinstance(value, dict) else value:
            _strings(item, out)


def _replaced(value: Any, scrubbed: Iterable[str]) -> Any:  # noqa: ANN401 - a column's value
    """`value` with its strings, in `_strings` order, taken from `scrubbed`."""
    it = iter(scrubbed)

    def walk(v: Any) -> Any:  # noqa: ANN401
        if isinstance(v, str):
            return next(it)
        if isinstance(v, dict):
            return {k: walk(item) for k, item in v.items()}
        if isinstance(v, list | tuple):
            return [walk(item) for item in v]
        return v

    return walk(value)


def scrub_all(texts: list[str], held: Held) -> list[str]:
    """Each text scrubbed, in one scan when no finding crosses the separator, else one scan each."""
    if not any(texts):
        return texts
    joined = scrub(_SEPARATOR.join(texts), held).text.split(_SEPARATOR)
    return joined if len(joined) == len(texts) else [scrub(t, held).text if t else t for t in texts]


def _pending(session: Session) -> list[tuple[object, str, Any]]:
    """Each (row, attribute, value) of a scrubbed column a new or changed row sets."""
    found = []
    for row in (*session.new, *session.dirty):
        state = inspect(row)
        table = getattr(state.mapper.local_table, "name", None)
        for column in state.mapper.columns:
            if f"{table}.{column.name}" not in SCRUBBED:
                continue
            attr = state.mapper.get_property_by_column(column).key
            value = getattr(row, attr)
            if value is not None and (row in session.new or state.attrs[attr].history.has_changes()):
                found.append((row, attr, value))
    return found


def _fitted(row: object, attr: str, value: Any) -> Any:  # noqa: ANN401
    length = getattr(inspect(row).mapper.columns[attr].type, "length", None)
    return value[:length] if isinstance(value, str) and length else value


def listen(session_class: type[Session], held: Held) -> None:
    """Scrub, before every flush of `session_class`'s sessions, the `SCRUBBED` columns new or changed rows set."""

    def before_flush(session: Session, _flush: UOWTransaction, _instances: object) -> None:
        pending = _pending(session)
        strings: list[list[str]] = []
        for _, _, value in pending:
            strings.append([])
            _strings(value, strings[-1])
        scrubbed = iter(scrub_all([s for each in strings for s in each], held))
        for (row, attr, value), each in zip(pending, strings, strict=True):
            new = [next(scrubbed) for _ in each]
            if new != each:
                setattr(row, attr, _fitted(row, attr, _replaced(value, new)))

    event.listen(session_class, "before_flush", before_flush)
