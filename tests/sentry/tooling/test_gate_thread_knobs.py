"""One owner for the library thread caps of the gate (TEST-SPEED--threads).

`scripts/dev/_gate_workers.py` owns the knob names and the values; `gates.sh` only applies what
`_gates_report.py --lib-env` prints. A thread-count name spelled in `gates.sh` would be a second
owner that drifts from the allowlist, so this sentry fails on any `*_NUM_THREADS` or
`*_MAX_THREADS` name in a non-comment line of the script."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

DEV = Path(__file__).resolve().parents[3] / "scripts" / "dev"
GATES = DEV / "gates.sh"
KNOB = re.compile(r"\b[A-Z][A-Z0-9_]*_(?:NUM|MAX)_THREADS\b")


def knob_lines(text: str) -> list[str]:
    """Non-comment lines of a shell script that name a thread-count variable."""
    return [
        ln.strip()
        for ln in text.splitlines()
        if not ln.lstrip().startswith("#") and KNOB.search(ln)
    ]


def test_gates_sh_names_no_thread_knob() -> None:
    assert knob_lines(GATES.read_text()) == []


@pytest.mark.parametrize(
    "line",
    [
        "export POLARS_MAX_THREADS=4",
        "env OMP_NUM_THREADS=2 python -m pytest",
        "  RAYON_NUM_THREADS=1 \"$BIN/python\" -m pytest",
        "export NUMEXPR_MAX_THREADS=8",
    ],
)
def test_the_guard_refuses_each_seeded_knob(line: str) -> None:
    assert knob_lines("set -e\n" + line + "\n") == [line.strip()]


def test_the_guard_ignores_comments() -> None:
    assert knob_lines("# POLARS_MAX_THREADS is set by the reporter\n") == []
