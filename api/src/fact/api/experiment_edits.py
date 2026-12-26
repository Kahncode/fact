"""
Ship and Drop an experiment (`docs/spec/experiments.md`, Experiments: Decided by a person).

Both start the project's AI edit (`fact.api.ai_edit`) on a new edit task whose first message (its body) is the
instruction and the experiment's latest report, so the agent works from what the analysis found and the change ends
in a PR the person reviews. **Ship** keeps a variant as the project's code: its branch becomes the only path and the
experiment's declaration goes. **Drop** removes the branch (the default's path stays) and the declaration, and a file
of `.fact/` that overrides a base's file once it no longer differs from it. A project has one edit at a time: either is
refused (409) while it has one going, a draft or an open PR.
"""

from fact.api.ai_edit import create_task, current_edit
from fact.api.ai_edit_offer import offered
from fact.api.analyses import reports
from fact.api.authors import author_of
from fact.api.planning_sessions import session_not_started
from fact.api.routers.run_start import RunStart, RunStarted, start_task
from fact.core.conversation import MESSAGE_MAX_CHARS
from fact.core.experiments import ExperimentConfig
from fact.core.models import Project
from fact.core.payload_text import untrusted_block
from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# each opens with the default message of its button (`docs/spec/planning-sessions.md`, Starting)
SHIP = (
    "Ship this variant.\n\nShip experiment `{name}` of this project: keep its variant `{variant}` as the project's code. In `.fact/`, make the"
    ' code of the `{variant}` branch the only path wherever it calls `self.experiment("{name}")` (remove the call, the'
    " default's path and any other variant's), then remove `{name}` from `experiments` in `.fact/project.yaml`."
)
DROP = (
    'Drop this experiment.\n\nDrop experiment `{name}` of this project: remove every branch on `self.experiment("{name}")` from `.fact/`,'
    " keeping the default's path as the code was before the experiment, and remove `{name}` from `experiments` in"
    " `.fact/project.yaml`. A file of `.fact/` that overrides a base's file at its path and no longer differs from the"
    " base's once the branch is gone is removed, so the project takes the base's again."
)
NO_REPORT = "The experiment has no analysis report yet."
REPORT_SOURCE = "the latest analysis report (run {run_id}): {recommendation}, {confidence}"


def ship_variant(name: str, config: ExperimentConfig | None, wanted: str | None) -> str:
    """Return the variant Ship keeps: `wanted`, or the experiment's only one; 409 or 422 when it cannot say."""
    if config is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Experiment {name} is not declared in .fact/project.yaml")
    if wanted is not None:
        if wanted not in config.variants:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Experiment {name} has no variant {wanted}")
        return wanted
    if len(config.variants) != 1:
        detail = f"Experiment {name} has several variants ({', '.join(config.variants)}): name the one to ship"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    return next(iter(config.variants))


async def decision_message(session: AsyncSession, project: str, name: str, instruction: str) -> str:
    """Return the edit's first message: the instruction, then the latest report as data (cut with a notice to fit)."""
    latest = next(iter(await reports(session, project, name)), None)
    if latest is None:
        return f"{instruction}\n\n{NO_REPORT}"
    found = latest.report
    source = REPORT_SOURCE.format(
        run_id=latest.run_id, recommendation=found.recommendation, confidence=found.confidence
    )
    head = f"{instruction}\n\n"
    left = MESSAGE_MAX_CHARS - len(head)
    return head + untrusted_block(source, f"{found.summary}\n\n{found.report}", left)


async def start_decision(
    request: Request, session: AsyncSession, project: str, name: str, instruction: str
) -> tuple[str, RunStarted]:
    """Start the project's AI edit on a new edit task carrying the instruction and the report; its key and run."""
    row = await session.scalar(select(Project).where(Project.name == project))
    if row is not None:
        await offered(request.app.state.settings, session, row)
    edit = await current_edit(session, project)
    if edit.state != "none":
        detail = f"{project} has an AI edit going ({edit.state}): finish or discard it first"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    message = await decision_message(session, project, name, instruction)
    task = edit.task or await create_task(session, project, message)
    if edit.task is not None:  # an open edit task that never ran: it takes this message
        task.body = message
        await session.commit()
    key = task.key  # read now: a refusal's rollback expires the row
    body = RunStart(task_key=key, project=project, override_deps=True)
    author = await author_of(request, session)
    try:
        run = await start_task(
            request.app.state, body, session, plan=True, user=request.state.viewer.user_id, author=author
        )
    except Exception:  # a refusal, Temporal down or anything else: the new edit task got no run, so it goes
        await session.rollback()
        await session_not_started(session, key)
        raise
    return key, run
