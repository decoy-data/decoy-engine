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

from tests.sentry.fa.callgraph import Graph, build_graph
from tests.sentry.fa.resolve import resolve
from tests.sentry.layout._no_infer_scan import module_hits

SRC = Path(__file__).resolve().parents[3] / "src"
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


def _sites(graph: Graph, names: tuple[str, ...], owner: str) -> Sites:
    """How often each function names one of `names` of the module `owner`, by the shared resolver."""
    targets = {f"{owner}.{name}": name for name in names}
    found: Sites = Counter()
    for module, (_, is_package) in graph.index.trees.items():
        path = module.partition(".")[2].replace(".", "/")
        path = f"{path}/__init__.py" if is_package else f"{path}.py"
        for hit in module_hits(graph, module):
            node = hit.node
            if isinstance(node, ast.Call):
                named = resolve(node.func, hit.scope, graph.index) == "getattr"
            else:
                named = isinstance(node, (ast.Name, ast.Attribute)) and isinstance(
                    node.ctx, ast.Load
                )
            name = targets.get(resolve(node, hit.scope, graph.index) or "") if named else None
            if name is not None:
                found[path, hit.label or "", name] += 1
    return found


@pytest.fixture(scope="module")
def engine() -> Graph:
    return build_graph(SRC, "decoy_engine")


def _seeded(tmp_path: Path, text: str, names: tuple[str, ...], owner: str = "pandas") -> Sites:
    package = tmp_path / "pkg" / "sub"
    package.mkdir(parents=True, exist_ok=True)
    for folder in (package.parent, package):
        (folder / "__init__.py").write_text("", encoding="utf-8")
    (package / "m.py").write_text(text, encoding="utf-8")
    return _sites(build_graph(tmp_path, "pkg"), names, owner)


def test_source_cells_become_numbers_in_one_place(engine: Graph) -> None:
    assert _sites(engine, ("to_numeric",), "pandas") == PARSER


def test_pandas_reads_a_csv_in_the_known_places(engine: Graph) -> None:
    assert _sites(engine, PANDAS_READS, "pandas") == CSV_READS


def test_the_adapter_reads_have_the_known_callers(engine: Graph) -> None:
    owner = "decoy_engine.fileaccess.adapters.pandas"
    assert _sites(engine, ADAPTER_NAMES, owner) == ADAPTER_CALLERS


@pytest.mark.parametrize("extra", ["pd.read_table(f)", "pd.read_csv(f)"])
def test_another_read_in_a_listed_function_is_seen(tmp_path: Path, extra: str) -> None:
    base = "import pandas as pd\ndef read_csv(f):\n    g(pd.read_csv, f)\n"
    before = _seeded(tmp_path, base, PANDAS_READS)
    assert before == {("sub/m.py", "read_csv", "read_csv"): 1}
    assert _seeded(tmp_path, f"{base}    {extra}\n", PANDAS_READS) != before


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
def test_a_seeded_direct_parse_is_seen(tmp_path: Path, text: str) -> None:
    assert _seeded(tmp_path, text, ("to_numeric",)).total() == 1


def test_the_arrow_reader_and_a_comment_are_not_a_pandas_read(tmp_path: Path) -> None:
    text = '"""pd.read_csv"""\nimport pyarrow.csv as pa_csv\nx = pa_csv.read_csv("f")\n'
    assert not _seeded(tmp_path, text, ("read_csv",))


@pytest.mark.parametrize(
    "text",
    [
        "from ..files import pandas as adapter\ndef f(h):\n    return adapter.read_csv(h)\n",
        "from ..files.pandas import read_csv as r\ndef f(h):\n    return r(h)\n",
    ],
)
def test_a_relative_import_of_the_adapter_is_seen(tmp_path: Path, text: str) -> None:
    found = _seeded(tmp_path, text, ADAPTER_NAMES, "pkg.files.pandas")
    assert found == {("sub/m.py", "f", "read_csv"): 1}
