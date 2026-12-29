"""
Stage declarations and the stage manifest: the graph a workflow expects to run, for the UI to draw.

A workflow declares its stages once, as class attributes; each one's id is its attribute name (`__set_name__`):

```python
class Standard(Workflow):
    implement = Agent("Implement", prompt="implement")
    wait = Stage("Wait for sign-off", StepExecutor.GATE)
```

The manifest is derived from them (`derive_manifest`) plus the framework's lifecycle stages, so a stage id is never
written twice. A `StageGroup` declares a library's stages, whose ids are the library's.

Each stage has a place in the graph (`StagePlace`). The order of the declarations is the main path; a library step
declares which of its own stages are alternative paths, and an `Agent` with `then=` is one off the stage declared
before it. Any declaration may be `folded`, in no view: its steps belong to the step they follow. One
`hidden_until_started` is an alternative path that shows only once it ran. A project writes no graph.

A stage's `description` says in one sentence what the step does, for a person reading the graph or the step's panel. The
framework's stages have theirs; a library step takes a project's own text for its stages by id (`described`).
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import StagePlace, StepExecutor


@dataclass(frozen=True)
class ManifestStage:
    """
    One node of a workflow's expected graph; `loops_to` is the stage a failure here loops back to.

    A stage on an alternative path leaves from a stage of the main path (`leaves_from`) and returns to one
    (`returns_to`); without `returns_to` it goes further back, to its `loops_to`, or returns nowhere. One
    `hidden_until_started` shows only once it ran, and names a way back only in `returns_to`. A workflow's version
    is its stages' ids, executors and `loops_to` alone (`fact.api.insight_versions`): the rest makes no new one.
    `description` is None when the declaration gives none.
    """

    id: str
    label: str
    executor: StepExecutor
    loops_to: str | None = None
    place: StagePlace = StagePlace.MAIN_PATH
    leaves_from: str | None = None
    returns_to: str | None = None
    description: str | None = None
    hidden_until_started: bool = False


class Stage:
    """
    A stage declaration: a label, its executor and the stage it loops back to; its id is the attribute it is assigned to.

    `needs_workspace`: the stage runs in the run's workspace, so the workspace's lifecycle stages come before the
    first one that does; `needs_runner`: it runs in the run's runner without a checkout, so only the stages that
    prepare the runner's workspace come before it. A library stage (in a `StageGroup`) passes its `id`. `description`:
    one sentence saying what the step does.

    `folded`: it is in no view, its steps belong to the step they follow; that step shows its warnings, and one that
    ended the run by not passing shows as a step of its own. `hidden_until_started`: it shows only once it ran, as an
    alternative path off the stage declared before it (with none before it at all, it is an ordinary stage).
    """

    needs_workspace = False
    needs_runner = False
    asks = False  # its sessions may ask a person: the asking stages join the manifest
    shares_stages = False  # its stages may be another such declaration's too (two `Checks` running `test`): listed once
    place = StagePlace.MAIN_PATH

    def __init__(  # noqa: PLR0913 - the stage's options, each a keyword
        self,
        label: str,
        executor: StepExecutor,
        *,
        loops_to: Stage | str | None = None,
        id: str | None = None,  # noqa: A002
        description: str | None = None,
        folded: bool = False,
        hidden_until_started: bool = False,
    ) -> None:
        if folded and hidden_until_started:
            msg = f"stage {label!r} is `folded`, so in no view: it cannot be `hidden_until_started` too"
            raise TypeError(msg)
        if folded:
            self.place = StagePlace.FOLDED
        elif hidden_until_started:
            self.place = StagePlace.ALTERNATIVE_PATH
        self.folded = folded
        self.hidden_until_started = hidden_until_started
        self.label = label
        self.executor = executor
        self.loops_to = loops_to
        self.description = description
        self._id = id

    def __set_name__(self, owner: type, name: str) -> None:
        """Take the attribute's name as the stage's id."""
        if self._id is not None and self._id != name:
            msg = f"stage {self._id!r} is declared again as {owner.__name__}.{name}: declare each stage once"
            raise TypeError(msg)
        self._id = name

    def name_if_unnamed(self, stage_id: str) -> bool:
        """Give a stage declared inside another (not as a class attribute) the id `stage_id`; True if it took it."""
        if self._id is not None:
            return False
        self._id = stage_id
        return True

    @property
    def id(self) -> str:
        if self._id is None:
            msg = f"stage {self.label!r} has no id: declare it as a class attribute of the workflow"
            raise RuntimeError(msg)
        return self._id

    @property
    def entry_id(self) -> str:
        """The id of the first stage it adds to the manifest, where a loop back to it goes."""
        return self.id

    def entries(self) -> list[ManifestStage]:
        """Return the manifest entries this declaration adds."""
        target = self.loops_to.entry_id if isinstance(self.loops_to, Stage) else self.loops_to
        return [
            ManifestStage(
                self.id,
                self.label,
                self.executor,
                target,
                self.place,
                description=self.description,
                hidden_until_started=self.hidden_until_started,
            )
        ]

    def __repr__(self) -> str:
        """Show the stage's id, or its label before it has one."""
        return f"{type(self).__name__}({self._id or self.label!r})"


