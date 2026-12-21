"""One output-assembly path (UF-DOMAIN S1): a masked pandas frame becomes an output table only in
`table_from_pandas_keeping_source_types`, so no route can bring back a pandas type round trip
for a column no rule changed.

Pure AST over `src/decoy_engine/execution/`: a call to `Table.from_pandas`, `RecordBatch.from_pandas`
or `Schema.from_pandas` is red unless its (module, function) is listed in `ALLOWED` with the reason
it does not build an output table. Output-bound code calls the assembler instead.

Named limits: a conversion reached through an alias of `pa` or through `getattr` is not modelled,
and `pa.array(..., from_pandas=True)` (a column, not a table) is out of scope. The list may only
shrink: an entry whose call site is gone fails.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
EXECUTION = ROOT / "src" / "decoy_engine" / "execution"
ASSEMBLER = ("execution/pipeline/_source_types.py", "table_from_pandas_keeping_source_types")
CONSTRUCTORS = frozenset({"Table", "RecordBatch", "Schema"})

ALLOWED: dict[tuple[str, str], str] = {
    ASSEMBLER: "the one assembler",
    ("execution/_mixed_fk_bridge.py", "_write_back_fk_column"): (
        "converts one FK key column to read back its resolved Arrow type; the stitch writes that "
        "column, not a table"
    ),
    ("execution/_transforms_table.py", "_apply_ops"): (
        "infers the schema of the columns a transform derives; no table is built"
    ),
    ("execution/_unified_slice_admission.py", "cheap_admission"): (
        "the admission-only round trip that checks the frame converts as the oracle would; the "
        "result is compared, never published"
    ),
    ("execution/pipeline/_lifecycle_inputs.py", "_read_csv"): "reads a source sample (input)",
    (
        "execution/pipeline/_lifecycle_inputs.py",
        "_read_fixed_width",
    ): "reads a source sample (input)",
}


def _sites(source: str) -> list[str]:
    """The enclosing function name of every table-level `from_pandas` call in `source`."""
    found: list[str] = []

    def walk(node: ast.AST, function: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = (
                child.name
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                else function
            )
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and child.func.attr == "from_pandas"
                and isinstance(child.func.value, ast.Attribute)
                and child.func.value.attr in CONSTRUCTORS
            ):
                found.append(function)
            walk(child, inner)

    walk(ast.parse(source), "<module>")
    return found


def _live() -> Counter[tuple[str, str]]:
    live: Counter[tuple[str, str]] = Counter()
    for path in sorted(EXECUTION.rglob("*.py")):
        rel = "execution/" + path.relative_to(EXECUTION).as_posix()
        for function in _sites(path.read_text(encoding="utf-8")):
            live[(rel, function)] += 1
    return live


def test_only_the_assembler_and_listed_non_output_sites_convert_a_frame() -> None:
    stray = sorted(set(_live()) - set(ALLOWED))
    assert not stray, f"a frame becomes a table outside the one assembler: {stray}"


def test_every_listed_site_still_exists() -> None:
    stale = sorted(set(ALLOWED) - set(_live()))
    assert not stale, f"remove the stale entry (the list may only shrink): {stale}"


def test_the_assembler_is_the_output_path_of_every_pandas_route() -> None:
    for module in ("_pandas_adapter.py", "_sequential.py", "_unified_slice_evidence.py"):
        text = (EXECUTION / module).read_text(encoding="utf-8")
        assert "table_from_pandas_keeping_source_types(" in text, module


_SEEDED_DIRECT = """
import pyarrow as pa

def reconstruct_source_shaped_output(frame, source, untouched):
    return pa.Table.from_pandas(frame, preserve_index=False)
"""

_SEEDED_ASSEMBLER = """
from decoy_engine.execution.pipeline._source_types import table_from_pandas_keeping_source_types

def reconstruct_source_shaped_output(frame, source, untouched):
    return table_from_pandas_keeping_source_types(frame, source, untouched)
