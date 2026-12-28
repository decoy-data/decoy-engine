"""State that a finalizer may change: a lock whose writer side never waits.

The garbage collector can run a finalizer (`weakref.finalize`, `__del__`, the `finally` of a dropped
generator) between any two steps of any thread, also inside a `with lock:` block. A finalizer that
waits for a plain lock then waits for its own thread, and the process hangs. An `RLock` lets it in
instead, but in the middle of the holder's work: a set changes while it is iterated.

So a writer posts its change to a queue (`deque.append` is atomic) and applies it only when the lock
is free at that moment. Otherwise the holder applies it. Every reader takes the lock and applies what
waits before it looks, so a posted change is never missed. This is the pending-calls pattern of
CPython (`Py_AddPendingCall`) and of signal handlers that only set a flag.
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from typing import Generic, TypeVar

__all__ = ["Inbox"]

T = TypeVar("T")


class Inbox(Generic[T]):
    """`post(item)` from anywhere, a finalizer included; `with inbox:` to read or change the state.

    `apply` runs under the lock, once per item and in the order of the posts. It must not raise,
    take another lock or enter this inbox. A `with` block waits, so no finalizer may enter one."""

    def __init__(self, apply: Callable[[T], object]) -> None:
        self._apply = apply
        self._items: deque[T] = deque()
        self._lock = threading.Lock()

    def post(self, item: T) -> None:
        self._items.append(item)
        self._settle()

    def __enter__(self) -> None:
        self._lock.acquire()
        try:
            self._drain()
        except BaseException:
            self._lock.release()
            raise

    def __exit__(self, *exc: object) -> None:
        self._lock.release()
        self._settle()  # what was posted during the block

    def _drain(self) -> None:
        while self._items:
            self._apply(self._items.popleft())

    def _settle(self) -> None:
        """Apply what waits, unless a holder is there to do it. Looks again after the release: an
        item posted just before it found the lock taken."""
        while self._items and self._lock.acquire(blocking=False):
            try:
                self._drain()
            finally:
                self._lock.release()
