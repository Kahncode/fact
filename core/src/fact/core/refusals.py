"""
A refused project version's typed description: whose problem it is (`docs/spec/project-problems.md`, Refusals).

A worker that cannot load a project version classifies the failure by where its fix is made and sends it as the
`refusal` field of its `error` notification, so the UI never parses the error text:

- `project`: fixed in the project's repository (its `.fact/` fails the check, no `.fact/`, a sandbox without its
  folder or that does not build, a `fact` range the factory moved past);
- `access`: GitHub refuses the factory one of the project's repositories;
- `factory`: fixed in the factory's settings or version (a range only newer versions satisfy, two projects sharing a home);
- `machine`: fixed on the machine whose worker refused it (Docker unavailable, the network, the file system).

`factory` and `machine` are factory problems: addressed to the factory, with no project, keyed by where and why
(`machine_refused:runner:<machine id>:<cause>`, `factory_refused:<cause>:<subject>`).
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

VERSION_REFUSED = "version_refused:"  # `version_refused:<project>:...`: a project's or access refusal
MACHINE_REFUSED = (
    "machine_refused:"  # `machine_refused:runner:<id>:<cause>`, a project's `machine_refused:<project>:<id>:<cause>`
)
FACTORY_REFUSED = "factory_refused:"  # `factory_refused:<cause>:<subject>`
FACTORY_PROBLEM_PREFIXES = (MACHINE_REFUSED, FACTORY_REFUSED)
REFUSAL_PREFIXES = (VERSION_REFUSED, *FACTORY_PROBLEM_PREFIXES)


class RefusalClass(StrEnum):
    PROJECT = "project"
    ACCESS = "access"
    FACTORY = "factory"
    MACHINE = "machine"


SETTLED_CLASSES = frozenset({RefusalClass.PROJECT, RefusalClass.FACTORY})  # a commit settles them: one per home SHA
FACTORY_PROBLEMS = frozenset({RefusalClass.FACTORY, RefusalClass.MACHINE})  # addressed to the factory


class Refusal(BaseModel):
    """What a worker refused and why, as the `refusal` field of an `error` notification."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    refusal_class: RefusalClass = Field(alias="class")
    machine_id: str | None = Field(default=None, max_length=200)  # the runner's
    pool: str | None = Field(default=None, max_length=200)
    home_sha: str | None = Field(default=None, max_length=64)
    sandbox: str | None = Field(default=None, max_length=200)
    file: str | None = Field(default=None, max_length=500)  # relative to the home repository's root
    line: int | None = Field(default=None, ge=1)
    # a `factory` refusal's project, whose `.fact/project.yaml` could name another pool or harness (its card links it);
    # None for the others, whose notification names its project, and for a `machine` refusal, which is of no project
    project: str | None = Field(default=None, max_length=200)


def machine_key(machine_id: str, cause: str) -> str:
    """Key a `machine` refusal by its runner and cause: one notification however many projects it refuses."""
    return f"{runner_machine_prefix(machine_id)}{cause}"


def runner_machine_prefix(machine_id: str) -> str:
    """Return the prefix of every `machine` refusal a runner may send for itself."""
    return f"{MACHINE_REFUSED}runner:{machine_id}:"


def factory_key(cause: str, subject: str) -> str:
    return f"{FACTORY_REFUSED}{cause}:{subject}"


def is_factory_problem(key: str) -> bool:
    return key.startswith(FACTORY_PROBLEM_PREFIXES)
