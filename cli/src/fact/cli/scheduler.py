"""
`fact scheduler on|off|status|run-next`: switch `start_next` on and off (dev only), describe it, step it by hand.

Nothing ticks: the API calls `start_next` when a run ends, a task changes or a sync pass ends. Outside dev there is no
switch (`on`/`off` answer 404).

`status` shows the switch and what `start_next` would do (`GET /scheduler/preview`, from the task mirror, no GitHub):
each runner pool's cap, slots held and active runs, the runs asking for a slot (served first), the ready tasks in start
order, why each one waits, and the usage gate's last answer, which it never reads itself.
`run-next` calls `start_next` once per pool, even while the switch is off (`POST /scheduler/run-next`).
"""

from typing import Any

import httpx
import typer
from fact.cli.api_client import API, api_error, call_api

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
        return call_api(method, f"{API}/scheduler{path}")
    except httpx.HTTPStatusError as e:
        raise api_error(e) from e


def _show_usage(usage: dict[str, Any] | None) -> None:
    if usage is None:
        typer.echo("Usage:     no answer yet (the gate is checked when a task would start)")
        return
    state = usage["state"]
    detail = usage.get("error") or usage.get("reason") or ""
    typer.echo(f"Usage:     {state}" + (f": {detail}" if detail and state != "full" else ""))
    for w in usage.get("windows", []):
        mark = "  FULL" if w["full"] else ""
        typer.echo(
            f"  {w['name']:<17}{w['utilization']:>4.0%} used, reserve {w['reserve']:.0%}, "
            f"resets {w['resets_at'][:16].replace('T', ' ')} UTC{mark}"
        )
    if state == "full" and usage.get("next_call_at"):
        typer.echo(f"  next check {usage['next_call_at'][:16].replace('T', ' ')} UTC")


def _show_preview(preview: dict[str, Any]) -> None:
    for pool in preview.get("pools", []):
        projects = ", ".join(pool.get("projects", [])) or "no project"
        typer.echo(
            f"Pool:      {pool['pool']} ({pool['kind']}): {pool.get('slots', 0)} slots held of max "
            f"{pool['max_concurrent_runs']}, {pool['active']} active ({projects})"
        )
    _show_usage(preview.get("usage"))
    requests = preview.get("requests", [])
    if requests:
        typer.echo("Asking for a slot, served first:")
    for planned in requests:
        request, hold = planned["request"], planned.get("hold")
        why = f"waits ({hold}): {planned['detail']}" if hold else "gets the next slot"
        typer.echo(f"  run {request['run_id']:<26} {request['task_key']:<28} {request['project']:<12} {why}")
    tasks = preview.get("tasks", [])
    if not tasks:
        typer.echo("Ready:     nothing to start")
        return
    typer.echo("Ready, in start order:")
    for planned in tasks:
        task, hold = planned["task"], planned.get("hold")
        why = f"waits ({hold}): {planned['detail']}" if hold else "starts next"
        typer.echo(f"  {task['task_key']:<28} {task['project']:<12} {_priority(task):<16} {why}")


def _priority(task: dict[str, Any]) -> str:
    """Show the task's priority, and its effective priority beside it when a task waiting on it raised it."""
    own, effective = task.get("priority", "medium"), task.get("effective_priority", "medium")
    return own if effective == own else f"{own} (eff. {effective})"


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
    """Show whether the scheduler is on, what it would start next and the Claude usage it last saw."""
    _show(_call("GET", ""))
    _show_preview(_call("GET", "/preview"))


@app.command("run-next")
def run_next() -> None:
    """Start the next ready task of each pool now, even while the scheduler is off."""
    for result in _call("POST", "/run-next"):
        pool = result["pool"]
        for skipped in result.get("skipped", []):
            typer.echo(f"{pool}: skipped {skipped['task_key']}: {skipped['reason']}")
        for run in result.get("started", []):
            typer.echo(f"{pool}: started {run['workflow_id']} ({run['temporal_url']})")
        if not result.get("started"):
            typer.echo(f"{pool}: nothing started: {result.get('reason') or 'nothing ready'}")
