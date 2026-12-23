"""
AI edit (`docs/spec/ui-chats.md`, AI edit): a project's edit, an interactive session of fact's built-in `edit` workflow.

A project's edit is its *edit task*: an internal task of the project, `fact:<project>/edit-<n>`
(`fact.core.tasks.is_edit_task`), a session task as planning's whose workflow is `edit`. Its body is the person's first
message (empty: the agent speaks first); its runs are the project's own (`runs.built_in`: on its pool, counted in its
Insights, seen and acted on by its people). A project has one edit at a time, its newest open edit task
(`current_task`), which is in one of these states (`CurrentEdit`):

- `running`: its last run is open (queued, running or waiting for the person);
- `draft`: its last run is a session that ended without opening its PR (idle, paused, failed), its draft kept
  (`fact.api.planning_sessions.latest_draft`): starting the edit again resumes it;
- `open_pr`: a run of it opened its PR (a change set output still `open`): starting the edit again starts a new session on
  the same task, so the same work branch and PR, its first context the conversation so far, the PR's link and its
  review comments, read from GitHub (`continuation`);
- `none`: no open edit task; starting one creates the next.

An edit read by its task (`edit_of`, a chat's own page) that is not the current one has ended: `ended`, with its last
run and the PR it opened, merged or closed (`pr_state`), if any.

The task closes `completed` once its PR merges, `dropped` once it is closed unmerged (the task sync,
`fact.api.planning_sessions.edit_change_set_ended`) or its draft is discarded.

An onboarding project's edit is its setup (`docs/spec/onboarding.md`): a task of the factory project's on its `onboard`
workflow, `fact:_factory/edit-<n>`, with New project's choices and the project's name (`create_setup_task`,
`fact.core.onboarding.onboarded_project`), in the same states. Its runs are the factory's own: on its pool and at its
cost, as the project has no runner and no budget yet.
"""

from dataclasses import dataclass
from typing import Literal

import httpx
from fact.api.internal_tasks import InternalTaskExistsError, create_internal_task
from fact.api.onboarding import OpenPR, open_prs
from fact.api.planning_sessions import Draft, latest_draft, next_session_name
from fact.api.run_start import ACTIVE_STATUSES
from fact.core.builtin_workflows import EDIT_WORKFLOW
from fact.core.conversation_models import TaskMessage
from fact.core.enums import ChangeSetState, OutputType, ProjectStatus
from fact.core.factory_project import FACTORY_PROJECT, ONBOARD_WORKFLOW
from fact.core.github import GitHubAppConfigError, GitHubError, split_full_name
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.models import Project, Run, RunOutputRow
from fact.core.onboarding import ONBOARDED_PROJECT, OnboardingChoices
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import EDIT_TASK_PREFIX, internal_key, is_edit_task, parse_key
from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

EditState = Literal["none", "draft", "open_pr", "running", "ended"]
CREATE_ATTEMPTS = 3
COMMENTS_MAX = 100  # review comments read per list: a PR's latest ones
EDIT_TITLE = "Edit .fact/ of {project}"
SETUP_TITLE = "Set up {project}"


@dataclass(frozen=True)
class Edit:
    """A project's current edit: its task, state, last run and the PR a run of it opened."""

    state: EditState
    task: MirroredTask | None = None
    run: Run | None = None  # its last run that started (or is starting): the running one, the draft's
    pr: OpenPR | None = None  # its open PR, once a run opened it; an ended edit's, merged or closed
    pr_state: ChangeSetState = ChangeSetState.OPEN


async def _owner(session: AsyncSession, project: str) -> str:
    """Return the project whose tasks `project`'s edits are: its own, the factory's while it is onboarding."""
    status = await session.scalar(select(Project.status).where(func.lower(Project.name) == project.lower()))
    return FACTORY_PROJECT if status == ProjectStatus.ONBOARDING else project


def _edits_of(owner: str, project: str) -> ColumnElement[bool]:
    """Match the edit tasks of `project` among `owner`'s tasks: its own, or the factory's setting it up."""
    mine = MirroredTask.key.startswith(internal_key(owner, EDIT_TASK_PREFIX), autoescape=True)
    if owner != FACTORY_PROJECT:
        return and_(MirroredTask.project == owner, mine)
    onboarded = func.lower(MirroredTask.onboarding_choices[ONBOARDED_PROJECT].as_string())
    return and_(MirroredTask.project == owner, mine, onboarded == project.lower())


