"""Sentry: source text meets the pandas number parser only behind the long-exponent check.

`precise_xstrtod` in pandas 2 crashes Python on an exponent of ten or more digits. It is reached by
`pd.to_numeric` and by a `pd.read_csv` that guesses types. `parse_source_numbers` is the one caller
of the first. The second is called in three places, and `profile/_csv_numbers.py` puts the check in
front of them. The walk sees the functions under any receiver or alias.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
PARSER = {("internal/pandas_compat.py", "parse_source_numbers")}
# The adapter's two reads and the read of a cloud object's first bytes.
CSV_READS = {
    ("fileaccess/adapters/pandas.py", "read_csv"),
    ("fileaccess/adapters/pandas.py", "read_csv_parser_errors"),
    ("profile/_cloud_readers.py", "_csv_sample_from_window"),
}
# Who may call the adapter's reads: the functions that a watched read goes through.
ADAPTER_CALLERS = {
    ("profile/_csv_reader.py", "_read_whole"),
    ("profile/_csv_reader.py", "_read_chunks"),
    ("profile/_cloud_readers.py", "_read_csv_frame"),
}
ADAPTER_NAMES = (
    "read_csv",
    "read_csv_chunks",
    "read_csv_parser_errors",
    "read_csv_chunks_parser_errors",
)


def _sites(
    module: str, text: str, names: tuple[str, ...], owners: set[str]
) -> set[tuple[str, str]]:
    """Functions of `module` that name one of `names` on one of the modules in `owners`."""
    tree = ast.parse(text)
    bound: set[str] = set()
    direct: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            bound |= {(a.asname or a.name) for a in node.names if a.name in owners}
        elif isinstance(node, ast.ImportFrom) and node.module:
            for a in node.names:
                if f"{node.module}.{a.name}" in owners:
                    bound.add(a.asname or a.name)
                if node.module in owners and a.name in names:
                    direct.add(a.asname or a.name)
    found: set[tuple[str, str]] = set()

    def visit(node: ast.AST, owner: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = node.name
        if (
            (
                isinstance(node, ast.Attribute)
                and node.attr in names
                and ast.unparse(node.value) in bound
            )
            or (isinstance(node, ast.Name) and node.id in direct)
            or (
                isinstance(node, ast.Call)
                and ast.unparse(node.func) == "getattr"
                and len(node.args) > 1
                and ast.unparse(node.args[0]) in bound
                and getattr(node.args[1], "value", None) in names
            )
        ):
            found.add((module, owner))
        for child in ast.iter_child_nodes(node):
            visit(child, owner)

    visit(tree, "<module>")
    return found


def _live(names: tuple[str, ...], owners: set[str]) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if any(name in text for name in names):
            out |= _sites(path.relative_to(SRC).as_posix(), text, names, owners)
    return out


def test_source_cells_become_numbers_in_one_place() -> None:
    assert _live(("to_numeric",), {"pandas"}) == PARSER


def test_pandas_reads_a_csv_in_the_known_places() -> None:
    assert _live(("read_csv", "read_table", "read_fwf"), {"pandas"}) == CSV_READS


def test_the_adapter_reads_have_the_known_callers() -> None:
    assert _live(ADAPTER_NAMES, {"decoy_engine.fileaccess.adapters.pandas"}) == ADAPTER_CALLERS


@pytest.mark.parametrize(
    "text",
    [
        "import pandas as pd\ndef f(s):\n    return pd.to_numeric(s)\n",
        "import pandas\nparse = pandas.to_numeric\n",
        "from pandas import to_numeric as t\ndef f(s):\n    return t(s)\n",
        "import pandas as pd\ndef f(s):\n    return s.pipe(pd.to_numeric)\n",
        "import pandas as pd\ndef f(s):\n    return getattr(pd, 'to_numeric')(s)\n",
        "def f(s):\n    import pandas as pd\n    return pd.to_numeric(s)\n",
    ],
)
def test_a_seeded_direct_parse_is_seen(text: str) -> None:
    assert _sites("m.py", text, ("to_numeric",), {"pandas"})


def test_the_arrow_reader_and_a_comment_are_not_a_pandas_read() -> None:
    text = '"""pd.read_csv"""\nimport pyarrow.csv as pa_csv\nx = pa_csv.read_csv("f")\n'
    assert not _sites("m.py", text, ("read_csv",), {"pandas"})
