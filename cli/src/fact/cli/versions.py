"""
`fact versions`: the factory's versions, to follow an upgrade while runs go on.

From `GET /versions`: each worker generation, newest first (the current one marked), its worker processes (its
control worker and its runner), each
project version's state in Temporal (current, `DRAINING`, `DRAINED`) and its open runs, then the pins on disk no
generation uses and `pinned/current`. Then the SHA `origin/<ref>` points at in the source tree, without fetching
(`fact dev --follow` fetches every 60 s), and whether an upgrade is due. With the API down, the pins on disk and
`pinned/current` alone.
"""

from typing import Annotated, Any

import httpx
import typer
from fact.cli import api_client, use
from fact.cli.api_client import API, api_error, format_table
from fact.core import pins
from fact.core.generations import SHORT_SHA
from fact.core.settings import REPO_ROOT, Settings, get_settings

CURRENT_MARK = "*"


def _fetch() -> dict[str, Any] | None:
    """Return `GET /versions`, or None when the API does not answer."""
    with api_client.make_client() as client:
        try:
            response = client.get(f"{API}/versions")
        except httpx.HTTPError:
            return None
    response.raise_for_status()
    return response.json()


def _workers(generation: dict[str, Any]) -> list[str]:
    """One cell per worker process of the generation: its control worker, then its runner."""
    cells = []
    for worker in generation["workers"]:
        state = f"running (pid {worker['pid']})" if worker["running"] else "stopped"
        cells.append(f"{worker['role']} {state}")
    if generation["starting"]:
        cells[0] = f"{cells[0]}, starting"
    return cells


def _project_cells(version: dict[str, Any]) -> tuple[str, ...]:
    state = version["state"] or "unknown"
    project = f"{version['project']} (built-in)" if version["built_in"] else version["project"]
    return (project, version["home_sha"][:SHORT_SHA], state, str(version["open_runs"]))


def generation_rows(generations: list[dict[str, Any]]) -> list[tuple[str, ...]]:
    """
    One row per generation and project version (or worker process, whichever are more).

    The generation's own cells are on its first row only; its worker processes, one per row.
    """
    rows: list[tuple[str, ...]] = []
    for g in generations:
        mark = CURRENT_MARK if g["current"] else " "
        workers = _workers(g)
        versions_ = [_project_cells(v) for v in g["projects"]] or [("-", "-", "-", "-")]
        for i in range(max(len(workers), len(versions_))):
            head = (f"{mark} {g['id']}", g["factory_sha"][:SHORT_SHA]) if i == 0 else ("", "")
            worker = workers[i] if i < len(workers) else ""
            cells = versions_[i] if i < len(versions_) else ("", "", "", "")
            rows.append((*head, worker, *cells))
    return rows


def _print_generations(body: dict[str, Any]) -> None:
    if not body["generations"]:
        typer.echo("No worker generations (`fact dev --pinned` records one when it starts a pin's worker).")
    else:
        header = ("GENERATION", "FACTORY", "WORKERS", "PROJECT", "HOME", "TEMPORAL", "OPEN RUNS")
        typer.echo(format_table(header, generation_rows(body["generations"])))
        typer.echo(f"{CURRENT_MARK} current: new runs start on it")
    if error := body.get("temporal_error"):
        typer.echo(f"Temporal state unknown: {error}")
    unused = body["unused_pins"]
    typer.echo("\nPins no generation uses:" if unused else "\nPins no generation uses: none")
    for pin in unused:
        typer.echo(f"  {pin['path']}")


def _print_disk(settings: Settings) -> None:
    found = pins.on_disk(settings.pinned_dir)
    typer.echo("Pins on disk:" if found else "Pins on disk: none")
    for pin in found:
        typer.echo(f"  {pin.label}")


def _print_upgrade(current: str | None, ref: str) -> None:
    try:
        followed = use.resolve_ref(REPO_ROOT, f"origin/{ref}")
    except use.PinError as exc:
        typer.echo(f"origin/{ref}: unknown ({exc})")
        return
    typer.echo(f"origin/{ref}: {followed} (as last fetched)")
    if current is None:
        typer.echo(f"Nothing pinned: `fact use {ref}` pins {followed}.")
    elif followed != current:
        typer.echo(f"Upgrade due: origin/{ref} is {followed}, pinned/current is {current}.")
    else:
        typer.echo(f"Up to date: pinned/current is origin/{ref}.")


def versions(
    *,
    ref: Annotated[str, typer.Option(help="The branch whose `origin/<ref>` an upgrade would pin.")] = "main",
) -> None:
    """List the worker generations, their workers, drainage and open runs, the pins on disk and whether to upgrade."""
    settings = get_settings()
    try:
        body = _fetch()
    except httpx.HTTPStatusError as e:
        raise api_error(e) from e
    if body is None:
        typer.echo(f"The API is down ({settings.api_url}): showing the pins on disk only.")
        _print_disk(settings)
        current = pins.current_sha(settings.pinned_dir)
    else:
        _print_generations(body)
        current = body["current_pin"]
    typer.echo(f"\nCurrent pin: {current or 'none (pin a version with `fact use <ref>`)'}")
    _print_upgrade(current, ref)
