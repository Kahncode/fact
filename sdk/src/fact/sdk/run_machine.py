"""
What a run asks the machine that holds its workspace, and the harness a session gets from the answer.

```python
async def either(run: RunMachine) -> Harness:
    return OPUS if await run.can_use_harness(OPUS) else codex()

class Standard(Workflow):
    harness = either
```

A `harness=` is a harness value or such a chooser (`HarnessChooser`), on the workflow, an `Agent`, or the call of an
`Agent`, `Checks` or `ChangeSet`. An `Interactive` step takes `first_usable`'s alone, and its chat stays on the harness it
started on while its machine can use it (`fact.sdk.interactive_harness`). The chooser is called
before each session, once the pool's hold was waited out and the workspace is on the machine that runs the session
(`fact.sdk.agents`): a run may change machine at that hold. fact never predicts which secrets a machine should hold, so
the workflow's code asks. Each answer is an activity's, so it is in the run's history.

The usual chooser is `first_usable([OPUS, codex()])`: each session takes the first its machine can use. As it is a list,
fact reads it without a run and gives the run only a runner pool that has one of them
(`docs/spec/runner-pools.md`, A run goes to a pool that has its harnesses); what a function returns only its run knows.
"""

import inspect
from collections.abc import Iterable
from typing import TYPE_CHECKING, Protocol, TypeIs

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import CAN_USE_HARNESS, HAS_SECRET
    from fact.core.harness_spec import Harness
    from fact.core.step_inputs import CanUseHarnessInput, HasSecretInput

if TYPE_CHECKING:
    from fact.core.types import RunInput, WorkspaceHandle


class HarnessChooser(Protocol):
    """An async function of the run that returns the harness of the session about to start (`harness=`)."""

    async def __call__(self, run: RunMachine) -> Harness:
        """Return the session's harness, from what `run` says its machine has, its task or anything the code knows."""
        ...


class FirstUsable:
    """The chooser `first_usable` returns: `harnesses`, of which each session takes the first its machine can use."""

    def __init__(self, harnesses: tuple[Harness, ...]) -> None:
        self.harnesses = harnesses

    async def __call__(self, run: RunMachine) -> Harness:
        """Return the first the machine can use; the first of all when it can use none, whose session then says why."""
        for harness in self.harnesses:
            if await run.can_use_harness(harness):
                return harness
        return self.harnesses[0]

    def starting_with(self, ran_on: Harness) -> FirstUsable:
        """Return the same list with the harness that ran a session (`ran_on`) first, so the session goes on on it."""
        return FirstUsable(tuple(sorted(self.harnesses, key=lambda each: not each.same_harness(ran_on))))


def first_usable(harnesses: Iterable[Harness]) -> HarnessChooser:
    """
    Return the chooser that takes, for each session, the first of `harnesses` its machine can use: Opus, else Codex.

    A run of its workflow goes only to a runner pool that has one of them. On a machine that can use none, the session
    starts on the first and ends with the runner configuration error that names what it lacks.
    """
    listed = tuple(harnesses) if isinstance(harnesses, Iterable) else ()
    if not listed or not all(isinstance(each, Harness) for each in listed):
        msg = f"first_usable: list harness values, such as [claude_code(model='opus'), codex()], not {harnesses!r}"
        raise TypeError(msg)
    return FirstUsable(listed)


def is_chooser(value: object) -> TypeIs[HarnessChooser]:
    """Whether `value` is a chooser: `first_usable`'s or an async function (`claude_code` itself, uncalled, is not)."""
    return isinstance(value, FirstUsable) or inspect.iscoroutinefunction(value)


class RunMachine:
    """
    A run, as a harness chooser gets it: it asks the machine that holds the run's workspace what it has.

    `run.input` is the run's input, its `task` included.
    """

    if TYPE_CHECKING:  # what `Run`, the one class built on this, gives it

        @property
        def input(self) -> RunInput: ...

        handle: WorkspaceHandle | None

        async def activity[T](self, name: str, arg: object, result_type: type[T]) -> T: ...

    async def has_secret(self, name: str) -> bool:
        """
        Whether the machine holds the secret `name`: in its pool's env file, the runner's `.env` or its environment.

        Never the value. `RuntimeError` while the run holds no workspace: no machine is the run's then.
        """
        handle = self._machine("has_secret")
        return await self.activity(HAS_SECRET, HasSecretInput(run_id=handle.run_id, handle=handle, name=name), bool)

    async def can_use_harness(self, harness: Harness) -> bool:
        """
        Whether the machine can run `harness`: its CLI is installed and one of its sign-ins is there.

        The CLI is looked for where the session runs: on `PATH` on a `local` pool, in the run's image on a `docker` one.
        Every secret its `env` references must be there too. `RuntimeError` while the run holds no workspace.
        """
        handle = self._machine("can_use_harness")
        spec = CanUseHarnessInput(run_id=handle.run_id, handle=handle, harness=harness)
        return await self.activity(CAN_USE_HARNESS, spec, bool)

    def _machine(self, asked: str) -> WorkspaceHandle:
        if self.handle is None:
            msg = f"{asked}: the run holds no workspace, so no machine to ask: ask in a `harness=` chooser"
            raise RuntimeError(msg)
        return self.handle
