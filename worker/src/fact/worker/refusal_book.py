"""
What a worker's config rounds remember of the refusals they sent (`config_versions.ConfigVersions`).

Each refusal is notified once however often a retry fails the same way; a `machine` failure only once the same SHA
failed `TRANSIENT_ROUNDS` rounds in a row. A refusal sent by key rather than per version (an `access` refusal before
the SHA is known, every factory problem) is remembered with the projects failing on it, and resolved once none does
any more: the project loads, its head is read again, it fails another way, or it is deleted. A project whose SHA a
commit settled keeps that refusal open until its next commit. What a previous process sent is not remembered: the
first round sweeps it (`failing`, `config_versions.ConfigVersions`).
"""

from collections.abc import Awaitable, Callable

from fact.core.logging import get_logger
from fact.core.refusals import RefusalClass
from fact.worker.load_errors import Refused

log = get_logger(__name__)

TRANSIENT_ROUNDS = 3  # rounds in a row the same SHA fails transiently before it is notified


class RefusalBook:
    """The refusals sent, so each is notified once and a factory problem resolved once nothing fails on it."""

    def __init__(
        self,
        send: Callable[[Refused], Awaitable[None]],
        key: Callable[[Refused], str],
        resolve: Callable[[str], Awaitable[None]] | None,
        sweep: Callable[[set[str]], Awaitable[None]] | None = None,
    ) -> None:
        self._send, self._key, self._resolve, self._sweep = send, key, resolve, sweep
        self._notified: dict[str, str] = {}  # project name (or key) to the refusal last notified
        self._failures: dict[str | None, tuple[str | None, int]] = {}  # project name to (SHA, rounds in a row)
        self._open: dict[str, set[str]] = {}  # a refusal sent by key to the projects failing on it
        self._settled: dict[str, Refused] = {}  # project name to the refusal its settled SHA got
        self.failed: dict[str, Refused] = {}  # project name to why its newest load failed, sent or not
        self._round: set[str] = set()  # the keys failing transiently this round, notified or not yet

    async def refuse(self, item: Refused) -> None:
        """Send the `error` notification, once per project and refusal however often a retry fails the same way."""
        self.note(item)
        key = self._key(item)
        if item.refusal_class != RefusalClass.PROJECT:  # resolved by key once no project fails on it
            self._open.setdefault(key, set()).add(item.project or "")
        sent = f"{key}:{item.home_sha}:{item.sandbox}:{item.error}"
        if self._notified.get(item.project or key) != sent:
            self._notified[item.project or key] = sent
            await self._send(item)

    def note(self, item: Refused) -> None:
        """Remember why the project's newest load failed, until a version of it loads (`serving_holds.py`)."""
        if item.project is not None:
            self.failed[item.project] = item

    def failing(self) -> set[str]:
        """Return the keys of the refusals sent by key still open, and of the failures this round retries."""
        return set(self._open) | self._round

    async def round_done(self) -> None:
        """
        End a config round: forget its transient failures; after the first, resolve a previous process's refusals.

        That is, the factory problems a previous process sent that nothing fails on now: its memory of what it sent
        died with it, and a cause passing since (Docker up, the upgrade a `fact` range needs) would leave them open for
        good. Retried after the next round if it fails.
        """
        sweep, failing = self._sweep, self.failing()
        self._round.clear()
        if sweep is None:
            return
        try:
            await sweep(failing)
        except Exception as exc:  # noqa: BLE001 - the API unreachable: swept after the next round
            log.warning("refusals_not_swept", error=str(exc))
            return
        self._sweep = None

    async def transient(self, item: Refused) -> None:
        """Log a failure tried again next round; notify it once the same SHA failed `TRANSIENT_ROUNDS` in a row."""
        self.note(item)
        self._round.add(self._key(item))
        sha, rounds = self._failures.get(item.project, (None, 0))
        rounds = rounds + 1 if sha == item.home_sha else 1
        self._failures[item.project] = (item.home_sha, rounds)
        log.warning("config_load_failed", project=item.project, home_sha=item.home_sha, rounds=rounds, error=item.error)
        if rounds >= TRANSIENT_ROUNDS:
            await self.refuse(item)

    def settle(self, item: Refused) -> None:
        """Remember the refusal a commit settled for the project's SHA: it stays open until its next commit."""
        self._failures.pop(item.project, None)
        self._settled[item.project or ""] = item
        self.note(item)

    async def passed(self, project: str, *, settled: bool = False) -> None:
        """
        `project` no longer fails on the keyed refusals (but its settled SHA's, with `settled`).

        Resolve each no other project fails on.
        """
        item = self._settled.get(project) if settled else None
        keep = None if item is None else self._key(item)
        if item is not None:
            self.note(item)
        elif settled:  # its settled SHA loaded: what failed since has passed
            self.failed.pop(project, None)
        for key, projects in list(self._open.items()):
            if key == keep or project not in projects:
                continue
            projects.discard(project)
            if not projects:
                del self._open[key]
                if self._resolve is not None:
                    await self._resolve(key)

    async def loaded(self, project: str) -> None:
        """Forget the project's refusals: its version at its new SHA loads."""
        self._failures.pop(project, None)
        self._settled.pop(project, None)
        self.failed.pop(project, None)
        await self.passed(project)

    def current(self, project: str) -> None:
        """Notify the project's next refusal again: a version of it was made current."""
        self._notified.pop(project, None)

    async def forget(self, project: str) -> None:
        """Forget a deleted project, and resolve what it alone failed on."""
        for known in (self._notified, self._failures, self._settled, self.failed):
            known.pop(project, None)
        await self.passed(project)
