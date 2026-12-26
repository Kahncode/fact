"""
The full pass the sync service runs on its interval (`fact.api.sync.service`): one sync pass, then what it leaves to do.

`sync_and_start` runs the pass (`fact.api.sync.run`), then every onboarding project whose home holds a valid `.fact/`
goes live (`fact.api.onboarding_activation`), then the end of every open run whose Temporal workflow already closed or
is gone (`fact.api.sync.closed_runs`, a lost run's restart in `fact.api.sync.lost_runs`), then the termination of every
open workflow no run row holds (`fact.api.sync.orphans`), then the comparisons whose runs are
all done, the analyses of the experiments whose `analyze` cron fired, and those whose runs are all scored (`fact.api.analysis_requests`), then `start_next` for every pool (`start_all`), so a slot that frees is
used in the same pass: the safety net for anything time-based (a usage window's reset) and for whatever the pass found
ready. Last, as nothing waits on it, the hosted factory deletes the files of the runs that ended long ago
(`fact.api.sync.run_files`), whatever their project.

No drift fill nor analysis is for a paused project. Each of the others skips the quiet projects (`fact.api.quiet`), read once the pass is done: nothing is open in them, so
nothing of theirs can have closed, and nothing starts by itself. It is a module apart from the pass, which a start by
hand runs too (`fact.api.sync.catch_up`) and which therefore imports none of what starts a run.
"""

from datetime import UTC, datetime

from fact.api.analysis_requests import start_due_analyses, start_scored
from fact.api.benchmark_triggers import drift_due
from fact.api.comparison_steps import settle_open
from fact.api.onboarding_activation import activate_waiting
from fact.api.quiet import quiet_projects
from fact.api.scheduler import start_all
from fact.api.sync.budget import Claim, Deadline
from fact.api.sync.closed_runs import record_closed_runs
from fact.api.sync.orphans import terminate_orphans
from fact.api.sync.run import SyncReport, sync_pass
from fact.api.sync.run_files import delete_old_files
from fact.core.github.app import GitHubApp
from starlette.datastructures import State


async def sync_and_start(
    state: State, app: GitHubApp | None, deadline: Deadline, claim: Claim | None = None
) -> SyncReport:
    """
    Run one pass, reconcile the runs with Temporal both ways, then `start_next` for every pool, then delete the old files.

    Before the starts, a project whose benchmark `drift` cron fired gets its drift fill (`benchmark_triggers`).
    `state` carries what a start needs (as `app.state` does).
    """
    report = await sync_pass(state.settings, state.sessions, app, deadline, state.temporal, claim=claim)
    async with state.sessions() as session:
        quiet = await quiet_projects(session)
    if app is not None:
        report.activated = await activate_waiting(state, skip=quiet)
    report.reconciled = await record_closed_runs(state)
    report.orphans = await terminate_orphans(state, datetime.now(UTC), quiet)
    report.drifted = await drift_due(state, datetime.now(UTC))
    await settle_open(state)
    report.analyses = [*await start_due_analyses(state), *await start_scored(state)]
    report.started = [run.workflow_id for result in await start_all(state, quiet) for run in result.started]
    report.files_deleted = await delete_old_files(state, deadline, datetime.now(UTC))
    return report
