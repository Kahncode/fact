"""A runner that runs nothing: it records what it was asked and answers what the test gave it."""

from collections.abc import AsyncIterator, Sequence

from fact.core.settings import Settings
from fact.core.types import WorkspaceHandle
from fact.worker.runners import ExecExit, ExecOutput, LocalRunner


class RecordingRunner(LocalRunner):
    """Records each command and its timeout instead of running it, and answers `output` (by default, that it passed)."""

    def __init__(self, settings: Settings, *output: ExecOutput) -> None:
        super().__init__(settings)
        self.output = output or (ExecExit(0),)
        self.argvs: list[list[str]] = []
        self.timeouts: list[float | None] = []

    async def exec(  # type: ignore[override]
        self,
        handle: WorkspaceHandle,  # noqa: ARG002
        argv: Sequence[str],
        *,
        timeout: float | None = None,  # noqa: ASYNC109
        **_: object,
    ) -> AsyncIterator[ExecOutput]:
        self.argvs.append(list(argv))
        self.timeouts.append(timeout)
        for item in self.output:
            yield item
