"""
`place_attached`: the files a person attached to a chat's messages, from the artifact store into its workspace.

Each goes to `attached/<file id>/<name>` (`fact.core.attached_files`), beside the clones and in none of them, under a
name every system can hold. One the store does not give is tried again once, then named in the result: the turn goes on
and its agent says so. A retry writes the same files again.
"""

from fact.core.activity_contract import PLACE_ATTACHED
from fact.core.attached_files import PlaceAttachedInput, PlacedAttached, attached_key, attached_parts
from fact.core.logging import bind_run, get_logger
from fact.worker.harness_files import write_bytes
from fact.worker.reporting import StepReporter
from fact.worker.runners import Runner, RunnerError
from fact.worker.step_protocol import root_path
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

TRIES = 2


class AttachedFileActivities:
    """The files of a chat's messages, from the artifact store to its workspace."""

    def __init__(self, runner: Runner, reporter: StepReporter) -> None:
        self._runner = runner
        self._reporter = reporter

    @activity.defn(name=PLACE_ATTACHED)
    async def place_attached(self, spec: PlaceAttachedInput) -> PlacedAttached:
        """Write each file (module docstring), one at a time: each may be 20 MB."""
        with bind_run(spec.run_id):
            missing: list[str] = []
            for each in spec.files:
                data = await self._reporter.download(attached_key(each.run_id, each.id, each.name))
                if data is None:
                    missing.append(each.id)
                    continue
                path = root_path(self._runner, spec.handle, *attached_parts(each))
                try:
                    await write_bytes(self._runner, spec.handle, path, data)
                except RunnerError as exc:
                    msg = f"writing {each.name} in the workspace failed: {exc}"
                    raise ApplicationError(msg) from exc  # retried: the runner may be busy
            if missing and activity.info().attempt < TRIES:
                msg = f"{len(missing)} attached file(s) could not be read from the store"
                raise ApplicationError(msg)
            log.info("attached_files_placed", files=len(spec.files) - len(missing), missing=missing)
        return PlacedAttached(missing=missing)
