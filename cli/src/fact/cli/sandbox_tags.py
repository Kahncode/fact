"""
The sandbox image tags `fact cleanup` keeps: those a remaining project version, run by a remaining factory version, uses.

A project image's tag covers its folder under `.fact/sandboxes/` of its pin (`pinned/projects/<project>/<sha>`) and,
when it builds on the stock image (`ARG FACT_STOCK_IMAGE`), the stock image's folder of the fact that built it
(`fact.core.sandboxes.image_tag`). That fact is this checkout or any remaining factory pin (`pinned/factory/<sha>`), so
each tag is computed with each of their stock folders, and each of their stock images is kept too.
"""

from collections.abc import Iterable
from pathlib import Path

from fact.cli.removal import Report
from fact.core.pins import FACTORY_SUBDIR, PROJECTS_SUBDIR, on_disk
from fact.core.sandboxes import SANDBOXES_SUBDIR, STOCK_FOLDER, image_tag, stock_tag
from fact.core.settings import Settings

STOCK_IN_CHECKOUT = Path("core/src/fact/core/stock_sandbox")  # in a factory checkout: its stock image's folder


def stock_folders(settings: Settings, report: Report) -> list[Path]:
    """Return the stock image's folder of this checkout and of each factory pin this cleanup keeps that has one."""
    removed = set(report.removed)
    folders = [STOCK_FOLDER]
    for pin in on_disk(settings.pinned_dir):
        if pin.project is None and pin.label not in removed:
            folder = settings.pinned_dir / FACTORY_SUBDIR / pin.sha / STOCK_IN_CHECKOUT
            if folder.is_dir():
                folders.append(folder)
    return folders


def _project_folders(settings: Settings, report: Report) -> list[tuple[str, Path]]:
    """Return each (project, sandbox folder) of the project pins this cleanup keeps."""
    root = settings.pinned_dir / PROJECTS_SUBDIR
    removed = set(report.removed)
    found: list[tuple[str, Path]] = []
    for project in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        for pin in sorted(p for p in project.iterdir() if p.is_dir()):
            if f"pinned/{PROJECTS_SUBDIR}/{project.name}/{pin.name}" in removed or pin.name.startswith("."):
                continue  # removed by this cleanup, a `.trash-` leftover or a clone in progress
            sandboxes = pin / SANDBOXES_SUBDIR
            folders = sorted(f for f in sandboxes.iterdir() if f.is_dir()) if sandboxes.is_dir() else []
            found += [(project.name, folder) for folder in folders]
    return found


def named_tags(settings: Settings, report: Report) -> set[str] | None:
    """
    Return the sandbox image tags of every project pin this cleanup keeps (those `report` has not removed).

    None when a pin's sandboxes cannot be read, so no image is taken for an orphan.
    """
    try:
        stocks = stock_folders(settings, report)
    except OSError as exc:
        report.keep("sandbox images", f"a factory pin's stock image cannot be read ({exc})")
        return None
    return tags_on(settings, report, stocks)


def tags_on(settings: Settings, report: Report, stocks: Iterable[Path]) -> set[str] | None:
    """
    Return the tags of the stock images built from `stocks` and of every kept project pin's image built on each.

    Shared with a runner's own cleanup (`fact.cli.leftovers`), whose remaining versions name their stock folders.
    None when a pin's sandboxes cannot be read, so no image is taken for an orphan.
    """
    stocks = [stock for stock in stocks if stock.is_dir()]
    try:
        tags = {stock_tag(stock) for stock in stocks}  # any project's light workspace, and what projects build on
        for project, folder in _project_folders(settings, report):
            tags |= {image_tag(project, folder.name, folder, stock) for stock in stocks}
    except OSError as exc:
        report.keep("sandbox images", f"a project pin's sandboxes cannot be read ({exc})")
        return None
    return tags
