"""
What the repositories of the seeded API's fake GitHub hold (`scripts/seeded_github.py`): each one's `.fact/` files.

`answer` serves them as GitHub's contents API does: a file's text, or a folder's listing, on the default branch.
"""

import httpx
import seeded_roles

OWNER = "example"
PROJECT_FILE = ".fact/project.yaml"

# `demo`, the main project (`seeded_demo.py`): its settings and its workflow `standard`, settings and code
DEMO_YAML = f"""name: demo
fact: ">=0.0.0"
repositories:
  - full_name: {OWNER}/demo
    role: app
task_source:
  type: github
  repo: {OWNER}/demo
workflows:
  chat: chat
experiments:
  verify_tool:
    description: Give implement a verify tool that runs lint and tests in its session, to cut checks fixes.
    scorers: [code_quality]
    variants:
      tool: {{probability: 0.5}}
benchmarks:
  repetitions: 2
  scorers: [code_quality]
"""
WORKFLOW_PY = """from fact.sdk import ChangeSet, Workflow, workflow


@workflow("standard")
class Standard(Workflow):
    ship = ChangeSet(merge_method="rebase")
"""
WORKFLOW_YAML = """stages:
  implement:
    prompt: implement
"""
SHOP_YAML = f"""name: shop
fact: ">=0.0.0"
repositories:
  - full_name: {OWNER}/shop
    role: app
task_source:
  type: github
  repo: {OWNER}/shop
"""

# `empty`, a project with nothing in it, for its tabs' empty states (`seeded_api.py`)
EMPTY_YAML = f"""name: empty
fact: ">=0.0.0"
repositories:
  - full_name: {OWNER}/empty
    role: app
task_source:
  type: github
  repo: {OWNER}/empty
"""


# Each repository the GitHub App reaches, with its files: path -> text
HOMES: dict[str, dict[str, str]] = {
    f"{OWNER}/demo": {
        PROJECT_FILE: DEMO_YAML,
        ".fact/workflows/standard.yaml": WORKFLOW_YAML,
        ".fact/workflows/standard.py": WORKFLOW_PY,
    },
    f"{OWNER}/shop": {PROJECT_FILE: SHOP_YAML},
    f"{OWNER}/no-config": {},
    f"{OWNER}/broken": {PROJECT_FILE: "name: [broken\n"},
    f"{OWNER}/widgets": {},  # the home of `widgets`, onboarding (`seeded_onboarding.py`)
    f"{OWNER}/empty": {PROJECT_FILE: EMPTY_YAML},  # the home of `empty`, no task, run or notification (`seeded_api.py`)
    seeded_roles.HOME: {PROJECT_FILE: seeded_roles.PROJECT_YAML},  # the home of `vault`, private (`seeded_roles.py`)
}


def answer(repo: str, path: str) -> httpx.Response | None:
    """Answer `GET /repos/{repo}/contents/{path}`: the file, or the files directly in the folder; None for neither."""
    files = HOMES[repo]
    if path in files:
        return httpx.Response(200, text=files[path])
    names = [f.removeprefix(f"{path}/") for f in files if f.startswith(f"{path}/")]
    listing = [{"name": name, "type": "file"} for name in names if "/" not in name]
    return httpx.Response(200, json=listing) if listing else None
