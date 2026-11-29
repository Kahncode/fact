"""`fact run`, `fact runs`, `fact status`, `fact gate`, `fact steer` and `fact stop`: start, follow, answer, stop runs."""

from datetime import datetime
from typing import Annotated, Any
from urllib.parse import quote

import httpx
import typer
from fact.cli import projects
from fact.cli.projects import format_table
from fact.core.enums import RunStatus
from fact.core.gates import GateDecision
from fact.core.generations import SHORT_SHA
from fact.core.settings import get_settings

API = "/api/v1"
WORKFLOW_ID_PREFIX = "run-"
SECONDS_PER_MINUTE = 60
HTTP_CONFLICT = 409
RUNS_DEFAULT = 50
RUNS_MAX = 200  # the most `GET /runs` lists at once


def _fail(message: str) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(1)


def call_api(method: str, path: str, **kwargs: Any) -> Any:  # noqa: ANN401
    """
    Call the API and return its JSON; HTTP errors come back as `httpx.HTTPStatusError` for the caller to read.

    The client retries for a few seconds while the API restarts (`projects.make_client`); still unreachable, it fails.
    """
    with projects.make_client() as client:
        try:
            response = client.request(method, path, **kwargs)
        except httpx.HTTPError as e:
            msg = f"cannot reach the API at {client.base_url} ({e}). Is `fact dev` running?"
            raise _fail(msg) from e
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as e:
        msg = f"unexpected API response: {response.text[:200]}"
        raise _fail(msg) from e


def _detail(e: httpx.HTTPStatusError) -> Any:  # noqa: ANN401
    try:
        return e.response.json().get("detail", e.response.text)
    except ValueError, AttributeError:
        return e.response.text


def api_error(e: httpx.HTTPStatusError) -> typer.Exit:
    return _fail(f"API answered {e.response.status_code}: {_detail(e)}")


def run(
    task_key: Annotated[str, typer.Argument(help="Task key, such as task:M1-02 or gh:owner/repo#12.")],
    *,
    force_deps: Annotated[
        bool, typer.Option("--force-deps", help="Start even if dependencies are not done or an ancestor is not ready.")
    ] = False,
    project: Annotated[
        str | None, typer.Option(help="Project holding the task; found from the key if omitted.")
    ] = None,
) -> None:
    """Start the project's workflow for a task."""
    body = {"task_key": task_key, "project": project, "override_deps": force_deps}
    try:
        started = call_api("POST", f"{API}/runs/start", json=body)
    except httpx.HTTPStatusError as e:
        detail = _detail(e)
        if e.response.status_code == HTTP_CONFLICT and isinstance(detail, dict) and "missing_deps" in detail:
            missing = ", ".join(detail["missing_deps"])
            msg = f"{task_key} has unfinished dependencies: {missing}. Use --force-deps to start anyway."
            raise _fail(msg) from e
        if e.response.status_code == HTTP_CONFLICT and isinstance(detail, dict) and "not_ready_ancestor" in detail:
            ancestor = detail["not_ready_ancestor"]
            msg = f"{task_key} is under {ancestor}, which is not marked ready. Use --force-deps to start anyway."
            raise _fail(msg) from e
        raise api_error(e) from e
    typer.echo(f"Started {started['workflow_id']} ({started['workflow_type']}, project {started['project']})")
    typer.echo(f"Run:      {started['run_id']}")
    typer.echo(f"Temporal: {started['temporal_url']}")


def _cost(value: object, *, agent: bool = False) -> str:
    """Format a reported cost; an agent step whose harness reported none reads `unknown`, never $0."""
    if value is None:
        return "unknown" if agent else "-"
    return f"${float(str(value)):.2f}"


def _run_usage(r: dict[str, Any]) -> list[str]:
    cost = _cost(r["cost_usd"])
    if unknown := r.get("cost_unknown_steps"):
        cost += f" (+ {unknown} agent steps with no reported cost)"
    fresh = r["tokens_in"] - r["cache_read_tokens"] - r["cache_write_tokens"]
    tokens = f"in {fresh}, cache read {r['cache_read_tokens']}, cache write {r['cache_write_tokens']}"
    return [f"Cost:     {cost}", f"Tokens:   {tokens}, out {r['tokens_out']}"]


