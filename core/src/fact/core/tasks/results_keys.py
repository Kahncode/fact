"""
The results chats' names and keys (`fact.api.results_chats`): a chat on a comparison, an experiment or a benchmark task.

A results chat's task is an internal task of the subject's project, `fact:<project>/results-<subject>.<name>.<n>`: its
subject is in its key, and `n` counts the subject's chats, so each has a work branch of its own.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from fact.core.tasks.base import gate_of_chat, is_session_task

RESULTS_CHAT_PREFIX = "results-"


class ResultsSubject(StrEnum):
    """What a results chat is about."""

    COMPARISON = "comparison"  # named by its id
    EXPERIMENT = "experiment"  # named by its name in `project.yaml`
    BENCHMARK = "benchmark"  # a benchmark task, named by its internal name, `bench-<n>`


RESULTS_CHAT_KEY = re.compile(
    r"^fact:([^/]+)/results-"
    r"(comparison(?=\.[1-9]\d*\.)|experiment(?=\.[a-z0-9])|benchmark(?=\.bench-[1-9]))\.([a-z0-9][a-z0-9_-]*)\.([1-9]\d*)$"
)


@dataclass(frozen=True)
class ResultsChatKey:
    """A results chat's key, read: its project, its subject and which of the subject's chats it is."""

    project: str
    subject: ResultsSubject
    name: str
    number: int


def results_chats_prefix(subject: ResultsSubject, name: str) -> str:
    """Return how the names of every chat on that subject start."""
    return f"{RESULTS_CHAT_PREFIX}{subject}.{name}."


def results_chat_name(subject: ResultsSubject, name: str, number: int) -> str:
    """Return the name of the task of the subject's chat `number`, an internal task of the subject's project."""
    return f"{results_chats_prefix(subject, name)}{number}"


def results_chat_of(key: str) -> ResultsChatKey | None:
    """Return what results chat task `key` is about; None for any other key."""
    m = RESULTS_CHAT_KEY.fullmatch(key)
    return ResultsChatKey(m.group(1), ResultsSubject(m.group(2)), m.group(3), int(m.group(4))) if m else None


def is_chat_task(key: str) -> bool:
    """
    Whether `key` names a task that exists for its chat alone: a planning session's, a gate's chat's or a results chat's.

    Only its chat runs it: it never queues, and no list of tasks shows a gate's or a results chat's.
    """
    return is_session_task(key) or gate_of_chat(key) is not None or results_chat_of(key) is not None
