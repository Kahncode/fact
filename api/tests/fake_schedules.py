"""A fake of Temporal's Schedules, for the tests that need no Temporal server."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from types import SimpleNamespace

from temporalio.client import Schedule, ScheduleUpdate
from temporalio.service import RPCError, RPCStatusCode


class FakeSchedules:
    """Temporal's Schedules, kept in `schedules` by id; with `schedules_down`, every Schedule call fails."""

    def __init__(self) -> None:
        super().__init__()
        self.schedules: dict[str, Schedule] = {}
        self.schedules_down = False

    def _schedules_up(self) -> None:
        if self.schedules_down:
            msg = "Temporal is unavailable"
            raise RPCError(msg, RPCStatusCode.UNAVAILABLE, b"")

    async def create_schedule(self, schedule_id: str, schedule: Schedule, **_kwargs: object) -> None:
        self._schedules_up()
        self.schedules[schedule_id] = schedule

    async def list_schedules(self) -> AsyncIterator[SimpleNamespace]:
        self._schedules_up()

        async def listed() -> AsyncIterator[SimpleNamespace]:
            for schedule_id in list(self.schedules):
                yield SimpleNamespace(id=schedule_id)

        return listed()

    def get_schedule_handle(self, schedule_id: str) -> FakeSchedules.ScheduleHandle:
        return FakeSchedules.ScheduleHandle(self, schedule_id)

    @dataclass
    class ScheduleHandle:
        """A Schedule's handle: describing, replacing and deleting it act on `schedules`."""

        temporal: FakeSchedules
        schedule_id: str

        async def describe(self) -> SimpleNamespace:
            self.temporal._schedules_up()  # noqa: SLF001 - the fake's own
            if self.schedule_id not in self.temporal.schedules:
                msg = "not found"
                raise RPCError(msg, RPCStatusCode.NOT_FOUND, b"")
            return SimpleNamespace(schedule=self.temporal.schedules[self.schedule_id])

        async def update(self, replace: object) -> None:
            update: ScheduleUpdate = replace(None)  # type: ignore[operator]
            self.temporal.schedules[self.schedule_id] = update.schedule

        async def delete(self) -> None:
            self.temporal.schedules.pop(self.schedule_id, None)
