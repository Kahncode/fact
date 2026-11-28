"""
What a wait's polls share between activities, kept in the process by key.

Each poll is its own short activity, so state kept for the whole wait (ETags, so an unchanged resource costs no rate
limit; permission lookups) lives here.

A process-local cache: a poll that lands on another worker, or after a restart, only starts afresh, which changes
nothing but speed and rate limit. The oldest entries go once `size` keys are kept.
"""

from collections import OrderedDict
from collections.abc import Callable, Hashable

DEFAULT_SIZE = 256  # waits going on at once in one worker process, with room to spare


class PollCache[K: Hashable, V]:
    """One value per key (a run's PR, say), made by `make` on first use; least recently used dropped beyond `size`."""

    def __init__(self, make: Callable[[K], V], size: int = DEFAULT_SIZE) -> None:
        self._make = make
        self._size = size
        self._kept: OrderedDict[K, V] = OrderedDict()

    def get(self, key: K) -> V:
        if key in self._kept:
            self._kept.move_to_end(key)
            return self._kept[key]
        value = self._kept[key] = self._make(key)
        while len(self._kept) > self._size:
            self._kept.popitem(last=False)
        return value
