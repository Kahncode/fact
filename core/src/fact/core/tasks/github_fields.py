"""
Reading a GitHub issue's fields: type, complexity, priority, acceptance criteria, `Depends on` lines, done-ness and its key.

Used by `GitHubIssuesSource`; pure functions on the issue JSON as the REST API returns it.
"""

import re
from collections.abc import Iterable
from typing import Any, Literal, get_args

from fact.core.tasks.base import GITHUB_PREFIX
from fact.core.types import COMPLEXITIES, HUMAN_TYPE, PRIORITIES, Complexity, Priority, TaskType

READY_LABEL = "fact:ready"
PLANNED_LABEL = "fact:planned"  # replaced by READY_LABEL when a person marks the task ready
IDEA_LABEL = "fact:idea"  # not planned yet: never run until planned or marked ready (`docs/spec/planning.md`, Ideas)
LabelState = Literal["ready", "idea", "planned"]
# the steps of one state (`docs/spec/task-tracker.md`, Labels), first the one that wins on an issue carrying several
STATE_LABELS: dict[LabelState, str] = {"ready": READY_LABEL, "idea": IDEA_LABEL, "planned": PLANNED_LABEL}
HUMAN_LABEL = f"type:{HUMAN_TYPE}"  # a human task: never ready, whatever else it carries; Done closes it
TYPE_ALIASES: dict[str, TaskType] = {"incident": "bug"}  # an incident runs the bug workflow
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
_CRITERION_RE = re.compile(r"^\s*[-*+]\s*\[[ xX]\]\s*(.+?)\s*$")
_DEPENDS_RE = re.compile(r"^\s*(?:[-*+]\s*)?\**depends on\**:?\**\s*(.+)$", re.IGNORECASE)
_REF_RE = re.compile(r"(?<![\w/.-])(?:([A-Za-z0-9-]+/[A-Za-z0-9._-]+))?#([1-9]\d*)\b")


def acceptance_criteria(body: str) -> list[str]:
    """Checklist items under an "Acceptance criteria" heading of any level, up to the next heading."""
    found: list[str] = []
    in_section = False
    for line in body.splitlines():
        if m := _HEADING_RE.match(line):
            in_section = m.group(1).strip().rstrip(":").lower() == "acceptance criteria"
        elif in_section and (m := _CRITERION_RE.match(line)):
            found.append(m.group(1))
    return found


def depends_on_lines(body: str, repo: str) -> list[str]:
    """Keys from `Depends on #3, owner/other#4` lines; a bare `#n` is an issue of `repo`."""
    keys: list[str] = []
    for line in body.splitlines():
        if m := _DEPENDS_RE.match(line):
            keys.extend(f"{GITHUB_PREFIX}{r or repo}#{n}" for r, n in _REF_RE.findall(m.group(1)))
    return keys


def label_names(issue: dict[str, Any]) -> list[str]:
    return [str(label["name"] if isinstance(label, dict) else label) for label in issue.get("labels") or []]


def _label_value(labels: list[str], group: str) -> str | None:
    prefix = f"{group}:"
    return next((n[len(prefix) :].strip().lower() for n in labels if n.lower().startswith(prefix)), None)


def has_label(issue: dict[str, Any], name: str) -> bool:
    return name.lower() in (n.lower() for n in label_names(issue))


def state_labels(state: LabelState) -> tuple[list[str], list[str]]:
    """Return the labels to add and to remove so an issue carries `state`'s alone of the three."""
    return [STATE_LABELS[state]], [label for name, label in STATE_LABELS.items() if name != state]


def label_state(labels: Iterable[str]) -> LabelState | None:
    """Return the state the labels say, `fact:ready` before `fact:idea` before `fact:planned`; None without one."""
    have = {n.strip().lower() for n in labels}
    return next((state for state, label in STATE_LABELS.items() if label in have), None)


def is_human_task(labels: list[str] | tuple[str, ...]) -> bool:
    """Whether the labels make a human task (`type:human`): fact never runs it, nor lets it be marked ready."""
    return any(n.strip().lower() == HUMAN_LABEL for n in labels)


def work_type(labels: list[str]) -> TaskType | None:
    """Return the first valid `type:*` label (alias resolved), whatever the order; None without. `type:epic` is none."""
    prefix = "type:"
    for name in labels:
        if not name.lower().startswith(prefix):
            continue
        value = name[len(prefix) :].strip().lower()
        value = TYPE_ALIASES.get(value, value)
        found: TaskType | None = next((t for t in get_args(TaskType) if t == value), None)
        if found is not None:
            return found
    return None


def task_type(labels: list[str]) -> TaskType:
    """Return the work type: the first valid `type:*` label other than `type:epic`; `feature` without one."""
    return work_type(labels) or "feature"


def complexity(labels: list[str]) -> Complexity:
    value = _label_value(labels, "complexity")
    return value if value in COMPLEXITIES else "standard"


def priority(labels: list[str]) -> Priority:
    """Return the highest of the issue's `priority:*` labels; `medium` without one (unknown values are ignored)."""
    prefix = "priority:"
    values = {n[len(prefix) :].strip().lower() for n in labels if n.lower().startswith(prefix)}
    return next((p for p in PRIORITIES if p in values), "medium")


def is_done(issue: dict[str, Any]) -> bool:
    """
    Tell whether the issue is closed as completed; one closed as not planned or duplicate is not done.

    A closed issue without a reason (closed before GitHub recorded one) is done; a PR is done once merged.
    """
    if (pr := issue.get("pull_request")) is not None:
        return bool(pr.get("merged_at"))
    return issue.get("state") == "closed" and issue.get("state_reason") in {"completed", None}


def issue_key(issue: dict[str, Any], default_repo: str) -> str:
    repo = (issue.get("repository") or {}).get("full_name")
    if not repo and (url := issue.get("repository_url")):
        repo = "/".join(str(url).rstrip("/").split("/")[-2:])
    return f"{GITHUB_PREFIX}{repo or default_repo}#{issue['number']}"


def unique_keys(keys: list[str]) -> list[str]:
    """Drop repeated keys (GitHub names are case-insensitive), keeping the first spelling and the order."""
    out: list[str] = []
    seen: set[str] = set()
    for key in keys:
        if key.lower() not in seen:
            seen.add(key.lower())
            out.append(key)
    return out
