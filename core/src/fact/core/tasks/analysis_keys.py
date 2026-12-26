"""The analysis tasks' names and keys (`fact.api.analyses`): an experiment's and a comparison's, of its own project."""

import re

# an experiment's analysis task's name, in the experiment's project: `analyze-<experiment>` (`analyze_task_name`)
ANALYZE_TASK_PREFIX = "analyze-"
# a comparison's analysis task's name, `analyze-comparison.<id>`: no experiment's name holds a `.`
COMPARISON_ANALYSIS_KEY = re.compile(r"^fact:[^/]+/analyze-comparison\.([1-9]\d*)$")
ANALYZE_TASK_KEY = re.compile(r"^fact:[^/]+/analyze-([a-z0-9][a-z0-9_-]*|comparison\.[1-9]\d*)$")


def analyze_task_name(experiment: str) -> str:
    """Return the name of the analysis task of experiment `experiment`, an internal task of the experiment's project."""
    return f"{ANALYZE_TASK_PREFIX}{experiment}"


def analyze_comparison_name(comparison_id: int) -> str:
    """Return the name of the analysis task of a comparison, an internal task of the comparison's project."""
    return f"{ANALYZE_TASK_PREFIX}comparison.{comparison_id}"


def analysed_comparison_id(key: str) -> int | None:
    """Return the id of the comparison analysis task `key` reports on (`analyze_comparison_name`); None for any other."""
    m = COMPARISON_ANALYSIS_KEY.fullmatch(key)
    return int(m.group(1)) if m else None


def is_analyze_task(key: str) -> bool:
    """Whether `key` names an analysis task, an experiment's or a comparison's."""
    return ANALYZE_TASK_KEY.fullmatch(key) is not None
