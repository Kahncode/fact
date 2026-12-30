"""
The files a chat's messages have, in the workspace its agent works in (`docs/spec/chat-files.md`, What a person attaches).

Before each agent step of a turn, `place` has the `place_attached` activity write those the workspace does not hold yet:
a message's own, and every earlier one when the workspace is a fresh one (after a long wait, or a resumed draft, whose
files the API gives in `SavedSession.files`). It is workflow state: a restarted worker rebuilds it.
"""

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import PLACE_ATTACHED
    from fact.core.attached_files import PlaceAttachedInput, PlacedAttached, gone_note
    from fact.core.chat_files import AttachedFile, ChatFile
    from fact.core.types import WorkspaceHandle

if TYPE_CHECKING:
    from fact.sdk.run import Run


class AttachedFiles:
    """The files of a chat's messages: which its workspace holds, and which its agent was told are gone."""

    def __init__(self) -> None:
        self._files: dict[str, AttachedFile] = {}  # by id, in the order they were attached
        self._handle: WorkspaceHandle | None = None  # the workspace `_placed` is about
        self._placed: set[str] = set()
        self._unread: set[str] = set()  # not read from the store for this workspace: not tried again in it
        self._told: set[str] = set()

    def add(self, run_id: str, files: Sequence[ChatFile]) -> None:
        """Take the files of a message said in run `run_id`."""
        self.restore(AttachedFile(**each.model_dump(), run_id=run_id) for each in files)

    def restore(self, files: Iterable[AttachedFile]) -> None:
        """Take the files of the chat's earlier runs."""
        self._files |= {each.id: each for each in files}

    async def place(self, run: Run, handle: WorkspaceHandle) -> str | None:
        """Write what the workspace lacks; return what to tell the agent of files it cannot open, until `told`."""
        if handle is not self._handle:
            self._handle, self._placed, self._unread = handle, set(), set()
        known = self._placed | self._unread
        due = [each for each in self._files.values() if not each.deleted and each.id not in known]
        if due:
            missing = await self._write(run, handle, due)
            self._unread |= missing
            self._placed |= {each.id for each in due} - missing
            self._told -= missing
        untold = [each for each in self._files.values() if each.id not in self._told]
        return gone_note([e for e in untold if e.deleted], [e for e in untold if e.id in self._unread])

    def told(self) -> None:
        """Note that the agent read what `place` said."""
        self._told = {each.id for each in self._files.values() if each.deleted or each.id in self._unread}

    async def _write(self, run: Run, handle: WorkspaceHandle, due: list[AttachedFile]) -> set[str]:
        """Return the ids of those not written: a turn goes on without them, and says so."""
        spec = PlaceAttachedInput(run_id=run.input.run_id, handle=handle, files=due)
        try:
            return set((await run.activity(PLACE_ATTACHED, spec, PlacedAttached)).missing)
        except ActivityError as exc:
            run.raise_if_stopped()
            workflow.logger.warning("writing a message's files in the workspace failed: %s", exc.cause or exc)
            return {each.id for each in due}
