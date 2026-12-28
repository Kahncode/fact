"""
`fact scheduler on|off|status|run-next`: switch `start_next` on and off (dev only), describe it, step it by hand.

Nothing ticks: the API calls `start_next` when a run ends, a task changes or a foreman pass ends. Outside dev there is no
switch (`on`/`off` answer 404).

`status` shows the switch and what `start_next` would do (`GET /scheduler/preview`, from the task mirror, no GitHub):
each runner pool's priority, cap, slots held and active runs, its pause (until when, who set it, why), its connected runners
(machine id, slots free of how many, last seen) or why none takes a new run, the runs asking for a slot (served first), each project's
first ready tasks in start order, with the background run a kept start goes to, the pool each would get or why it waits,
and how many more are ready.
`run-next` calls `start_next` once per project, even while the switch is off (`POST /scheduler/run-next`).
"""

from typing import Any

import httpx
import typer
from fact.cli.api_client import api_error, call_api
from fact.core.api_paths import API_PREFIX
from fact.core.run_links import run_link
from fact.core.settings import get_settings

app = typer.Typer(help="The scheduler: starts ready tasks on events while it is on.", no_args_is_help=True)


def _show(state: dict[str, Any]) -> None:
    if state["switch"]:
        typer.echo(
            f"Scheduler: {'on' if state['on'] else 'off'} (starts work on events: run ends, task changes, syncs)"
        )
    else:
        typer.echo("Scheduler: on (starts work on events: run ends, task changes, syncs)")


def _call(method: str, path: str) -> Any:  # noqa: ANN401 - an object, or a list for run-next
    try:
        return call_api(method, f"{API_PREFIX}/scheduler{path}")
    except httpx.HTTPStatusError as e:
        raise api_error(e) from e


def _utc(at: str) -> str:
    return f"{at[:16].replace('T', ' ')} UTC"


def _show_runners(pool: dict[str, Any]) -> None:
    """Show the pool's pause and connected runners, and why they take no new run when they do not."""
    if pause := pool.get("pause"):
        until = f"until {_utc(pause['paused_until'])}" if pause.get("paused_until") else "until resumed"
        typer.echo(f"  paused {until} by {pause['set_by']}: {pause['reason']}")
    for runner in pool.get("runners", []):
        typer.echo(
            f"  runner {runner['machine_id']}: {runner['free']} of {runner['slots']} slots free, "
            f"last seen {_utc(runner['last_seen'])}"
        )
    if pool.get("hold"):
        typer.echo(f"  no new run: {pool['hold']}")


def _show_preview(preview: dict[str, Any]) -> None:
    for pool in preview.get("pools", []):
        cap = pool["max_concurrent_runs"]
        typer.echo(
            f"Pool:      {pool['pool']} ({pool['pool_type']}): priority {pool['priority']}, {pool.get('slots', 0)} "
            f"slots held{f' of max {cap}' if cap is not None else ', no limit'}, {pool['active']} active"
        )
        _show_runners(pool)
    requests = preview.get("requests", [])
    if requests:
        typer.echo("Asking for a slot, served first:")
    for planned in requests:
        request, hold = planned["request"], planned.get("hold")
        why = f"waits ({hold}): {planned['detail']}" if hold else f"gets the next slot, on {planned['pool']}"
        typer.echo(f"  run {request['run_id']:<26} {request['task_key']:<28} {request['project']:<12} {why}")
    _show_ready(preview.get("tasks", []), preview.get("background", []))
    for load in preview.get("projects", []):
        if more := load.get("more_ready"):
            typer.echo(f"  and {more} more ready in {load['project']}")


def _show_ready(tasks: list[dict[str, Any]], background: list[dict[str, Any]]) -> None:
    if not tasks:
        typer.echo("Ready:     nothing to start")
        return
    typer.echo("Ready, in start order:")
    kept = {planned["before"]: planned for planned in background}
    for planned in tasks:
        task, hold = planned["task"], planned.get("hold")
        if (first := kept.get(task["task_key"])) is not None:  # the start kept for a background run
            run = first["run"]
            why = (
                f"waits ({first['hold']}): {first['detail']}"
                if first.get("hold")
                else f"starts next, on {first['pool']}"
            )
            typer.echo(f"  {run['task_key']:<28} {first['project']:<12} {run['trigger']:<8} {why}")
        why = f"waits ({hold}): {planned['detail']}" if hold else f"starts next, on {planned['pool']}"
        if not hold and planned.get("detail"):  # it keeps its turn: its route answer has not come yet
            why = planned["detail"]
        typer.echo(f"  {task['task_key']:<28} {task['project']:<12} {task.get('priority', 'medium'):<8} {why}")


@app.command("on")
def on() -> None:
    """Turn the scheduler on (dev only): ready tasks start by themselves, the free slots at once."""
    _show(_call("POST", "/on"))


@app.command("off")
def off() -> None:
    """Turn the scheduler off (dev only, across API restarts): no new run starts by itself."""
    _show(_call("POST", "/off"))


@app.command("status")
def status() -> None:
    """Show whether the scheduler is on, each pool's runners and what it would start next."""
    _show(_call("GET", ""))
    _show_preview(_call("GET", "/preview"))


@app.command("run-next")
def run_next() -> None:
    """Start the next ready task of each project now, even while the scheduler is off."""
    for result in _call("POST", "/run-next"):
        project = result["project"]
        for skipped in result.get("skipped", []):
            typer.echo(f"{project}: skipped {skipped['task_key']}: {skipped['reason']}")
        for run in result.get("started", []):
            link = run_link(get_settings(), run["project"], run["run_id"]) or "no link: ui.url is not set"
            typer.echo(f"{project}: started {run['workflow_id']} ({link})")
        if not result.get("started"):
            typer.echo(f"{project}: nothing started: {result.get('reason') or 'nothing ready'}")
