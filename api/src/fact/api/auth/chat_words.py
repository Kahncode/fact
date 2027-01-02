"""
fact's words for what a chat's agent asks to do (`docs/spec/chat-access.md`, How it asks).

Each `Wording` names what will happen and its object from what fact holds: the run, the task, the project. The agent
supplies none of it: a text it sends (a note, instructions, a name) is said to be there, never shown as fact's words.
An action without words of its own shows its route's description and its object (`described`).
"""

from collections.abc import Callable
from urllib.parse import quote

from fact.api.auth.chat_acts import Asked, Said, Thing, Wording, Words
from fact.api.mirror import store as mirror_store
from fact.core.enums import OPEN_RUN_STATUSES, StepStatus
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run, Step
from fact.core.tasks import is_issue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

WRITTEN = "The agent wrote the text that goes with it."


def of_project(project: Project) -> Thing:
    return Thing(text=project.name, url=f"/projects/{quote(project.name, safe='')}")


def _task_text(key: str) -> str:
    """Return a task's short name: an issue's number, else what its key says after the project."""
    return "#" + key.rsplit("#", 1)[1] if is_issue(key) and "#" in key else key.split(":", 1)[-1].rsplit("/", 1)[-1]


async def of_task(session: AsyncSession, project: Project, key: str) -> Thing | None:
    """Return the task as fact's mirror names it; None for one it does not hold, whose key is the agent's text."""
    row = await mirror_store.find_bare(session, key) if key else None
    if row is None or row.project != project.name:
        return None
    url = f"/projects/{quote(project.name, safe='')}/tasks/{quote(row.key, safe='')}"
    return Thing(text=_task_text(row.key), url=url)


async def of_run(session: AsyncSession, project: Project, run_id: str) -> Thing | None:
    run = await session.get(Run, run_id) if run_id else None
    if run is None or run.project_id != project.id:
        return None
    return Thing(
        text=_task_text(run.task_key),
        url=f"/projects/{quote(project.name, safe='')}/runs/{quote(run.id, safe='')}",
    )


async def object_of(asked: Asked) -> Thing:
    """Return what the call is about: the run or the task its path or its body names, else its project."""
    path, body = asked.request.path_params, asked.body if isinstance(asked.body, dict) else {}
    key = path.get("key") or body.get("task_key") or ""
    found = None
    if run_id := path.get("run_id"):
        found = await of_run(asked.session, asked.project, str(run_id))
    elif isinstance(key, str):
        found = await of_task(asked.session, asked.project, key)
    return found or of_project(asked.project)


def says(ask: str, done: str, detail: str | Callable[[Asked], str] = "") -> Wording:
    """Return the wording of an action: `{}` is its object, `detail` what the person weighs."""

    async def wording(asked: Asked) -> Said:
        told = detail if isinstance(detail, str) else detail(asked)
        return Said(Words(ask=ask, done=done, detail=told, object=await object_of(asked)))

    return wording


def _summary(asked: Asked) -> str:
    """Return the first sentence of the route's description, without its full stop."""
    text = " ".join((getattr(asked.request.scope.get("route"), "description", "") or "").split("\n\n")[0].split())
    first = text.split(". ")[0].split(": ")[0].split("; ")[0].rstrip(".")
    return first.replace("{", "(").replace("}", ")").replace("`", "")


async def described(asked: Asked) -> Said:
    """Return the words of a route that has none of its own: what its description says, and its object."""
    text = _summary(asked) or "Change something"
    return Said(Words(ask=f"{text}, in {{}}", done=f"Done: {text}, in {{}}", object=await object_of(asked)))


def use_project(project: Project, role: str | None) -> Words:
    """Return the words of a chat's first use of another project; `role`: its person's there, None for no role."""
    within = (
        f"The agent will read it, and act in it within your role there: {role}. Its actions ask as they do here."
        if role is not None
        else "The agent will read it, as anyone may."
    )
    return Words(
        ask="Use the project {} in this chat", done="Uses the project {}", detail=within, object=of_project(project)
    )


async def _step_now(session: AsyncSession, run: Run) -> str:
    """Say which of the run's steps is going and for how long; "" for none."""
    query = select(Step.stage_id, Step.started_at).where(
        Step.run_id == run.id, Step.status == StepStatus.RUNNING, Step.started_at.is_not(None)
    )
    found = (await session.execute(query.order_by(Step.started_at.desc()).limit(1))).first()
    if found is None or found.started_at is None:
        return ""
    minutes = int((utcnow() - found.started_at).total_seconds() // 60)
    return f"{found.stage_id.replace('_', ' ').capitalize()} is running, {minutes} min in. "


async def stop_run(asked: Asked) -> Said:
    """Name the run stopped, and what stays of it."""
    run = await asked.session.get(Run, str(asked.request.path_params.get("run_id", "")))
    going = run is not None and run.status in OPEN_RUN_STATUSES
    kept = "The commits already pushed stay on the branch."
    detail = f"{await _step_now(asked.session, run)}{kept}" if run is not None and going else "It has ended already."
    if isinstance(asked.body, dict) and asked.body.get("force"):
        detail = f"At once, with no handoff note. {kept}"
    return Said(
        Words(ask="Stop the run of {}", done="Stopped the run of {}", detail=detail, object=await object_of(asked))
    )


async def answer_gate(asked: Asked) -> Said:
    """Name the gate's run and the decision; a note is the agent's text."""
    body = asked.body if isinstance(asked.body, dict) else {}
    approves = body.get("decision") == "approve"
    decision = "Approves it: the run goes on." if approves else "Declines it."
    detail = f"{decision} {WRITTEN}" if body.get("note") or body.get("data") else decision
    thing = await object_of(asked)
    return Said(Words(ask="Answer the gate of {}", done="Answered the gate of {}", detail=detail, object=thing))


_LABELS = ("priority", "type", "complexity")  # `TaskLabelsIn`'s fields and their labels' prefixes, fact's own values


async def change_labels(asked: Asked) -> Said:
    """Name the labels set, all of them fact's; marking the task ready lets it start, which is not easy to undo."""
    body, thing = asked.body if isinstance(asked.body, dict) else {}, await object_of(asked)
    labels = [f"{name}:{body[name]}" for name in _LABELS if body.get(name)]
    if body.get("ready") is not None:
        labels.insert(0, "fact:ready" if body["ready"] else "fact:planned")
    adds = f"Adds {', '.join(labels)}." if labels else "Changes no label."
    if body.get("ready"):
        detail = f"{adds} fact may then start it by itself."
        return Said(Words(ask="Mark {} ready", done="Marked {} ready", detail=detail, object=thing), consequences=True)
    detail = f"{adds} Changing labels will not ask again in this chat."
    return Said(Words(ask="Change the labels of {}", done="Changed the labels of {}", detail=detail, object=thing))


AGAIN = "This will not ask again in this chat."
ADMIN = "Admin actions always ask."
SPENDS = "It spends from the project's budget."


async def change_visibility(asked: Asked) -> Said:
    """Say whether the project becomes public or private."""
    public = isinstance(asked.body, dict) and asked.body.get("visibility") == "public"
    detail = (
        "Anyone may then read the project's runs, logs and chats."
        if public
        else "Only the project's members may then read it."
    )
    to = "public" if public else "private"
    words = Words(ask=f"Make the project {{}} {to}", done=f"Made the project {{}} {to}", detail=f"{detail} {ADMIN}")
    return Said(words.model_copy(update={"object": of_project(asked.project)}))
