"""
Worker generations: a factory pin with each project's home SHA, served by a control worker and a runner each.

A generation's record is `<data_dir>/run/generations/<id>.json`. `fact dev` creates it, with the factory SHA, when it
starts a pin's workers for the first time; its control worker (`python -m fact.worker --role control --generation
<id>`) records each
project's home SHA and config version (the git tree hash of its `.fact/`) once it has loaded it, so the generation
loads the same SHAs at every later start, and its build ids (`<factory SHA[:12]>+<config version>`) are known. It also
records the projects it refused as incompatible, which the API holds (`refused_incompatible`). When a project's
`.fact/` changes on its home's default branch, the worker loads the new config version and records it in place of the
old one, which it keeps under `draining` (and serves at every later start) until no run is pinned to it. The runner
also records each project it serves fact's built-in workflows for (`builtins`), a deployment of their own. Ids are
`<n>-<factory SHA[:12]>`, `n` counting up, so the newest generation is the one with the greatest `n`: only it makes
its versions current (`docs/spec/upgrades.md`, Upgrading while it runs). A new record comes with
`<id>.starting`, which its control worker removes once through its start (its runner starts serving only then): a
newest generation whose worker exits while it is there failed to start, and `fact dev` deletes it so the one before
stays current.
"""

import json
import re
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from fact.core.activity_contract import workflow_queue
from fact.core.builtin_workflows import builtin_queue

GENERATIONS_SUBDIR = Path("run") / "generations"
STARTING_SUFFIX = ".starting"  # `<id>.starting`: recorded, its worker not through its start yet
WORKER_PREFIX = "worker-"  # generation <id>'s worker processes are recorded as `worker-<id>-<role>`
WORKER_ROLES = ("control", "runner")  # `python -m fact.worker --role`: one process of each per generation
SHORT_SHA = 12  # the factory part of a version id; the config version stays whole
_ID = re.compile(r"^(\d+)-([0-9a-f]{12}|unknown)$")


class GenerationError(RuntimeError):
    """A generation record is missing, unreadable or its id is invalid."""


def version_id(factory_sha: str, config_version: str) -> str:
    """
    Return `<factory SHA, 12 chars>+<config version>`: the build id of a project's worker deployment version.

    The config version is the git tree hash of the home's `.fact/`, so two home SHAs with the same `.fact/` share it;
    the factory SHA routes, since fact has no tags before 1.0.
    """
    return f"{factory_sha[:SHORT_SHA]}+{config_version}"


@dataclass(frozen=True)
class Generation:
    id: str
    factory: str  # the factory SHA (`pinned/factory/<sha>`)
    projects: dict[str, str] = field(default_factory=dict)  # project name to home SHA, as its worker loaded it
    configs: dict[str, str] = field(default_factory=dict)  # project name to its config version at that home SHA
    # project name to why its worker refused the version it loaded: its `fact` range excludes the worker's fact version
    incompatible: dict[str, str] = field(default_factory=dict)
    # project name to the home SHAs (each to its config version) its worker replaced while running and still serves:
    # runs are pinned to them until they end (`fact.worker.config_versions`)
    draining: dict[str, dict[str, str]] = field(default_factory=dict)
    # config version to the SHA of its base, for a version extending a repository at a ref (`extends`), so every
    # later start loads it on the same base whatever the ref says now; `stock` is the factory SHA, never recorded
    bases: dict[str, str] = field(default_factory=dict)
    # project name to the config version (the tree hash of `builtin/.fact`) of fact's built-in workflows its runner
    # serves for it, a refused project's included: their runs are pinned to `builtin-<project>` at this factory SHA
    builtins: dict[str, str] = field(default_factory=dict)

    def in_use(self) -> Generation:
        """Return the record without the bases of config versions it no longer serves."""
        configs = {*self.configs.values(), *(c for shas in self.draining.values() for c in shas.values())}
        return replace(self, bases={c: sha for c, sha in self.bases.items() if c in configs})

    @property
    def number(self) -> int:
        return number(self.id)

    def build_id(self, project: str) -> str | None:
        """
        Return the build id of the project's version, or None when the project is not recorded.

        A record written by a pin from before config versions has no `configs`: its build ids were
        `<factory SHA[:12]>+<home SHA>`, and runs are still pinned to them.
        """
        config = self.configs.get(project) or self.projects.get(project)
        return None if config is None else version_id(self.factory, config)

    def supersedes(self, older: Generation) -> bool:
        """Return whether every version of `older` is one of this generation's: same factory and `.fact/` trees."""
        theirs = older.versions()
        return bool(theirs) and set(theirs) <= set(self.versions())

    def versions(self) -> list[tuple[str, str]]:
        """Return the (deployment, build id) of each version its workers serve: current, draining and built-in ones."""
        found = [(workflow_queue(p), build) for p in sorted(self.projects) if (build := self.build_id(p)) is not None]
        for project in sorted(self.draining):
            found += [(workflow_queue(project), version_id(self.factory, c)) for c in self.draining[project].values()]
        found += [(builtin_queue(project), version_id(self.factory, c)) for project, c in sorted(self.builtins.items())]
        return found

    def home_pins(self) -> set[tuple[str, str]]:
        """Return the (project, home SHA) of every version its worker serves: the current ones and the draining ones."""
        draining = {(project, sha) for project, shas in self.draining.items() for sha in shas}
        return set(self.projects.items()) | draining


