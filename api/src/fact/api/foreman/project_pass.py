"""
A project's whole pass, as the foreman runs it (`fact.api.foreman.service`): one sync pass, then what it leaves to do.

`pass_project` runs the sync pass (`fact.api.sync.run`), then makes the project live if it is onboarding and its home
holds a valid `.fact/` (`fact.api.onboarding_activation`), then records the end of each of its open runs whose Temporal
workflow already closed or is gone (`fact.api.foreman.closed_runs`, a lost run's restart in `fact.api.foreman.lost_runs`),
ends the chats left open on a gate that waits no more (`fact.api.gate_chat_ends`),
terminates each open workflow of its namespace no run row holds (`fact.api.foreman.orphans`), holds its tasks at the
failure cap whose hold their run's end missed (`fact.api.missed_holds`), starts its drift fill, ends
its comparisons whose runs are all done (`fact.api.comparison_steps`), starts the analyses of its experiments whose cron
fired, no fill nor such an analysis for a paused project, and those whose runs are all scored
(`fact.api.benchmark_triggers`, `fact.api.analysis_requests`), then fills its pools (`start_ready`), and those of the
projects whose tasks an issue it read moved, so a slot that frees is used in the same pass: the safety net for
anything time-based (a usage window's reset) and for whatever the pass found ready.

A start by hand runs the sync pass too (`fact.api.sync.catch_up`), so the sync imports none of what starts a run: the
foreman uses the sync, never the other way.
"""

from datetime import UTC, datetime

from fact.api.analysis_requests import start_due_analyses, start_scored
from fact.api.benchmark_triggers import drift_due
from fact.api.comparison_steps import settle_project
from fact.api.foreman.closed_runs import record_closed_runs
from fact.api.foreman.orphans import terminate_orphans
from fact.api.gate_chat_ends import end_closed_gates
from fact.api.missed_holds import hold_missed
from fact.api.onboarding_activation import activate_waiting
from fact.api.projects import lookup
from fact.api.scheduler import start_ready
from fact.api.sync.budget import Deadline
from fact.api.sync.run import SyncReport, sync_pass
from fact.core.github.app import GitHubApp
from starlette.datastructures import State


async def pass_project(state: State, app: GitHubApp | None, deadline: Deadline, project: str) -> SyncReport:
    """
    Run one pass over `project`, reconcile its runs with Temporal both ways, then `start_next` for its pools.

    `state` carries what a start needs (as `app.state` does).
    """
    report = await sync_pass(state.settings, state.sessions, app, deadline, state.temporal, project=project)
    if app is not None:
        report.activated = bool(await activate_waiting(state, [project]))
    report.reconciled = await record_closed_runs(state, project)
    await end_closed_gates(state, project)
    report.orphans = await terminate_orphans(state, project, datetime.now(UTC))
    if await lookup(state.sessions, project) is None:  # onboarding: nothing of it starts
        return report
    await hold_missed(state, project)
    report.drifted = await drift_due(state, project, datetime.now(UTC))
    await settle_project(state, project)
    report.analyses = [*await start_due_analyses(state, project), *await start_scored(state, project)]
    for name in [project, *sorted(report.listed.woken - {project})]:
        report.started += [run.workflow_id for result in await start_ready(state, name) for run in result.started]
    return report
