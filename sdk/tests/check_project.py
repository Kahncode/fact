"""A project's `.fact/` for the `fact.sdk.check` tests: one small workflow and the prompts it reads."""

import uuid
from pathlib import Path

from fact.core.version import VERSION

PROJECT = f"""name: acme
fact: "~{VERSION}"
repositories: [{{full_name: acme/app, role: app}}]
workflows: {{default: {{name}}}}
"""

WORKFLOW = """
from fact.sdk import Agent, Checks, Workflow, workflow


@workflow("{name}")
class Small(Workflow):
    implement = Agent("Implement")
    checks = Checks("Lint and test", ["lint", "test"], fix=implement)

    async def steps(self) -> None:
        await self.implement()
        await self.checks()
"""


def write_project(root: Path, workflow: str = WORKFLOW, fact_range: str = f"~{VERSION}") -> Path:
    """Write a project's `.fact/` with one workflow (its name unique per test) and the prompts it reads."""
    name = f"small_{uuid.uuid4().hex[:8]}"
    fact_dir = root / ".fact"
    (fact_dir / "workflows").mkdir(parents=True)
    (fact_dir / "prompts").mkdir()
    project = PROJECT.replace("{name}", name).replace(f"~{VERSION}", fact_range)
    (fact_dir / "project.yaml").write_text(project, encoding="utf-8")
    (fact_dir / "workflows" / "small.py").write_text(workflow.replace("{name}", name), encoding="utf-8")
    for prompt in ("implement", "fix_checks", "answer"):
        (fact_dir / "prompts" / f"{prompt}.md").write_text("Do it.\n", encoding="utf-8")
    return fact_dir
