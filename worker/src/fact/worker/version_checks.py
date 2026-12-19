"""
What a loaded version's config must hold before its workflows run (`loader.load_project`), each failure classified.

Its `fact` range includes this fact version (`project` when the factory moved past it, `factory` when it only allows
newer ones), `.fact/project.yaml` parses (`project`; its `runner_pool` names one of its own pools),
and on a `docker` pool each sandbox its workflows name (else the stock image) has its folder and builds (`project`), with Docker available
(`machine`), and no workflow's `sandbox_args` weakens the isolation unless the pool's owner allows it (`project`).
"""

import re
from collections.abc import Collection, Mapping
from pathlib import Path

from fact.core.config_files import ConfigError
from fact.core.pools import RunnerPoolSettings
from fact.core.project_config import (
    FACT_DIR,
    PROJECT_FILE,
    SANDBOX_NAME,
    ProjectConfig,
    incompatible,
    load_project_config,
    project_pool,
)
from fact.core.refusals import RefusalClass
from fact.core.runner_settings import RunnerPool
from fact.core.sandboxes import SANDBOXES_SUBDIR, STOCK_SANDBOX, chosen_sandbox
from fact.sdk import check
from fact.sdk.base import FactWorkflow
from fact.worker.load_errors import DOCKER, IncompatibleProjectError, WorkflowLoadError
from fact.worker.sandbox_builds import build_sandboxes
from fact.worker.sandbox_needs import harness_clis
from fact.worker.sandboxes import DockerUnavailableError, SandboxError

PROJECT_YAML = f"{FACT_DIR}/{PROJECT_FILE}"


def check_range(config: ProjectConfig | None) -> None:
    """
    Refuse a version whose `fact` range excludes this fact.

    `project` when the factory moved past it, `factory` when it only allows newer versions (upgrade the factory).
    """
    if config is None or (mismatch := incompatible(config)) is None:
        return
    if mismatch.direction == "above":
        raise IncompatibleProjectError(
            mismatch.reason, refusal_class=RefusalClass.FACTORY, cause="fact_version", subject=config.fact
        )
    raise IncompatibleProjectError(mismatch.reason, file=PROJECT_YAML)


def pool_of(project: str, config: ProjectConfig | None) -> RunnerPoolSettings:
    """Return the project's own pool its config names, keyed `<project>/<pool>` (its `local` pool without a config)."""
    return project_pool(project, config)


def project_config_of(checkout: Path, *, factory: bool = False) -> ProjectConfig | None:
    """
    Return the checkout's `.fact/project.yaml`; None for a home without one (the default `local` pool, no range).

    `factory`: it is the factory project's, loaded from the pin (`factory_loader`), so read by its relaxed schema.
    """
    if not (checkout / FACT_DIR / PROJECT_FILE).is_file():
        return None
    try:
        return load_project_config(checkout, factory=factory)
    except ConfigError as exc:
        raise IncompatibleProjectError(str(exc), file=PROJECT_YAML, line=exc.line) from exc


def sandbox_names(
    project: str, checkout: Path, default_sandbox: str | None, workflows: tuple[type[FactWorkflow], ...]
) -> dict[str, frozenset[str]]:
    """
    Return every sandbox the workflows run in, each with the CLIs of the harnesses run there; each folder there.

    A workflow naming none runs in the project's `default_sandbox`, else in fact's stock image (`STOCK_SANDBOX`), as
    a light workspace naming none always does (`fact.core.sandboxes.chosen_sandbox`): it has no folder in the project.
    """
    needs: dict[str, frozenset[str]] = {}
    for cls in workflows:
        name = chosen_sandbox(cls.sandbox, default_sandbox, light=cls.light_workspace)
        if not re.match(SANDBOX_NAME, name):
            msg = f"project {project}: workflow {cls.__name__} names an invalid sandbox {name!r}"
            raise IncompatibleProjectError(msg)
        if name != STOCK_SANDBOX and not (checkout / SANDBOXES_SUBDIR / name).is_dir():
            msg = f"project {project}: sandbox {name!r} has no folder {SANDBOXES_SUBDIR.as_posix()}/{name}/"
            raise IncompatibleProjectError(msg, sandbox=name)
        needs[name] = needs.get(name, frozenset()) | harness_clis(check.workflow_harnesses(cls))
    return needs


async def sandbox_images(
    project: str, checkout: Path, needs: Mapping[str, Collection[str]], cache: str | None = None
) -> Mapping[str, str]:
    """Build (or find) each needed sandbox's image and return its tag; refuse the version if one fails."""
    try:
        return await build_sandboxes(project, checkout, needs, cache)
    except SandboxError as exc:  # a folder missing, a Dockerfile that does not build: the project's to fix
        file = f"{SANDBOXES_SUBDIR.as_posix()}/{exc.sandbox}/Dockerfile"
        raise IncompatibleProjectError(str(exc), sandbox=exc.sandbox, file=file) from exc
    except DockerUnavailableError as exc:  # the runner's machine: tried again each round
        raise WorkflowLoadError(str(exc), cause=DOCKER) from exc


def check_sandbox_args(project: str, workflows: tuple[type[FactWorkflow], ...], entry: RunnerPool) -> None:
    """Refuse a version whose workflows pass `docker run` arguments the runner's pool `entry` refuses, naming each."""
    refused = [
        f"workflow {cls.__name__}: {', '.join(map(str, found))}"
        for cls in workflows
        if (found := entry.refused_sandbox_args(getattr(cls, "sandbox_args", ())))
    ]
    if refused:
        msg = f"project {project}: sandbox_args the runner of pool {entry.name} refuses: {'; '.join(refused)}"
        raise IncompatibleProjectError(msg)
