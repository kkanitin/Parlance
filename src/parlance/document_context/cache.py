"""A thread-safe cache that computes each key at most once at a time.

Document translation and the eval ask for the same document's summary from several
threads; the first caller makes the call while the others wait for its answer, so a
document costs one call. Only answers the caller marks as worth keeping are stored: a
failed call is tried again by the next caller (an eval retry, a new document job).
"""

import threading
from collections.abc import Callable, Hashable


class OnceCache[T]:
    """``get(key, compute, keep)``: the stored value, or ``compute()`` under a per-key lock."""

    def __init__(self) -> None:
        self._values: dict[Hashable, T] = {}
        self._locks: dict[Hashable, threading.Lock] = {}
        self._guard = threading.Lock()

    def get(
        self, key: Hashable, compute: Callable[[], T], keep: Callable[[T], bool]
    ) -> tuple[T, bool]:
        """The value for ``key`` and whether it came from the cache."""
        with self._guard:
            if key in self._values:
                return self._values[key], True
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            with self._guard:
                if key in self._values:
                    return self._values[key], True
            value = compute()
            if keep(value):
                with self._guard:
                    self._values[key] = value
            return value, False

    def __len__(self) -> int:
        with self._guard:
            return len(self._values)
