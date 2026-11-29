"""
Where each setting is written in a project's config files, for the Settings page's links to them on GitHub.

`section_lines(text)` finds each top-level key of a YAML file (`runner_pool:`, `repositories:`) and the lines its
block spans, up to the next top-level key, trailing blank and comment lines left out. A setting left at its default is
not in the file, so it has no lines. `config_lines` reads the files as the page's settings were read
(`fact.api.project_home.config_texts`) and is best effort: a file it cannot read has no lines.
"""

import re

import httpx
from fact.api.project_home import HomeError, config_texts
from fact.api.schemas import LineRange
from fact.core.github import GitHubAppConfigError, GitHubError
from fact.core.logging import get_logger
from fact.core.settings import ProjectRef, Settings

log = get_logger(__name__)

_TOP_KEY = re.compile(r"^([A-Za-z_][\w-]*)\s*:")


def _end(lines: list[str], start: int, stop: int) -> int:
    """Return the last line of the block from `start` before line `stop` (1-based), not blank nor a comment."""
    end = stop - 1
    while end > start and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
        end -= 1
    return end


def section_lines(text: str) -> dict[str, LineRange]:
    """Each top-level key of the YAML text with the lines its block spans."""
    lines = text.splitlines()
    starts = [(n, m.group(1)) for n, line in enumerate(lines, 1) if (m := _TOP_KEY.match(line))]
    found: dict[str, LineRange] = {}
    for at, (start, key) in enumerate(starts):
        stop = starts[at + 1][0] if at + 1 < len(starts) else len(lines) + 1
        found[key] = LineRange(start=start, end=_end(lines, start, stop))
    return found


def whole_file(text: str) -> LineRange:
    return LineRange(start=1, end=max(len(text.splitlines()), 1))


async def config_lines(settings: Settings, ref: ProjectRef) -> tuple[dict[str, LineRange], dict[str, LineRange]]:
    """Return the sections of `.fact/project.yaml` and each workflow file's lines; empty where unreadable."""
    try:
        project, workflows = await config_texts(settings, ref)
    except (HomeError, GitHubAppConfigError, GitHubError, httpx.HTTPError, OSError) as exc:
        log.warning("config_lines_unreadable", project=ref.name, error=str(exc))
        return {}, {}
    return section_lines(project), {name: whole_file(text) for name, text in workflows.items()}
