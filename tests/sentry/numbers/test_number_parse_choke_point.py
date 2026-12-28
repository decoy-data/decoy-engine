"""Sentry: source text meets the pandas number parser only behind the long-exponent check.

`precise_xstrtod` in pandas 2 crashes Python on an exponent of ten or more digits. It is reached by
`pd.to_numeric` and by a `pd.read_csv` that guesses types. `parse_source_numbers` is the one caller
of the first. The second is called in three places, and `profile/_csv_numbers.py` puts the check in
front of them. The walk sees the functions under any receiver or alias.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
# Each entry: module, function (dotted when nested), pandas or adapter name, how often it is named.
PARSER = {("internal/pandas_compat.py", "parse_source_numbers", "to_numeric"): 1}
# The adapter's two reads and the read of a cloud object's first bytes.
CSV_READS = {
    ("fileaccess/adapters/pandas.py", "read_csv", "read_csv"): 1,
    ("fileaccess/adapters/pandas.py", "read_csv_parser_errors", "read_csv"): 1,
    ("profile/_cloud_readers.py", "_csv_sample_from_window", "read_csv"): 1,
}
# Who may call the adapter's reads: the functions that a watched read goes through.
ADAPTER_CALLERS = {
    ("profile/_csv_reader.py", "_read_whole", "read_csv"): 1,
    ("profile/_csv_reader.py", "_read_whole", "read_csv_parser_errors"): 1,
    ("profile/_csv_reader.py", "_read_chunks", "read_csv_chunks"): 1,
    ("profile/_csv_reader.py", "_read_chunks", "read_csv_chunks_parser_errors"): 1,
    ("profile/_cloud_readers.py", "_read_csv_frame", "read_csv"): 1,
}
PANDAS_READS = ("read_csv", "read_table", "read_fwf")
ADAPTER_NAMES = (
    "read_csv",
    "read_csv_chunks",
    "read_csv_parser_errors",
    "read_csv_chunks_parser_errors",
)
Sites = Counter[tuple[str, str, str]]


def _sites(module: str, text: str, names: tuple[str, ...], owners: set[str]) -> Sites:
    """How often each function of `module` names one of `names` on a module in `owners`."""
    tree = ast.parse(text)
    bound: set[str] = set()
    direct: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            bound |= {(a.asname or a.name) for a in node.names if a.name in owners}
        elif isinstance(node, ast.ImportFrom) and node.module:
            for a in node.names:
                if f"{node.module}.{a.name}" in owners:
                    bound.add(a.asname or a.name)
                if node.module in owners and a.name in names:
                    direct[a.asname or a.name] = a.name
    found: Sites = Counter()

    def named(node: ast.AST) -> str | None:
        if isinstance(node, ast.Attribute) and ast.unparse(node.value) in bound:
            return node.attr
        if isinstance(node, ast.Name):
            return direct.get(node.id)
        if (
            isinstance(node, ast.Call)
            and ast.unparse(node.func) == "getattr"
            and len(node.args) > 1
            and ast.unparse(node.args[0]) in bound
        ):
            return getattr(node.args[1], "value", None)
        return None

    def visit(node: ast.AST, owner: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            owner = f"{owner}.{node.name}" if owner else node.name
        name = named(node)
        if name in names:
            found[module, owner, str(name)] += 1
        for child in ast.iter_child_nodes(node):
            visit(child, owner)

    visit(tree, "")
    return found


def _live(names: tuple[str, ...], owners: set[str]) -> Sites:
    out: Sites = Counter()
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if any(name in text for name in names):
            out += _sites(path.relative_to(SRC).as_posix(), text, names, owners)
    return out


def test_source_cells_become_numbers_in_one_place() -> None:
    assert _live(("to_numeric",), {"pandas"}) == PARSER


def test_pandas_reads_a_csv_in_the_known_places() -> None:
    assert _live(PANDAS_READS, {"pandas"}) == CSV_READS


def test_the_adapter_reads_have_the_known_callers() -> None:
    assert _live(ADAPTER_NAMES, {"decoy_engine.fileaccess.adapters.pandas"}) == ADAPTER_CALLERS


@pytest.mark.parametrize("extra", ["pd.read_table(f)", "pd.read_csv(f)"])
def test_another_read_in_a_listed_function_is_seen(extra: str) -> None:
    base = "import pandas as pd\ndef read_csv(f):\n    g(pd.read_csv, f)\n"
    before = _sites("m.py", base, PANDAS_READS, {"pandas"})
    assert before == {("m.py", "read_csv", "read_csv"): 1}
    assert _sites("m.py", f"{base}    {extra}\n", PANDAS_READS, {"pandas"}) != before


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