"""


def test_scan_sees_a_direct_conversion_and_ignores_the_assembler_call() -> None:
    assert _sites(_SEEDED_DIRECT) == ["reconstruct_source_shaped_output"]
    assert _sites(_SEEDED_ASSEMBLER) == []


def test_scan_sees_record_batch_and_schema_conversions() -> None:
    code = (
        "def f(x):\n    a = pa.RecordBatch.from_pandas(x)\n    return pa.Schema.from_pandas(x), a\n"
    )
    assert _sites(code) == ["f", "f"]


# TYPE-ROUNDTRIP S1 (AT-11): an exact output reaches an output table only through
# `ExactOutputs.take_arrow_columns`. Every assembler call under `execution/` passes
# `arrow_columns=<store>.take_arrow_columns(...)`, or is listed with the reason it runs no handler.

ASSEMBLER_FUNCTION = "table_from_pandas_keeping_source_types"
EXACT_ALLOWED: dict[tuple[str, str], str] = {
    ("execution/_unified_slice_evidence.py", "reconstruct_source_shaped_output"): (
        "rebuilds an output from already masked Arrow columns; it runs no strategy handler"
    ),
    ("execution/pipeline/_mixed_columns.py", "assemble_mixed"): (
        "assembles from already-masked native and python halves; no strategy handler"
    ),
}


def _aliases(tree: ast.AST) -> set[str]:
    """Every local name the assembler is bound to by an import."""
    names = {ASSEMBLER_FUNCTION}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names |= {a.asname for a in node.names if a.name == ASSEMBLER_FUNCTION and a.asname}
    return names


def _assembler_calls(source: str) -> list[tuple[str, ast.Call]]:
    """(enclosing function, call) of every assembler call: the one traversal both scans share."""
    tree = ast.parse(source)
    aliases = _aliases(tree)
    found: list[tuple[str, ast.Call]] = []

    def called(call: ast.Call) -> bool:
        f = call.func
        return (isinstance(f, ast.Name) and f.id in aliases) or (
            isinstance(f, ast.Attribute) and f.attr in aliases
        )

    def walk(node: ast.AST, function: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = (
                child.name
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                else function
            )
            if isinstance(child, ast.Call) and called(child):
                found.append((function, child))
            walk(child, inner)

    walk(tree, "<module>")
    return found


def _keyword_call(call: ast.Call, name: str, method: str) -> ast.Call | None:
    """The value of keyword `name` when it is a call of `<x>.<method>(...)`, else None."""
    for kw in call.keywords:
        v = kw.value
        if kw.arg == name and isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute):
            return v if v.func.attr == method else None
    return None


def _exact_sites(source: str) -> list[tuple[str, bool]]:
    """(enclosing function, passes `arrow_columns=<...>.take_arrow_columns(...)`) per assembler call."""
    return [
        (function, _keyword_call(call, "arrow_columns", "take_arrow_columns") is not None)
        for function, call in _assembler_calls(source)
    ]


def _exact_live() -> dict[tuple[str, str], bool]:
    live: dict[tuple[str, str], bool] = {}
    for path in sorted(EXECUTION.rglob("*.py")):
        rel = "execution/" + path.relative_to(EXECUTION).as_posix()
        for function, ok in _exact_sites(path.read_text(encoding="utf-8")):
            live[(rel, function)] = live.get((rel, function), True) and ok
    return live


def test_at11_every_assembler_call_takes_its_exact_columns_from_the_store() -> None:
    bad = sorted(k for k, ok in _exact_live().items() if not ok and k not in EXACT_ALLOWED)
    assert not bad, (
        f"an assembler call without arrow_columns=<store>.take_arrow_columns(...): {bad}"
    )


def test_at11_every_listed_exemption_still_calls_the_assembler_without_the_store() -> None:
    live = _exact_live()
    stale = sorted(k for k in EXACT_ALLOWED if k not in live or live[k])
    assert not stale, f"remove the stale entry: {stale}"


_TAKES = """
def run(frames, sources, exact):
    return table_from_pandas_keeping_source_types(
        frames, sources, set(), arrow_columns=exact.take_arrow_columns("t", sources)
    )