def worker_name(generation: Generation, role: str) -> str:
    """Return the name `fact dev` records the generation's worker process of `role` under."""
    return f"{WORKER_PREFIX}{generation.id}-{role}"


def single_worker_name(generation: Generation) -> str:
    """Return the name of the one worker process of a generation whose pin predates the control and runner split."""
    return f"{WORKER_PREFIX}{generation.id}"


def worker_names(generation: Generation) -> tuple[str, ...]:
    """
    Return the names of the generation's worker processes, its control worker's first: one generation, together.

    Last, the one worker of a pin from before the split (`single_worker_name`), which only such a pin records.
    """
    return (*(worker_name(generation, role) for role in WORKER_ROLES), single_worker_name(generation))


def number(generation_id: str) -> int:
    """Return the generation's number, which orders generations: the greatest is the newest."""
    match = _ID.match(generation_id)
    if match is None:
        msg = f"invalid generation id {generation_id!r}"
        raise GenerationError(msg)
    return int(match.group(1))


def generations_dir(data_dir: Path) -> Path:
    return data_dir / GENERATIONS_SUBDIR


def refused_incompatible(data_dir: Path, project: str) -> str:
    """
    Return why the newest generation's worker refused the project as incompatible; "" when it did not (or none ran).

    The worker decides from the `.fact/project.yaml` at the SHA it loaded, which may differ from the API's checkout.
    """
    latest = newest(generations_dir(data_dir))
    return "" if latest is None else latest.incompatible.get(project, "")


def _path(directory: Path, generation_id: str) -> Path:
    number(generation_id)  # never a path outside the directory
    return directory / f"{generation_id}.json"


def read(directory: Path, generation_id: str) -> Generation:
    path = _path(directory, generation_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        generation = Generation(
            id=generation_id,
            factory=data["factory"],
            projects=dict(data.get("projects", {})),
            configs=dict(data.get("configs", {})),
            incompatible=dict(data.get("incompatible", {})),
            draining={project: dict(shas) for project, shas in data.get("draining", {}).items()},
            bases=dict(data.get("bases", {})),
            builtins=dict(data.get("builtins", {})),
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        msg = f"cannot read generation {generation_id} at {path}: {exc}"
        raise GenerationError(msg) from exc
    return generation


def write(directory: Path, generation: Generation) -> None:
    """Write the record atomically, so a reader never sees half of it."""
    directory.mkdir(parents=True, exist_ok=True)
    path = _path(directory, generation.id)
    tmp = path.with_name(f".{path.name}.tmp")
    body = {k: v for k, v in asdict(generation).items() if k != "id"}
    tmp.write_text(json.dumps(body, indent=2, sort_keys=True), encoding="utf-8", newline="\n")
    tmp.replace(path)


def all_generations(directory: Path) -> list[Generation]:
    """Every readable generation, oldest first; a file that is not a generation record is skipped."""
    found: list[Generation] = []
    for path in directory.glob("*.json"):
        if _ID.match(path.stem) is None:
            continue
        try:
            found.append(read(directory, path.stem))
        except GenerationError:
            continue
    return sorted(found, key=lambda g: g.number)


def newest(directory: Path) -> Generation | None:
    found = all_generations(directory)
    return found[-1] if found else None


def create(directory: Path, factory: str) -> Generation:
    """Record a new generation of `factory`, newer than every other; its projects are recorded by its worker."""
    latest = newest(directory)
    next_number = 1 if latest is None else latest.number + 1
    generation = Generation(id=f"{next_number}-{factory[:SHORT_SHA]}", factory=factory)
    directory.mkdir(parents=True, exist_ok=True)
    _starting_path(directory, generation.id).touch()  # first, so the record is never seen as started too early
    write(directory, generation)
    return generation


def _starting_path(directory: Path, generation_id: str) -> Path:
    number(generation_id)
    return directory / f"{generation_id}{STARTING_SUFFIX}"


def mark_started(directory: Path, generation_id: str) -> None:
    """Record that the generation's worker got through its start (its versions made current, when it is the newest)."""
    _starting_path(directory, generation_id).unlink(missing_ok=True)


def started(directory: Path, generation_id: str) -> bool:
    return not _starting_path(directory, generation_id).exists()


def delete(directory: Path, generation_id: str) -> None:
    """Forget a generation whose worker never started, so the one before it is the newest again."""
    _path(directory, generation_id).unlink(missing_ok=True)
    _starting_path(directory, generation_id).unlink(missing_ok=True)