def list_runs(
    *,
    project: Annotated[str | None, typer.Option(help="Only this project's runs.")] = None,
    status: Annotated[str | None, typer.Option(help="Only runs with this status, such as running.")] = None,
    limit: Annotated[int, typer.Option(min=1, max=RUNS_MAX, help="Show at most this many runs.")] = RUNS_DEFAULT,
    offset: Annotated[int, typer.Option(min=0, help="Skip this many runs first.")] = 0,
) -> None:
    """List runs, active ones first, then the newest; a page of `--limit` after `--offset`."""
    filters = {k: v for k, v in {"project": project, "status": status}.items() if v is not None}
    try:
        runs = call_api("GET", f"{API}/runs", params={**filters, "limit": limit, "offset": offset})
        more = len(runs) == limit and call_api(
            "GET", f"{API}/runs", params={**filters, "limit": 1, "offset": offset + limit}
        )
    except httpx.HTTPStatusError as e:
        raise api_error(e) from e
    if not runs:
        typer.echo("No runs.")
        return
    rows = [
        (
            r["workflow_id"],
            r["status"],
            r["outcome"] or "-",
            ", ".join(_output(o) for o in r["outputs"]) or "-",
            _build(r["worker_version"]),
            _cost(r["cost_usd"]),
            r["created_at"][:19],
            r["id"],
        )
        for r in runs
    ]
    typer.echo(format_table(("WORKFLOW", "STATUS", "OUTCOME", "OUTPUTS", "BUILD", "COST", "CREATED", "RUN"), rows))
    if more:
        shown = f"{offset + 1}-{offset + len(runs)}"
        typer.echo(f"Showing runs {shown}; more follow: --offset {offset + limit}.")


def _output(output: dict[str, Any], *, url: bool = False) -> str:
    """One output, such as `change_set merged`, with its link when `url`."""
    text = " ".join(part for part in (output["kind"], output["state"]) if part)
    return f"{text} {output['url']}" if url and output["url"] else text


def _build(worker_version: str | None) -> str:
    """Return the factory SHA part of a version id (`<factory SHA[:12]>+<home SHA>`); `-` before the run started."""
    return worker_version.partition("+")[0][:SHORT_SHA] if worker_version else "-"


