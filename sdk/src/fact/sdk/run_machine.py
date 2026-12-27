"""
What a run asks the machine that holds its workspace, and the harness a session gets from the answer.

```python
async def either(run: RunMachine) -> Harness:
    return OPUS if await run.can_use_harness(OPUS) else codex()

class Standard(Workflow):
    harness = either
```

A `harness=` is a harness value or such a chooser (`HarnessChooser`), on the workflow, an `Agent`, or the call of an
`Agent`, `Checks` or `ChangeSet`; never an `Interactive` step's, whose turns resume one session. The chooser is called
before each session, once the pool's hold was waited out and the workspace is on the machine that runs the session
(`fact.sdk.agents`): a run may change machine at that hold. fact never predicts which secrets a machine should hold, so
the workflow's code asks. Each answer is an activity's, so it is in the run's history.
"""

import inspect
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


def is_chooser(value: object) -> TypeIs[HarnessChooser]:
    """Whether `value` is a chooser: an async function (`claude_code` itself, uncalled, is not)."""
    return inspect.iscoroutinefunction(value)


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
