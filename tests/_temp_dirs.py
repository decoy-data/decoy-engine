"""`kept_dir`: a temp folder for a whole test process, removed when the process ends.

For a test module that needs a folder at import or once per hypothesis example, where pytest's
`tmp_path` cannot be used. Everywhere else use `tmp_path` or `tmp_path_factory`.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

_MADE: list[Path] = []


def kept_dir(prefix: str) -> Path:
    path = Path(tempfile.mkdtemp(prefix=prefix))
    _MADE.append(path)
    return path


def remove_kept_dirs() -> None:
    """Called by `pytest_unconfigure`, also in an xdist worker."""
    while _MADE:
        shutil.rmtree(_MADE.pop(), ignore_errors=True)
