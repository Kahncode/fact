# Examples

Whole `.fact/` folders, each passing [the check](check.md) at this version. A path is under the repository's root.

## A pnpm project with a sandbox of its own

The project's commands need pnpm and a browser for its end-to-end tests, which fact's stock image lacks. A sandbox of
the project's own adds them on top of the stock image, and `default_sandbox` names it for every workflow.

`.fact/project.yaml`:

````yaml
# The project's fact config, on fact's stock workflows; its runs use the sandbox in sandboxes/web/.
name: storefront
fact: ">=0.31"
extends: stock
repositories:
  - full_name: acme/storefront
    role: app
    default_branch: main
task_source:
  type: github
  repo: acme/storefront
workflows:
  plan: plan
pools:
  - name: default
default_sandbox: web
classify: {}
````

`.fact/repo.yaml`:

````yaml
# This repository's commands, as its CI runs them: pnpm, and Playwright's Chromium for the end-to-end tests.
setup:
  - [pnpm, install, --frozen-lockfile]
  - [pnpm, exec, playwright, install, chromium]
lint:
  - [pnpm, lint]
test:
  - [pnpm, test]
  - [pnpm, exec, playwright, test]
build:
  - [pnpm, build]
````

`.fact/sandboxes/web/Dockerfile`:

````dockerfile
# fact's stock image with pnpm (through corepack) and the system libraries Chromium needs, for Playwright. The browser
# itself comes with the project's own Playwright version, installed by `setup` in .fact/repo.yaml.
ARG FACT_STOCK_IMAGE
FROM ${FACT_STOCK_IMAGE}
USER root
RUN corepack enable \
    && npx --yes playwright install-deps chromium
USER fact
````

## A workflow, a route and a scheduled task of the project's own

The project keeps fact's stock workflows and adds its own: `quick`, for trivial tasks, implements and checks the change
and opens its PR for a person to review, without the stock workflow's review session. Its `route` hook replaces the
stock one, sending trivial tasks to `quick` and every other to the stock `standard`, which it imports from the base. A
scheduled task runs the stock `report` workflow every Monday with a prompt of the project's own.

`.fact/hooks/route.py`:

````python
"""Which workflow a task's run takes: trivial tasks run `quick`, every other the stock `standard`."""

from fact.sdk import TaskInfo, Workflow, route

from ..workflows.quick import Quick
from ..workflows.standard import Standard


@route
def route(task: TaskInfo) -> type[Workflow]:
    return Quick if task.complexity == "trivial" else Standard
````

`.fact/project.yaml`:

````yaml
# The project's fact config, on fact's stock workflows, with a workflow, a route hook and a schedule of its own.
name: billing
fact: ">=0.40"
extends: stock
repositories:
  - full_name: acme/billing
    role: app
    default_branch: main
task_source:
  type: github
  repo: acme/billing
workflows:
  plan: plan
pools:
  - name: default
classify: {}
````

`.fact/prompts/dependency_report.md`:

````markdown
# Report the dependencies to upgrade

Read the repository's dependency manifests and lockfiles in the workspace. For each dependency with a newer release that
fixes a security issue, or more than one major version behind, propose one task: what to upgrade, from which version to
which, and what in the code the upgrade touches. Change no file.
````

`.fact/repo.yaml`:

````yaml
# This repository's commands, as its CI runs them.
setup:
  - [uv, sync, --locked]
lint:
  - [uv, run, ruff, check, .]
test:
  - [uv, run, pytest, -q]
build: []
````

`.fact/schedules/dependency_report.yaml`:

````yaml
# Every Monday at 06:00 UTC, the stock `report` workflow reads the dependencies and files what to upgrade as planned
# tasks, with the project's own prompt.
title: Dependency report
cron: "0 6 * * 1"
workflow: report
prompt: dependency_report
type: chore
priority: low
````

`.fact/workflows/quick.py`:

````python
"""Quick: implement a small task, loop lint and test, and open the PR for a person to review."""

from fact.sdk import Agent, ChangeSet, Checks, RunResult, Workflow, claude_code, workflow


@workflow("quick")
class Quick(Workflow):
    harness = claude_code()  # every agent step of this workflow, on Claude Code's default model

    implement = Agent("Implement")  # its prompt is the stage id's, .fact/prompts/implement.md (the base's)
    checks = Checks(["lint", "test"], fix=implement, max_fixes=2)
    ship = ChangeSet(ci_fix=Agent("Fix CI", prompt="fix_ci"), max_ci_fixes=1, rework=implement)

    async def steps(self) -> RunResult | None:
        await self.implement()
        await self.checks()
        await self.ship()
        if (reason := self.nothing_to_change) is not None:  # the agent found nothing to do: a person may disagree
            await self.notify(f"{self.task_name}: nothing to change", reason, severity="warning")
        return None

    async def rework(self, context: str) -> None:
        """Implement again with the review that asked for changes, then check it again."""
        await self.implement(context)
        await self.checks()
````

`.fact/workflows/quick.yaml`:

````yaml
# Settings of the `quick` workflow (quick.py): per stage id, its prompt and max_fixes.
stages:
  checks:
    prompt: fix_checks
    max_fixes: 2
````

## A Python project on fact's stock workflows

The `.fact/` most projects need: `extends: stock` gives fact's own workflows, hooks and prompts, so the project holds
only its config and its commands. The commands are the ones its CI runs. The stock image has Python and uv, so no
sandbox is added.

`.fact/project.yaml`:

````yaml
# The project's fact config. `extends: stock`: its workflows, hooks and prompts are fact's own, which a file of this
# .fact/ at the same path replaces whole.
name: inventory
fact: ">=0.31"
extends: stock
repositories:
  - full_name: acme/inventory
    role: app
    default_branch: main
task_source:
  type: github
  repo: acme/inventory
workflows:
  plan: plan
planning:
  direct_paths: ["docs/**", "*.md"]
pools:
  - name: default
classify: {}
````

`.fact/repo.yaml`:

````yaml
# This repository's commands, each an argv list, run in its clone in the run's workspace: the ones its CI runs.
setup:
  - [uv, sync, --locked]
lint:
  - [uv, run, ruff, check, .]
  - [uv, run, ruff, format, --check, .]
test:
  - [uv, run, pytest]
build: []
````
