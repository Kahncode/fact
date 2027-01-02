"""A project's `.fact/` for the `fact.sdk.check` tests: one small workflow, the prompts it reads and its route hook."""

import re
import uuid
from pathlib import Path

from fact.core.version import VERSION

PROJECT = f"""name: acme
fact: "~{VERSION}"
repositories: [{{full_name: acme/app, role: app}}]
"""

WORKFLOW = """
from fact.sdk import Agent, Checks, Workflow, workflow


@workflow("{name}")
class Small(Workflow):
    implement = Agent("Implement")
    checks = Checks(["lint", "test"], fix=implement)

    async def steps(self) -> None:
        await self.implement()
        await self.checks()
"""


# routes every task to the workflow `small.py` defines, whatever its class is named
ROUTE = """
from fact.sdk import TaskInfo, Workflow, route

from ..workflows import small


@route
def route(task: TaskInfo) -> type[Workflow]:
    return next(v for v in vars(small).values() if isinstance(v, type) and issubclass(v, Workflow) and v is not Workflow)
"""


def write_project(
    root: Path, workflow: str = WORKFLOW, fact_range: str = f"~{VERSION}", route: str | None = ROUTE
) -> Path:
    """Write a project's `.fact/` with one workflow (its name unique per test), the prompts it reads and `route`."""
    name = f"small_{uuid.uuid4().hex[:8]}"
    fact_dir = root / ".fact"
    (fact_dir / "workflows").mkdir(parents=True)
    (fact_dir / "prompts").mkdir()
    project = PROJECT.replace("{name}", name).replace(f"~{VERSION}", fact_range)
    (fact_dir / "project.yaml").write_text(project, encoding="utf-8")
    (fact_dir / "workflows" / "small.py").write_text(workflow.replace("{name}", name), encoding="utf-8")
    if route is not None:
        (fact_dir / "hooks").mkdir()
        (fact_dir / "hooks" / "route.py").write_text(route, encoding="utf-8")
    for prompt in ("implement", "fix_checks", "answer"):
        (fact_dir / "prompts" / f"{prompt}.md").write_text("Do it.\n", encoding="utf-8")
    return fact_dir


def workflow_name(fact_dir: Path) -> str:
    """Return the name `write_project` gave its workflow (`@workflow("small_<id>")` in `small.py`)."""
    text = (fact_dir / "workflows" / "small.py").read_text(encoding="utf-8")
    found = re.search(r'@workflow\("(\w+)"\)', text)
    assert found is not None
    return found.group(1)


INTERACTIVE = """
from fact.sdk import Interactive, Workflow, workflow
from pydantic import BaseModel


class Proposal(BaseModel):
    tasks: list[str]


@workflow("{name}")
class Talk(Workflow):
    plan = Interactive("Plan", prompt="talk", output=Proposal)

    async def steps(self) -> None:
        await self.plan(commit=self.commit)

    async def commit(self, proposal: Proposal) -> None: ...
"""
