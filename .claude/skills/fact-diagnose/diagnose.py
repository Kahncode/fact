"""
Read-only snapshot of a fact task or run from the running local factory, for diagnosis.

Usage: python -I diagnose.py <link | run id | task key | issue URL> [--api URL] [--data-dir DIR] [--tail N]

Prints the task (state, hold, labels, open notifications), its runs, and for the run in question its status query,
end, steps, every step that did not pass with its outputs and the tail of its log, and the warning and error lines
the factory's logs hold for it. Only GETs the API and reads files: it never writes to the factory.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

RUN_ID = re.compile(r"^[0-9a-f]{32}$")
ISSUE_URL = re.compile(r"github\.com/([^/]+)/([^/]+)/(?:issues|pull)/(\d+)")
UI_PATH = re.compile(r"/projects/([^/]+)/(runs|tasks)/([^/?#]+)")
PASSING = {"passed", "skipped", None}


class Api:
    def __init__(self, base: str, token: str | None) -> None:
        self.base = base.rstrip("/")
        self.token = token

    def get(self, path: str, **params: object) -> object:
        query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        request = urllib.request.Request(f"{self.base}{path}{'?' + query if query else ''}")  # noqa: S310
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - local API
                return json.load(response)
        except urllib.error.HTTPError as error:
            return {"_error": error.code, "_body": error.read().decode(errors="replace")[:500]}


def parse_target(text: str) -> tuple[str | None, str, str]:
    """Return (project, 'run' | 'task', id or key)."""
    text = text.strip()
    if match := UI_PATH.search(text):
        return match[1], match[2][:-1], urllib.parse.unquote(match[3])
    if match := ISSUE_URL.search(text):
        return None, "task", f"gh:{match[1]}/{match[2]}#{match[3]}"
    if RUN_ID.match(text):
        return None, "run", text
    return None, "task", text


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def dump(value: object) -> None:
    print(json.dumps(value, indent=1, default=str)[:4000])


def project_names(api: Api) -> dict[int, str]:
    projects = api.get("/api/v1/projects")
    items = projects.get("items", projects) if isinstance(projects, dict) else projects
    return {p["id"]: p["name"] for p in items or [] if isinstance(p, dict)}


def show_task(api: Api, project: str, key: str) -> None:
    section(f"task {key}")
    task = api.get(f"/api/v1/projects/{project}/tasks/{urllib.parse.quote(key, safe='')}")
    if isinstance(task, dict) and "_error" not in task:
        task.pop("body", None)
        fields = ("title", "state", "labels", "queue", "position", "hold", "hold_detail", "task_hold",
                  "task_hold_detail", "waiting_on", "blocked_by", "gated_by", "failed_runs", "max_failed_runs",
                  "close_reason", "url", "last_run")  # fmt: skip
        dump({k: task.get(k) for k in fields})
    else:
        dump(task)


def show_notifications(api: Api, project: str, run_ids: set[str], key: str | None) -> None:
    section("open notifications (task or its runs)")
    found = api.get(f"/api/v1/projects/{project}/notifications", resolved="false", limit=200)
    items = found.get("items", []) if isinstance(found, dict) else []
    mine = [n for n in items if n.get("run_id") in run_ids or (key and n.get("task_key") == key)]
    for n in mine:
        print(f"- [{n['severity']}] {n['notification_type']} {n['created_at']} run={n.get('run_id')}")
        print(f"  {n['title']}\n  {(n.get('body') or '').strip()[:600]}")
        if n.get("refusal"):
            print(f"  refusal: {n['refusal']}")
    if not mine:
        print("none")


def show_runs(api: Api, key: str) -> list[dict]:
    section("runs of the task, newest first")
    runs = api.get("/api/v1/runs", task_key=key, limit=20)
    items = runs.get("items", runs) if isinstance(runs, dict) else runs
    items = [r for r in items or [] if isinstance(r, dict)]
    for r in items:
        stage = (r.get("current_stage") or {}).get("id")
        print(f"- {r['id']} {r['status']}/{r.get('outcome')} stage={stage} trigger={r['trigger']} "
              f"created={r['created_at']} ended={r.get('ended_at')} prs={[p.get('url') for p in r.get('prs', [])]}")  # fmt: skip
    return items


def tail(path: Path, lines: int) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError as error:
        return f"(cannot read {path}: {error})"


def step_log(data_dir: Path, ref: str | None) -> Path | None:
    if not ref:
        return None
    rel = ref.removeprefix("runs/")
    for candidate in (data_dir / "step-logs" / rel, data_dir / "artifacts" / ref):
        if candidate.exists():
            return candidate
    return None


def show_run(api: Api, run_id: str, data_dir: Path, lines: int) -> dict | None:
    run = api.get(f"/api/v1/runs/{run_id}")
    if not isinstance(run, dict) or "_error" in run:
        section(f"run {run_id}")
        dump(run)
        return None
    section(f"run {run_id}")
    fields = ("workflow_id", "task_key", "workflow_type", "status", "outcome", "trigger", "fact_version",
              "worker_version", "created_at", "started_at", "ended_at", "end", "needs", "prs", "outputs",
              "handoff_ref", "temporal_url")  # fmt: skip
    dump({k: run.get(k) for k in fields})
    if run.get("status") != "finished":
        section("status query (live, from the workflow)")
        dump(api.get(f"/api/v1/runs/{run_id}/status"))
    section("steps")
    for s in run.get("steps", []):
        summary = (s.get("outputs") or {}).get("summary") or ""
        print(f"- {s['stage_id']}#{s['attempt']} {s['executor']} {s['status']}/{s.get('outcome')} "
              f"{s.get('started_at')} -> {s.get('ended_at')} {str(summary)[:160]}")  # fmt: skip
    bad = [s for s in run.get("steps", []) if s.get("outcome") not in PASSING or s.get("status") != "finished"]
    for s in bad[-3:]:
        section(f"step {s['stage_id']}#{s['attempt']} ({s['status']}/{s.get('outcome')})")
        dump(s.get("outputs"))
        log = step_log(data_dir, s.get("log_ref"))
        if log:
            print(f"--- {log} (last {lines} lines)\n{tail(log, lines)}")
        transcript = step_log(data_dir, s.get("transcript_ref"))
        if transcript:
            print(f"--- transcript: {transcript}")
    return run


def show_log_lines(data_dir: Path, run_id: str, limit: int) -> None:
    section(f"warning/error log lines naming the run (newest {limit})")
    run_dir = data_dir / "run"
    logs = sorted(run_dir.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)[:8]
    hits: list[str] = []
    for log in logs:
        try:
            with log.open(encoding="utf-8", errors="replace") as handle:
                hits.extend(
                    f"{log.name}: {line.rstrip()[:400]}"
                    for line in handle
                    if run_id in line and ("[warning" in line or "[error" in line or "Traceback" in line)
                )
        except OSError:
            continue
    print("\n".join(sorted(hits, key=lambda h: h.split(": ", 1)[1])[-limit:]) or "none")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target")
    parser.add_argument("--api", default=os.environ.get("FACT_API_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--data-dir", default=os.environ.get("FACT_DATA_DIR", str(Path.home() / ".fact")))
    parser.add_argument("--tail", type=int, default=60)
    args = parser.parse_args()
    data_dir = Path(args.data_dir).expanduser()
    token_file = data_dir / "local-token"
    api = Api(args.api, token_file.read_text().strip() if token_file.exists() else None)

    project, target, ident = parse_target(args.target)
    run = show_run(api, ident, data_dir, args.tail) if target == "run" else None
    key = run["task_key"] if run else (ident if target == "task" else None)
    if not key:
        return 1
    runs = show_runs(api, key)
    if project is None:
        pid = (run or (runs[0] if runs else {})).get("project_id")
        project = project_names(api).get(pid) if pid else None
    if project:
        show_task(api, project, key)
    if run is None and runs:
        run = show_run(api, runs[0]["id"], data_dir, args.tail)
    if project:
        show_notifications(api, project, {r["id"] for r in runs}, key)
    if run:
        show_log_lines(data_dir, run["id"], 40)
    return 0


if __name__ == "__main__":
    sys.exit(main())
