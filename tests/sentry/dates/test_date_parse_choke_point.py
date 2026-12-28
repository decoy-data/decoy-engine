"""Sentry: source cells become dates only through `contracts.calendar_dates.parse_source_dates`.

`pandas.to_datetime` warns about an unknown time zone or a guessed day order with the whole cell in
the text, and a warning goes to stderr. The one reader keeps those warnings in. The walk is over the
source tree and sees the function under any receiver or alias. `NOT_CELLS` lists the calls that read
numbers the engine computed, never a source cell.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
READER = ("contracts/calendar_dates.py", "parse_source_dates")
_GENERATOR = "generators/_distribution.py"
NOT_CELLS = {
    (_GENERATOR, "_generate_distribution_datetime"): "drawn nanoseconds",
    (_GENERATOR, "_generate_distribution_fitted_datetime"): "drawn nanoseconds and declared days",
    (
        "execution/native/_bucket_perturb_ext.py",
        "_bucket_start_and_size",
    ): "year, month and day numbers",
}


def _sites(module: str, text: str) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()

    def visit(node: ast.AST, owner: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = node.name
        named = (
            (isinstance(node, ast.Attribute) and node.attr == "to_datetime")
            or (isinstance(node, ast.alias) and node.name == "to_datetime")
            or (isinstance(node, ast.Name) and node.id == "to_datetime")
            or (isinstance(node, ast.Constant) and node.value == "to_datetime")
        )
        if named:
            found.add((module, owner))
        for child in ast.iter_child_nodes(node):
            visit(child, owner)

    visit(ast.parse(text), "<module>")
    return found


def _live() -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "to_datetime" in text:
            out |= _sites(path.relative_to(SRC).as_posix(), text)
    return out


def test_source_cells_are_parsed_as_dates_in_one_place() -> None:
    assert _live() == {READER, *NOT_CELLS}


@pytest.mark.parametrize(
    "text",
    [
        "import pandas as pd\ndef f(s):\n    return pd.to_datetime(s)\n",
        "from pandas import to_datetime as t\ndef f(s):\n    return t(s)\n",
        "import pandas\nparse = pandas.to_datetime\n",
        "import pandas as pd\ndef f(s):\n    return s.pipe(pd.to_datetime)\n",
        "import pandas as pd\ndef f(s):\n    return getattr(pd, 'to_datetime')(s)\n",
    ],
)
def test_a_seeded_direct_parse_is_seen(text: str) -> None:
    assert _sites("m.py", text)


def test_a_comment_or_another_name_is_not_a_parse() -> None:
    assert not _sites("m.py", '"""Uses pd.to_datetime(x)."""\nx = stamp.to_datetime64()\n')