async def current_task(session: AsyncSession, project: str) -> MirroredTask | None:
    """Return the project's newest open edit task, if any."""
    owner = await _owner(session, project)
    query = (
        select(MirroredTask)
        .where(_edits_of(owner, project), MirroredTask.state == "open")
        .order_by(MirroredTask.id.desc())
    )
    return next((row for row in await session.scalars(query) if is_edit_task(row.key)), None)


async def _last_run(session: AsyncSession, key: str) -> Run | None:
    """Return the task's newest run that is open or started (a start that never reached Temporal is skipped)."""
    query = (
        select(Run)
        .where(func.lower(Run.task_key) == key.lower())
        .where(Run.status.in_(ACTIVE_STATUSES) | Run.started_at.is_not(None))
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    return await session.scalar(query)


async def current_edit(session: AsyncSession, project: str) -> Edit:
    """Read the project's current edit (module docstring): running, a draft, an open PR, or none."""
    task = await current_task(session, project)
    if task is None:
        return Edit("none")
    run = await _last_run(session, task.key)
    prs = await open_prs(session, task.key)
    pr = prs[0] if prs else None
    if run is not None and run.status in ACTIVE_STATUSES:
        return Edit("running", task, run, pr)
    if await draft_of(session, task.key) is not None:
        return Edit("draft", task, run, pr)
    if pr is not None:
        return Edit("open_pr", task, run, pr)
    return Edit("none", task, run)  # an open task with neither (a start that never ran): starting again reuses it


async def edit_of(session: AsyncSession, project: str, key: str) -> Edit | None:
    """Read the project's edit of task `key`: the current one, else an ended one (module docstring); None: none such."""
    current = await current_edit(session, project)
    if current.task is not None and current.task.key.lower() == key.lower():
        return current
    # the key says whose task it is: a setup's stays the factory's once its project is active
    owner = FACTORY_PROJECT if key.lower().startswith(internal_key(FACTORY_PROJECT, "")) else project
    query = select(MirroredTask).where(_edits_of(owner, project), func.lower(MirroredTask.key) == key.lower())
    task = await session.scalar(query)
    if task is None or not is_edit_task(task.key):
        return None
    run = await _last_run(session, task.key)
    found = await _last_pr(session, task.key)
    if found is None:
        return Edit("ended", task, run)
    return Edit("ended", task, run, pr=found[0], pr_state=found[1])


async def _last_pr(session: AsyncSession, key: str) -> tuple[OpenPR, ChangeSetState] | None:
    """Return the PR the task's newest change set holds, with that change set's state (open, merged, closed)."""
    query = (
        select(RunOutputRow)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(func.lower(Run.task_key) == key.lower())
        .where(RunOutputRow.key == CHANGE_SET_KEY, RunOutputRow.output_type == OutputType.CHANGE_SET)
        .order_by(RunOutputRow.updated_at.desc(), RunOutputRow.id.desc())
    )
    for row in await session.scalars(query):
        for pr in (row.data or {}).get("prs", []):
            if isinstance(pr, dict) and "repo" in pr and "number" in pr:
                found = OpenPR(pr["repo"], int(pr["number"]), str(pr.get("url", "")))
                return found, ChangeSetState(row.state or ChangeSetState.OPEN)
    return None


async def draft_of(session: AsyncSession, key: str) -> Draft | None:
    """Return the edit task's draft (`latest_draft`, among the runs of the project its key names)."""
    owner = await session.scalar(select(Project.id).where(Project.name == parse_key(key).project))
    return await latest_draft(session, owner, key) if owner is not None else None


async def create_task(session: AsyncSession, project: str, message: str) -> MirroredTask:
    """Create `project`'s next edit task, its body `message` (empty: the agent speaks first); commit."""
    return await _create(session, project, project, message, (EDIT_TITLE, EDIT_WORKFLOW))


async def create_setup_task(
    session: AsyncSession, project: str, message: str, choices: OnboardingChoices
) -> MirroredTask:
    """
    Create an onboarding project's setup task, a factory project's; commit.

    New project's `choices` and the project's name are on it for every run of it to take (`onboarded_project`).
    """
    row = await _create(session, FACTORY_PROJECT, project, message, (SETUP_TITLE, ONBOARD_WORKFLOW))
    row.onboarding_choices = {**choices.model_dump(mode="json"), ONBOARDED_PROJECT: project}
    await session.commit()
    return row


async def _create(
    session: AsyncSession, owner: str, project: str, message: str, named: tuple[str, str]
) -> MirroredTask:
    """Create `owner`'s next edit task about `project`, `named` (its title, its workflow)."""
    title, workflow = named
    for _ in range(CREATE_ATTEMPTS):
        name = await next_session_name(session, owner, EDIT_TASK_PREFIX)
        try:
            return await create_internal_task(
                session,
                owner,
                name,
                title=title.format(project=project),
                body=message,
                work_type="chore",
                workflow=workflow,
            )
        except InternalTaskExistsError, IntegrityError:
            await session.rollback()  # another start took this number: take the next one
    raise HTTPException(status.HTTP_409_CONFLICT, f"Could not reserve an edit task number for project {project}")


async def continuation(settings: Settings, session: AsyncSession, task: MirroredTask, pr: OpenPR) -> str:
    """
    Return the first context of a new session on an edit whose PR is open: the conversation, the PR, its reviews.

    The conversation is the task's body (the person's first message, never rewritten) and its messages; the person's
    new message is the run's instruction, which the session gets after this context.
    """
    query = (
        select(TaskMessage)
        .where(func.lower(TaskMessage.task_key) == task.key.lower())
        .order_by(TaskMessage.at, TaskMessage.id)
    )
    messages = (await session.scalars(query)).all()
    opening = (
        f"Continues this AI edit, whose PR is open: {pr.url} ({pr.repo}#{pr.number}). You are on its work branch:"
        " what you commit and push now updates that PR. Read its review comments below and answer them in `.fact/`."
    )
    lines = [
        opening,
        "",
        "## Its conversation so far",
        "",
        *([f"**person**: {task.body}", ""] if (task.body or "").strip() else []),
    ]
    for each in messages:
        lines += [f"**{each.author_type}** ({each.author}): {each.body}", ""]
    lines += ["## The PR's review comments", "", await review_comments(settings, pr)]
    return "\n".join(lines)


async def review_comments(settings: Settings, pr: OpenPR) -> str:
    """Read the PR's reviews and comments from GitHub, oldest first, as markdown; what could not be read, said so."""
    owner, name = split_full_name(pr.repo)
    base = f"/repos/{owner}/{name}"
    params = {"per_page": COMMENTS_MAX}
    try:
        app = github_app.shared_app(settings)
        token = await app.installation_token(pr.repo)
        async with app.api_client(token.token) as client:
            reviews = (await client.get(f"{base}/pulls/{pr.number}/reviews", params=params)).json()
            inline = (await client.get(f"{base}/pulls/{pr.number}/comments", params=params)).json()
            thread = (await client.get(f"{base}/issues/{pr.number}/comments", params=params)).json()
    except (GitHubAppConfigError, GitHubError, httpx.HTTPError) as exc:
        log.warning("edit_reviews_unread", repo=pr.repo, number=pr.number, error=str(exc))
        return f"(They could not be read from GitHub: {exc}. Read the PR yourself if you can, or ask the person.)"
    found = [
        f"- review by {_login(r)} ({str(r.get('state', '')).lower()}): {_body(r) or '(no text)'}"
        for r in _items(reviews)
        if _body(r) or r.get("state") == "CHANGES_REQUESTED"
    ]
    found += [f"- {_login(c)} on {_where(c)}: {_body(c)}" for c in _items(inline)]
    found += [f"- {_login(c)}: {_body(c)}" for c in _items(thread)]
    return "\n".join(found) or "None yet."


def _items(listed: object) -> list[dict]:
    return [item for item in listed if isinstance(item, dict)] if isinstance(listed, list) else []


def _body(item: dict) -> str:
    return str(item.get("body") or "").strip()


def _where(comment: dict) -> str:
    return f"`{comment.get('path', '?')}`" + (f" line {comment['line']}" if comment.get("line") else "")


def _login(item: dict) -> str:
    user = item.get("user")
    return str(user.get("login", "someone")) if isinstance(user, dict) else "someone"
