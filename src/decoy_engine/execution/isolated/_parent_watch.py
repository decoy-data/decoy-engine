"""End an isolated child whose parent is gone, on a host where the child has no memory cap.

The parent holds the time limit, so a parent that dies without its cleanup (SIGTERM or SIGKILL to
its pid alone) would leave an unbounded child behind. macOS has no parent-death signal, so the
child watches its parent pid: a change means it was reparented.

Source pattern: the getppid() poll of multiprocessing's resource tracker and of Erlang ports.
"""

from __future__ import annotations

import os
import threading
import time

from decoy_engine.execution.isolated._memory_cap import cap_supported
from decoy_engine.fileaccess import run_in_context

_POLL_SECONDS = 0.2


def _watch(parent: int) -> None:
    # A parent that died before the watch began leaves the child with pid 1 as its parent.
    while os.getppid() == parent and parent != 1:
        time.sleep(_POLL_SECONDS)
    os._exit(1)


def end_with_parent() -> None:
    """Start the watch where no memory cap holds the child."""
    if not cap_supported():
        watch = run_in_context(_watch)
        threading.Thread(target=watch, args=(os.getppid(),), daemon=True).start()