class AnyAgentStepStage(Stage):
    """A stage any agent step may lead to."""

    place = StagePlace.ANY_AGENT_STEP


class StageGroup:
    """Several library stages declared together, each with the id its library steps use."""

    def __init__(self, stages: Sequence[Stage], *, needs_workspace: bool = True) -> None:
        self.stages = tuple(stages)
        self.needs_workspace = needs_workspace
        self.needs_runner = False
        self.asks = any(s.asks for s in self.stages)
        self.shares_stages = False

    def entries(self) -> list[ManifestStage]:
        return [e for s in self.stages for e in s.entries()]


Declaration = Stage | StageGroup


def described(
    entries: Iterable[ManifestStage], own: Mapping[str, str], defaults: Mapping[str, str]
) -> list[ManifestStage]:
    """
    Give each stage of a library step its description: the declaration's `own` by id, the stage's, else the framework's.

    An id in `own` that is none of the step's stages is refused.
    """
    stages = list(entries)
    unknown = sorted(set(own) - {stage.id for stage in stages})
    if unknown:
        msg = f"descriptions of {unknown}: the step's stages are {[stage.id for stage in stages]}"
        raise ValueError(msg)
    return [
        replace(stage, description=own.get(stage.id) or stage.description or defaults.get(stage.id)) for stage in stages
    ]


def declarations(cls: type) -> list[Declaration]:
    """Return the stage declarations of `cls` and its bases, in definition order; a subclass's replace its base's."""
    found: dict[str, Declaration] = {}
    for klass in reversed(cls.__mro__):
        found |= {name: v for name, v in vars(klass).items() if isinstance(v, Stage | StageGroup)}
    return list(found.values())


def derive_manifest(
    declared: Iterable[Declaration],
    *,
    runner: Sequence[Stage],
    workspace: Sequence[Stage],
    planning: Sequence[Stage],
    asking: Sequence[Stage],
) -> tuple[ManifestStage, ...]:
    """
    Derive the manifest from the declarations, refusing duplicate ids and unknown loop targets.

    The declared stages come in order: the `runner` stages before the first that needs the runner or a workspace,
    the `workspace` stages before the first that needs a workspace. After them come the `planning` stages (a commit of
    the workspace's work, when a declared stage needs one), and the `asking` stages last when a declared stage may ask
    a person.
    """
    entries: list[ManifestStage] = []
    shared: set[str] = set()
    in_runner = prepared = asks = False
    main: str | None = None  # the last declared stage of the main path
    for declaration in declared:
        if (declaration.needs_runner or declaration.needs_workspace) and not in_runner:
            entries += [e for s in runner for e in s.entries()]
            in_runner = True
        if declaration.needs_workspace and not prepared:
            entries += [e for s in workspace for e in s.entries()]
            prepared = True
        asks = asks or declaration.asks
        ready = next((e.id for e in reversed(entries) if e.place == StagePlace.MAIN_PATH), None)
        added, main = _leaving(declaration.entries(), main, ready)
        if declaration.shares_stages:
            added = [e for e in added if e.id not in shared]
            shared.update(e.id for e in added)
        entries += added
    if prepared:
        entries += [e for s in planning for e in s.entries()]
    if asks:
        entries += [e for s in asking for e in s.entries()]
    _check(entries)
    return tuple(entries)


def _leaving(
    entries: Iterable[ManifestStage], main: str | None, ready: str | None
) -> tuple[list[ManifestStage], str | None]:
    """
    Give each alternative path that names no stage to leave from the main path's last one before it.

    `main` is that stage before `entries`; the one after them is returned with them. With none before it, the stage is
    where the workflow starts, so it is on the main path; one `hidden_until_started` leaves from `ready` then, the
    framework's stage before it, if there is one.
    """
    placed: list[ManifestStage] = []
    for entry in entries:
        stage = entry
        if stage.place == StagePlace.ALTERNATIVE_PATH and stage.leaves_from is None:
            before = main or (ready if stage.hidden_until_started else None)
            if before is None:
                stage = replace(stage, place=StagePlace.MAIN_PATH, returns_to=None, hidden_until_started=False)
            else:
                stage = replace(stage, leaves_from=before)
        if stage.place == StagePlace.MAIN_PATH:
            main = stage.id
        placed.append(stage)
    return placed, main


def _check(entries: Sequence[ManifestStage]) -> None:
    ids = [e.id for e in entries]
    if len(set(ids)) != len(ids):
        msg = f"duplicate stage ids in {ids}"
        raise ValueError(msg)
    for entry in entries:
        if entry.loops_to is not None and entry.loops_to not in ids:
            msg = f"stage {entry.id!r} loops to unknown stage {entry.loops_to!r}"
            raise ValueError(msg)


def as_data(manifest: Sequence[ManifestStage]) -> list[dict[str, Any]]:
    """Return the manifest as plain data."""
    return [asdict(stage) for stage in manifest]
