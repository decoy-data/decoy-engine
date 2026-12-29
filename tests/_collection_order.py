"""Hand pytest its path arguments in path order.

pytest 9.1.1 collects a folder again when a file that sits directly in it follows a file of one of
its subfolders. The subfolder gets a new node, and the autouse fixtures of its conftest.py, which
belong to the first node, no longer apply to the files that come later. Sorting by path part keeps
everything below one folder together, so that cannot happen. Ids of one file keep their order.

A `--stepwise` resume over several files can skip a file, because the order is not the typed one.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest


def ordered(args: list[str], base: Path) -> list[str]:
    """`args` sorted by the parts of the path before `::`, relative ones read from `base`."""
    return sorted(args, key=lambda a: Path(os.path.abspath(base / a.split("::", 1)[0])).parts)


def pytest_configure(config: pytest.Config) -> None:
    # `--pyargs` arguments are module names, not paths.
    if not config.getoption("pyargs"):
        config.args[:] = ordered(config.args, config.invocation_params.dir)