"""


@pytest.mark.parametrize(
    "tail",
    ["", ", arrow_columns={}", ", arrow_columns=None", ', arrow_columns=exact.other("t")'],
    ids=["missing", "empty_dict", "none", "other_call"],
)
def test_at11_scan_refuses_every_call_without_the_store(tail: str) -> None:
    code = f"def run(f, s, exact):\n    return table_from_pandas_keeping_source_types(f, s, set(){tail})\n"
    assert _exact_sites(code) == [("run", False)]


def test_at11_scan_accepts_the_store_call_and_sees_an_alias_and_a_module_attribute() -> None:
    assert _exact_sites(_TAKES) == [("run", True)]
    aliased = (
        "from m import table_from_pandas_keeping_source_types as build\n"
        "def run(f, s):\n    return build(f, s, set())\n"
    )
    assert _exact_sites(aliased) == [("run", False)]
    attr = "def run(f, s):\n    return mod.table_from_pandas_keeping_source_types(f, s, set())\n"
    assert _exact_sites(attr) == [("run", False)]


# EXACT-PRODUCED-INTS E6b: a call that takes exact columns also takes a table-scoped failed-cell
# view, so a recorded cell that cannot share its column reaches quarantine from every such route.


def _first_arg(call: ast.Call) -> str | None:
    return ast.dump(call.args[0]) if call.args else None


def _view_sites(source: str) -> list[tuple[str, bool]]:
    """(enclosing function, passes `failed_cells=<x>.table(T)` for the same T as its
    `take_arrow_columns(T, ...)`) per store-reading assembler call."""
    found: list[tuple[str, bool]] = []
    for function, call in _assembler_calls(source):
        store = _keyword_call(call, "arrow_columns", "take_arrow_columns")
        if store is None:
            continue
        view = _keyword_call(call, "failed_cells", "table")
        found.append((function, view is not None and _first_arg(view) == _first_arg(store)))
    return found


def test_at11_every_store_reading_assembler_call_passes_a_table_scoped_failed_cell_view() -> None:
    bad: list[tuple[str, str]] = []
    seen = 0
    for path in sorted(EXECUTION.rglob("*.py")):
        rel = "execution/" + path.relative_to(EXECUTION).as_posix()
        for function, ok in _view_sites(path.read_text(encoding="utf-8")):
            seen += 1
            if not ok:
                bad.append((rel, function))
    assert seen >= 2, "the scan found no store-reading assembler call: it is blind"
    assert not bad, f"an assembler call without failed_cells=<cells>.table(...): {sorted(bad)}"


_STORE_CALL = (
    "def run(f, s, exact, cells):\n"
    "    return table_from_pandas_keeping_source_types(\n"
    '        f, s, set(), arrow_columns=exact.take_arrow_columns("t", s){tail}\n'
    "    )\n"
)


@pytest.mark.parametrize(
    "tail",
    [
        "",
        ", failed_cells=None",
        ", failed_cells={}",
        ", failed_cells=cells",
        ', failed_cells=cells.other("t")',
    ],
    ids=["missing", "none", "dict", "bare_name", "wrong_method"],
)
def test_at11_view_scan_refuses_a_missing_or_unscoped_view(tail: str) -> None:
    assert _view_sites(_STORE_CALL.format(tail=tail)) == [("run", False)]


def test_at11_view_scan_accepts_a_table_view_and_ignores_calls_without_the_store() -> None:
    assert _view_sites(_STORE_CALL.format(tail=', failed_cells=cells.table("t")')) == [
        ("run", True)
    ]
    plain = "def run(f, s):\n    return table_from_pandas_keeping_source_types(f, s, set())\n"
    assert _view_sites(plain) == []


_WRONG_TABLE_ALIAS = (
    "from m import table_from_pandas_keeping_source_types as build\n"
    "def run(f, s, exact, cells):\n"
    '    return build(f, s, set(), arrow_columns=exact.take_arrow_columns("t", s),'
    ' failed_cells=cells.table("u"))\n'
)
_WRONG_TABLE_QUALIFIED = (
    "def run(f, s, exact, cells):\n"
    "    return mod.table_from_pandas_keeping_source_types(\n"
    '        f, s, set(), arrow_columns=exact.take_arrow_columns("t", s),\n'
    '        failed_cells=cells.table("u"))\n'
)


@pytest.mark.parametrize(
    "code", [_WRONG_TABLE_ALIAS, _WRONG_TABLE_QUALIFIED], ids=["alias", "qualified"]
)
def test_at11_view_scan_refuses_a_view_of_another_table(code: str) -> None:
    assert _view_sites(code) == [("run", False)]


def test_at11_view_scan_accepts_the_same_table_expression_on_both_sides() -> None:
    code = _STORE_CALL.replace('take_arrow_columns("t", s)', "take_arrow_columns(t, s)").format(
        tail=", failed_cells=cells.table(t)"
    )
    assert _view_sites(code) == [("run", True)]
