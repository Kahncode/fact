"""A project registry without an API, for the tests."""

from collections.abc import Sequence

from fact.core.settings_sections import ProjectRef


class StaticRegistry:
    """A fixed list of projects (`fact.worker.registry.Registry`), in place of the API's."""

    def __init__(self, refs: Sequence[ProjectRef] = ()) -> None:
        self._refs = list(refs)

    async def projects(self) -> list[ProjectRef]:
        return list(self._refs)

    async def get(self, name: str) -> ProjectRef | None:
        return next((r for r in self._refs if r.name == name), None)
