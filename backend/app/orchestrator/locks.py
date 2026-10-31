"""Per-decision and per-variant locks (Technical Design §8.5; ADR-08; EC-WS-04, FR-ORC-09).

One worker process; locks are created on demand. Lock order is decision, then
variant, so two use cases never deadlock. Runs on one variant therefore
execute in submission order.
"""

import threading
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager


class LockRegistry:
    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: dict[str, threading.RLock] = {}

    def _lock(self, key: str) -> threading.RLock:
        with self._guard:
            return self._locks.setdefault(key, threading.RLock())

    @contextmanager
    def hold(self, decision_id: str, variant_id: str | None = None) -> Iterator[None]:
        with ExitStack() as stack:
            stack.enter_context(self._lock(f"decision:{decision_id}"))
            if variant_id is not None:
                stack.enter_context(self._lock(f"variant:{variant_id}"))
            yield
