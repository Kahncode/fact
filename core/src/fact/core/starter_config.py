"""
A new project's starter `.fact/`: `project.yaml` extending the stock and `repo.yaml` (`docs/spec/onboarding.md`).

Onboarding's prompt gives them to the person's agent written out (`fact.api.routers.project_onboarding`), and
`fact-scaffold` writes them where a clone's `.fact/` lacks them (`fact.sdk.scaffold`). `project.yaml` has `extends:
stock` (the project's workflows, hooks and prompts are fact's own, `docs/spec/project-config.md`, Shared workflows) and
New project's choices: the home its one repository, its issues the tasks or none, one runner pool `default` with no
type (how it runs is its runners' own), `workflows.plan: plan`, the default `planning.direct_paths` and an empty
`classify:`. `repo.yaml` is `starter/repo.yaml`, beside this module: the commands, empty, for the agent to fill in.
"""

from importlib import resources

import yaml
from fact.core.onboarding import SCAFFOLD_POOL, ScaffoldInput
from fact.core.project_config import PROJECT_FILE
from fact.core.project_extends import STOCK
from fact.core.version import VERSION

# `planning.direct_paths`: what a planning run's commit may merge through its own PR, the docs and top-level Markdown.
PLANNING_PATHS = ("docs/**", "*.md")
HOME_ROLE = "app"  # the home's role in `project.yaml`: one repository per project
REPO_FILE = "repo.yaml"
MAX_CONCURRENT_RUNS = 2


def fact_range(version: str = VERSION) -> str:
    """
    Return the `fact` range from this version's minor on, such as `>=0.9`.

    No upper bound: a newer fact that breaks the project says so (`docs/spec/workflow-versions.md`, Versions).
    """
    major, minor, *_ = version.split(".")
    return f">={major}.{minor}"


def project_yaml(spec: ScaffoldInput) -> str:
    """Return `.fact/project.yaml` from the person's choices: the home its one repository."""
    choices = spec.choices
    config: dict[str, object] = {"name": spec.project, "fact": spec.fact_range or fact_range(), "extends": STOCK}
    config["repositories"] = [{"full_name": spec.home, "role": HOME_ROLE, "default_branch": spec.default_branch}]
    if (tasks := choices.task_repository(spec.home)) is not None:
        config["task_source"] = {"type": "github", "repo": tasks}
    config["workflows"] = {"plan": "plan"}
    config["planning"] = {"direct_paths": list(PLANNING_PATHS)}
    # the project's own pool, which Connect a runner joins; how it runs is the runner's own, which `fact runner join` asks
    config["pools"] = [{"name": SCAFFOLD_POOL, "max_concurrent_runs": MAX_CONCURRENT_RUNS}]
    config["runner_pool"] = SCAFFOLD_POOL
    config["classify"] = {}  # the project's own classify paths (`always_review_paths`, `review_before_merge_paths`)
    header = (
        "# The project's fact config (docs: https://sofact.dev/docs/agents/), from onboarding's starter.\n"
        "# `extends: stock`: its workflows, hooks and prompts are fact's own, which a file of this .fact/ at the same\n"
        "# path replaces whole.\n"
    )
    return header + yaml.safe_dump(config, sort_keys=False)


def starter_files(spec: ScaffoldInput) -> dict[str, str]:
    """Return the starter `.fact/`, each file's text by its path under `.fact/`: `project.yaml` and `repo.yaml`."""
    repo = (resources.files("fact.core") / "starter" / REPO_FILE).read_text(encoding="utf-8")
    return {PROJECT_FILE: project_yaml(spec), REPO_FILE: repo}