def _duration(start: str | None, end: str | None) -> str:
    if not start or not end:
        return "-"
    seconds = int((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())
    minutes, secs = divmod(max(seconds, 0), SECONDS_PER_MINUTE)
    return f"{minutes}m{secs:02d}s" if minutes else f"{secs}s"


def _find_run(ref: str) -> dict[str, Any]:
    if ref.startswith(WORKFLOW_ID_PREFIX):
        matches = call_api("GET", f"{API}/runs", params={"workflow_id": ref})
        if not matches:
            msg = f"no run with workflow id {ref}"
            raise _fail(msg)
        ref = matches[0]["id"]
    return call_api("GET", f"{API}/runs/{quote(ref, safe='')}")


def _count(value: int | None) -> str:
    return "-" if value is None else f"{value:,}"


def _links(step: dict[str, Any], base: str) -> str:
    refs = [(name, step[key]) for name, key in (("log", "log_ref"), ("transcript", "transcript_ref")) if step[key]]
    return " ".join(f"{name}: {base}{API}/artifacts/{ref}" for name, ref in refs) or "-"


def status(run_ref: Annotated[str, typer.Argument(metavar="RUN", help="Run id or workflow id (run-...).")]) -> None:
    """Show a run with its steps, durations, outcome, cost and log links."""
    try:
        run_detail = _find_run(run_ref)
    except httpx.HTTPStatusError as e:
        raise api_error(e) from e
    r = run_detail
    typer.echo(f"{r['workflow_id']}  {r['task_key']}  ({r['workflow_type']})")
    typer.echo(f"Run:      {r['id']}")
    typer.echo(f"Status:   {r['status']}  outcome: {r['outcome'] or '-'}")
    for output in r["outputs"]:
        typer.echo(f"Output:   {_output(output, url=True)}")
    typer.echo(f"Duration: {_duration(r['started_at'], r['ended_at'])}  machine: {r['machine_seconds']:.0f}s")
    typer.echo(f"Build:    {r['worker_version'] or '-'}  home: {r['home_sha'] or '-'}")
    typer.echo(f"Version:  fact {r.get('fact_version') or '-'}  config: {r.get('config_version') or '-'}")
    for line in _run_usage(r):
        typer.echo(line)
    if r["status"] != RunStatus.FINISHED:
        for line in _live_lines(r["id"]):
            typer.echo(line)
    if not r["steps"]:
        typer.echo("\nNo steps yet.")
        return
    base = get_settings().api_url.rstrip("/")
    rows = [
        (
            s["stage_id"],
            s["name"] or "-",
            str(s["attempt"]),
            s["kind"],
            s["status"],
            s["outcome"] or "-",
            _duration(s["started_at"], s["ended_at"]),
            _count(s["turns"]),
            _count(s["peak_context_tokens"]),
            _cost(s["cost_usd"], agent=s["harness"] is not None) + (" (cut short)" if s["usage_partial"] else ""),
            _links(s, base),
        )
        for s in r["steps"]
    ]
    typer.echo("")
    headers = ("STAGE", "NAME", "#", "KIND", "STATUS", "OUTCOME", "TIME", "TURNS", "PEAK CTX", "COST", "LINKS")
    typer.echo(format_table(headers, rows))


def _live(run_id: str) -> dict[str, Any]:
    return call_api("GET", f"{API}/runs/{quote(run_id, safe='')}/status")


def _live_lines(run_id: str) -> list[str]:
    """
    Describe the open gate, and why the run waits without one, from the workflow's status query.

    A failed query is shown, not fatal.
    """
    try:
        live = _live(run_id)
    except httpx.HTTPStatusError as e:
        return [f"Gate:     unknown ({_detail(e)})"]
    gate = live["gate"]
    if gate is None:
        lines = ["Gate:     none open"]
    else:
        where = f"{gate['kind']}, {gate['stage_id']} #{gate['attempt']}"
        lines = [f"Gate:     {gate['gate_id']} ({where}) open since {gate['opened_at'][:19]}"]
    if waiting := live.get("waiting"):
        lines.append(f"Waiting:  {waiting}")
    return lines


def gate(
    run_ref: Annotated[str, typer.Argument(metavar="RUN", help="Run id or workflow id (run-...).")],
    decision: Annotated[GateDecision, typer.Argument(help="approve or reject.")],
    *,
    note: Annotated[str, typer.Option(help="Note for the run, such as why you reject.")] = "",
    gate_id: Annotated[
        str | None, typer.Option("--gate", help="Gate id to answer; the run's open gate if omitted.")
    ] = None,
) -> None:
    """Answer the gate a run is waiting at."""
    try:
        run_id = _find_run(run_ref)["id"]
        if gate_id is None:
            open_gate = _live(run_id)["gate"]
            if open_gate is None:
                msg = f"{run_ref} has no open gate"
                raise _fail(msg)
            gate_id = str(open_gate["gate_id"])
        path = f"{API}/runs/{quote(run_id, safe='')}/gates/{quote(gate_id, safe='')}"
        call_api("POST", path, json={"decision": decision.value, "note": note})
    except httpx.HTTPStatusError as e:
        raise api_error(e) from e
    typer.echo(f"Answered gate {gate_id} of {run_ref}: {decision.value}")


def steer(
    run_ref: Annotated[str, typer.Argument(metavar="RUN", help="Run id or workflow id (run-...).")],
    text: Annotated[str, typer.Argument(help="Instructions for the run's next agent session.")],
) -> None:
    """Add instructions to a run's next agent session; a running session is not interrupted."""
    try:
        run_id = _find_run(run_ref)["id"]
        call_api("POST", f"{API}/runs/{quote(run_id, safe='')}/instructions", json={"text": text})
    except httpx.HTTPStatusError as e:
        raise api_error(e) from e
    typer.echo(f"Queued instructions for {run_ref}'s next agent session.")


def stop(
    run_ref: Annotated[str, typer.Argument(metavar="RUN", help="Run id or workflow id (run-...).")],
    *,
    reason: Annotated[str, typer.Option(help="Why, for the handoff note the next run gets.")] = "",
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Terminate the workflow now, even with no worker for its version: no handoff note, no teardown.",
        ),
    ] = False,
) -> None:
    """Stop a run: it ends `stopped`, keeping its branch and PRs; `fact run` then restarts the task on the latest code."""
    try:
        run_id = _find_run(run_ref)["id"]
        body = {"reason": reason, "force": force}
        stopped = call_api("POST", f"{API}/runs/{quote(run_id, safe='')}/stop", json=body)
    except httpx.HTTPStatusError as e:
        raise api_error(e) from e
    if force:
        typer.echo(f"Stopped {run_ref}: terminated, recorded `stopped` (forced), with no handoff note.")
        if hold_error := stopped.get("hold_error"):
            typer.echo(f"warning: the task was not held: {hold_error}", err=True)
        typer.echo(f"Its workspace is kept: delete {get_settings().workspaces_dir / run_id} by hand.")
        typer.echo("Then start the task again with `fact run`; the new run reuses the branch and the PR.")
        return
    typer.echo(
        f"Stopping {run_ref}: it ends `stopped` once its worker writes the handoff note and removes its workspace."
    )
    typer.echo("Then start the task again with `fact run`; the new run reuses the branch and the PR.")
