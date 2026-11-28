"""`fact dev`'s task sync: a time-boxed pass every interval once the API is up, never two at once."""

from pathlib import Path

from fact.cli.task_sync import TaskSync
from fact.core.settings import Settings


class FakeProc:
    def __init__(self) -> None:
        self.code: int | None = None

    def poll(self) -> int | None:
        return self.code


def test_a_pass_starts_every_interval_once_the_api_is_up_one_at_a_time(tmp_path: Path) -> None:
    now, up, started, said = [0.0], [False], [], []

    def popen(argv: list[str], **_: object) -> FakeProc:
        started.append(argv)
        return FakeProc()

    sync = TaskSync(
        Settings(),
        lambda: ["py"],
        tmp_path,
        said.append,
        ready=lambda: up[0],
        clock=lambda: now[0],
        popen=popen,  # type: ignore[arg-type]
    )
    assert sync() is None
    assert started == []  # the API (which migrates the database) is not up yet

    up[0] = True
    sync()
    assert started == [["py", "-m", "fact.api.sync", "--max-seconds", "60.0"]]

    now[0] = 500.0
    sync()
    assert len(started) == 1  # the pass is still running

    sync._proc.code = 1  # type: ignore[union-attr]  # noqa: SLF001
    sync()
    assert len(started) == 2  # noqa: PLR2004
    assert said == [f"task sync exited 1; see {tmp_path / 'task-sync.log'}"]

    sync._proc.code = 0  # type: ignore[union-attr]  # noqa: SLF001
    now[0] = 600.0
    sync()
    assert len(started) == 2  # noqa: PLR2004 - 2 minutes since the last start not over yet
