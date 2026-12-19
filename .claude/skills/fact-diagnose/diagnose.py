"""
Read-only snapshot of a fact project, task or run from the local or the hosted factory, for diagnosis.

Usage: python -I diagnose.py <link | run id | task key | issue URL> [--api URL] [--data-dir DIR] [--tail N]

A link to the hosted factory is read there with the API token in `FACT_API_TOKEN`; anything else is read from the local
factory with its `local-token`. Each credential goes to its own factory and to no other host.

Prints the task (state, hold, labels, open notifications), its runs, and for the run in question its status query,
end, steps, every step that did not pass with its outputs and the tail of its log, and the warning and error lines
the factory's logs hold for it. For a project link: the project, its problems, workflows, tasks and open notifications.
The hosted factory's logs are not on this machine, so they are left out. Only GETs the API and reads files: it never writes to the factory.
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
PROJECT_PATH = re.compile(r"^https?://[^/]+/projects/([^/?#]+)")
LOCAL_API = "http://127.0.0.1:8000"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
HOSTED_API = "https://app.sofact.dev"
PASSING = {"passed", "skipped", None}


class Api:
    def __init__(self, base: str, token: str | None) -> None:
        self.base = base.rstrip("/")
        self.token = token

    def get(self, path: str, **params: object) -> object:
        query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        request = urllib.request.Request(f"{self.base}{path}{'?' + query if query else ''}")  # noqa: S310
        if self.token:
            # unredirected: a redirect to another host never carries the credential
            request.add_unredirected_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - local API
                return json.load(response)
        except urllib.error.HTTPError as error:
            return {"_error": error.code, "_body": error.read().decode(errors="replace")[:500]}


def is_hosted(url: str) -> bool:
    """Whether the URL is the hosted factory's own origin, over HTTPS."""
    found, hosted = urllib.parse.urlsplit(url), urllib.parse.urlsplit(HOSTED_API)
    return (found.scheme, found.netloc) == (hosted.scheme, hosted.netloc)


def api_of(target: str) -> str:
    """Return the API a target is read from: the hosted factory for its own links, else the local one."""
    return HOSTED_API if is_hosted(target) else os.environ.get("FACT_API_URL", LOCAL_API)


def credential(api: str, data_dir: Path) -> str | None:
    """Return the API's own credential: the hosted factory's API token, the local factory's token, none for any other."""
    if is_hosted(api):
        return os.environ.get("FACT_API_TOKEN")
    token_file = data_dir / "local-token"
    if urllib.parse.urlsplit(api).hostname in LOCAL_HOSTS and token_file.exists():
        return token_file.read_text().strip()
    return None


def parse_target(text: str) -> tuple[str | None, str, str]:
    """Return (project, 'run' | 'task' | 'project', id, key or name)."""
    text = text.strip()
    if match := UI_PATH.search(text):
        return match[1], match[2][:-1], urllib.parse.unquote(match[3])
    if match := ISSUE_URL.search(text):
        return None, "task", f"gh:{match[1]}/{match[2]}#{match[3]}"
    if match := PROJECT_PATH.match(text):
        return match[1], "project", match[1]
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


def show_project(api: Api, name: str) -> bool:
    """Print what the project's pages show, and why they would be empty; False when the API refuses the project."""
    base = f"/api/v1/projects/{name}"
    section(f"project {name}")
    project = api.get(base)
    if not isinstance(project, dict) or "_error" in project:
        dump(project)
        return False
    fields = ("status", "access", "visibility", "home_repo", "repositories", "paused", "held", "open_runs", "pool",
              "settings_error", "config_pushes")  # fmt: skip
    dump({k: project.get(k) for k in fields})
    section("onboarding")
    dump(api.get(f"{base}/onboarding"))
    section("problems")
    dump(api.get(f"{base}/problems"))
    section("workflows")
    found = api.get(f"{base}/workflows")
    names = [w["name"] for w in found.get("workflows", [])] if isinstance(found, dict) else []
    dump({"workflows": names, "error": found.get("error")} if names or "error" in found else found)
    section("open tasks")
    tasks = api.get(f"{base}/tasks", limit=200)
    if isinstance(tasks, dict):
        dump(tasks)
    else:
        for t in tasks or []:
            print(f"- {t['key']} {t['state']} queue={t.get('queue')} hold={t.get('hold')} {t['title']}")
        print(f"{len(tasks or [])} tasks")
    show_notifications(api, name)
    return True


def show_notifications(api: Api, project: str, run_ids: set[str] | None = None, key: str | None = None) -> None:
    """Print the project's open notifications: those of the task or its runs, all of them without `run_ids`."""
    section("open notifications" if run_ids is None else "open notifications (task or its runs)")
    found = api.get(f"/api/v1/projects/{project}/notifications", resolved="false", limit=200)
    items = found.get("items", []) if isinstance(found, dict) else []
    mine = [n for n in items if run_ids is None or n.get("run_id") in run_ids or (key and n.get("task_key") == key)]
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
    parser.add_argument("--api", help="the API to read, instead of the one the link names")
    parser.add_argument("--data-dir", default=os.environ.get("FACT_DATA_DIR", str(Path.home() / ".fact")))
    parser.add_argument("--tail", type=int, default=60)
    args = parser.parse_args()
    data_dir = Path(args.data_dir).expanduser()
    base = args.api or api_of(args.target.strip())
    token = credential(base, data_dir)
    if token is None and is_hosted(base):
        print(f"FACT_API_TOKEN is not set: create a Read token on {HOSTED_API}/account/api-tokens", file=sys.stderr)
        return 2
    api = Api(base, token)

    project, target, ident = parse_target(args.target)
    if target == "project":
        return 0 if show_project(api, ident) else 1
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
    if run and not is_hosted(base):
        show_log_lines(data_dir, run["id"], 40)
    return 0


if __name__ == "__main__":
    sys.exit(main())
