"""Code of a test that runs in the child process of an isolated run.

The child gets the variables of `execution.isolated._environment` and no others, so a test cannot
reach its code there through a variable of its own. The values go into the module file instead, as
constants at its top. `PYTHONPATH` is one of the variables that the child gets, so it finds the file.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

import pytest

__all__ = ["child_pythonpath", "install_child_module", "write_child_module"]


def write_child_module(folder: Path, name: str, source: str, **values: Any) -> None:
    """Write `source` as the module `name` in `folder`, with each of `values` as a constant."""
    folder.mkdir(parents=True, exist_ok=True)
    head = "from __future__ import annotations\n\n"
    constants = "".join(f"{key} = {value!r}\n" for key, value in values.items())
    (folder / f"{name}.py").write_text(f"{head}{constants}\n{source}", encoding="utf-8")
    # A second write in the same second can have the same size, and Python would run the old code.
    shutil.rmtree(folder / "__pycache__", ignore_errors=True)


def child_pythonpath(folder: Path | str) -> str:
    """`PYTHONPATH` with `folder` first, so a child finds the modules in it."""
    existing = os.environ.get("PYTHONPATH", "")
    return str(folder) + (os.pathsep + existing if existing else "")


def install_child_module(
    monkeypatch: pytest.MonkeyPatch, folder: Path, name: str, source: str, **values: Any
) -> None:
    """`write_child_module`, and the folder on the module path of each child of this test."""
    write_child_module(folder, name, source, **values)
    monkeypatch.setenv("PYTHONPATH", child_pythonpath(folder))
