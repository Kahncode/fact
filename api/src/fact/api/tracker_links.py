"""
Links into a project's task tracker, built here per tracker so the UI is the same whatever tracker a project uses.

- `task_url(key)`: the task's own page in its tracker; None for an internal task, which has none.
- `search_url(source, query)`: the tracker's own search over the project's open tasks with the Tasks page's text and
  filters, for a search fact's copy of the tasks (the task mirror) cannot answer. GitHub: the task repository's issue
  search, the filters as fact's labels.
- `tasks_url(source)`: the tracker's list of the project's tasks.

Each is None for a project that names no task source.
"""

from urllib.parse import quote_plus

from fact.core.project_config import TaskSourceConfig
from fact.core.tasks.base import parse_key
from fact.core.tasks.github_fields import IDEA_LABEL, PLANNED_LABEL, READY_LABEL
from pydantic import BaseModel

GITHUB = "https://github.com"
# the Tasks page's Status values the tracker's labels can say; the others (planning, running, in review) search them all
_STATE_LABELS = {"idea": IDEA_LABEL, "ready": READY_LABEL, "planned": PLANNED_LABEL, "needs_you": "fact:needs-human"}
_CLOSED_STATES = {"done": "is:closed reason:completed", "closed": "is:closed"}


class TrackerQuery(BaseModel):
    """What the Tasks page searches and filters by; each one given narrows the tracker's search too."""

    text: str | None = None
    state: str | None = None
    type: str | None = None
    complexity: str | None = None
    priority: str | None = None


def task_url(task_key: str) -> str | None:
    """`gh:owner/repo#12` is `https://github.com/owner/repo/issues/12`; an internal task has no page of its own."""
    try:
        key = parse_key(task_key)
    except ValueError:
        return None
    return f"{GITHUB}/{key.repo}/issues/{key.id}" if key.prefix == "gh" else None


def tasks_url(source: TaskSourceConfig | None) -> str | None:
    return f"{GITHUB}/{source.repo}/issues" if source is not None else None


def _github_terms(query: TrackerQuery) -> list[str]:
    terms = ["is:issue", _CLOSED_STATES.get(query.state or "", "is:open")]
    if query.state in _STATE_LABELS:
        terms.append(f'label:"{_STATE_LABELS[query.state]}"')
    terms.extend(f'label:"{group}:{value}"' for group, value in _label_filters(query) if value)
    if query.text:
        terms.append(query.text)
    return terms


def _label_filters(query: TrackerQuery) -> list[tuple[str, str | None]]:
    return [("type", query.type), ("complexity", query.complexity), ("priority", query.priority)]


def search_url(source: TaskSourceConfig | None, query: TrackerQuery) -> str | None:
    """Return the tracker's search for the project's open tasks matching `query`; None without one."""
    base = tasks_url(source)
    if base is None:
        return None
    return f"{base}?q={quote_plus(' '.join(_github_terms(query)))}"
