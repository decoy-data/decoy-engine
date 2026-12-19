"""A `when`-gated categorical admits a source only if its Arrow type is on the allowlist.

Rows the gate leaves keep their source values beside the labels, so the source Arrow type must
be the label type (`gated_source_admitted`). The verdict reads the schema, so it is the same for
a gate that matches no row, some rows or every row. Each matrix cell either gives the
`category_output_type` column with kept rows unchanged, or the coded value-free refusal.
"""

from __future__ import annotations

import decimal
import math
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.contracts.value_keyed import category_output_type, gated_source_admitted
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.plan import PlanCompileError
from tests.native._chunked_entry_support import NEEDS_COMPANION
from tests.unit.execution.test_gated_string_on_numeric import _CODE, _run_two

MARKER = "PRIVATE_SOURCE_MARKER"
# A numeric source under string labels is already refused at compile by the shape rule from
# main; every other off-list cell is refused by the ingest guard. Both are coded and value-free.
_REFUSALS = (ExecutionError, PlanCompileError)
_CODES = {_CODE, "when_string_output_on_numeric_unsupported"}

# (id, Arrow type, two source values). The marker rides the text-like types.
ZOO: list[tuple[str, pa.DataType, list[Any]]] = [
    ("string", pa.string(), ["picked", MARKER]),
    ("large_string", pa.large_string(), ["picked", MARKER]),
    ("string_null", pa.string(), ["picked", None]),
    ("string_all_null", pa.string(), [None, None]),
    ("dictionary", pa.dictionary(pa.int8(), pa.string()), ["picked", MARKER]),
    ("int64", pa.int64(), [1, 2]),
    ("int32", pa.int32(), [1, 2]),
    ("uint64", pa.uint64(), [1, 2]),
    ("float64", pa.float64(), [1.5, float("nan")]),
    ("float32", pa.float32(), [1.5, 2.5]),
    ("decimal", pa.decimal128(5, 2), [decimal.Decimal("1.25"), decimal.Decimal("2.50")]),
    ("bool", pa.bool_(), [True, False]),
    ("binary", pa.binary(), [b"a", b"b"]),
    ("null", pa.null(), [None, None]),
]
LABELS: dict[str, list[Any]] = {"str": ["X"], "int": [7], "float": [2.5]}
GATES: dict[str, str] = {"zero_match": "g > 100", "partial": "g == 1", "all_rows": "g >= 0"}


def _col(labels: list[Any], when: str) -> dict[str, Any]:
    return {
        "name": "c",
        "strategy": "categorical",
        "namespace": "ns",
        "deterministic": True,
        "when": when,
        "provider_config": {"categories": labels},
    }


def _run(tmp_path: Path, typ: pa.DataType, values: list[Any], labels: list[Any], when: str) -> Any:
    table = pa.table(
        {
            "c": pa.array(values, type=typ)
            if not pa.types.is_dictionary(typ)
            else pa.array(values).dictionary_encode(),
            "g": pa.array([1, 2], pa.int64()),
        }
    )
    cols = [_col(labels, when), {"name": "g", "strategy": "passthrough"}]
    return _run_two(tmp_path, table, cols)


def _same(a: Any, b: Any) -> bool:
    if a is None or (isinstance(a, float) and math.isnan(a)):
        return b is None or (isinstance(b, float) and math.isnan(b))
    return bool(a == b)


@pytest.mark.parametrize("gate", GATES)
@pytest.mark.parametrize("kind", LABELS)
@pytest.mark.parametrize(("name", "typ", "values"), ZOO, ids=[z[0] for z in ZOO])
def test_the_allowlist_decides_the_cell_whatever_the_gate(
    tmp_path: Path, name: str, typ: pa.DataType, values: list[Any], kind: str, gate: str
) -> None:
    labels = LABELS[kind]
    if not gated_source_admitted(typ, labels):
        with pytest.raises(_REFUSALS) as exc:
            _run(tmp_path, typ, values, labels, GATES[gate])
        assert exc.value.code in _CODES
        assert MARKER not in str(exc.value)
        return
    out = _run(tmp_path, typ, values, labels, GATES[gate]).column("c")
    # Text keeps its source width beside the labels; every other kind gets the label type.
    assert out.type in {category_output_type(labels), typ}
    got = out.to_pylist()
    selected = {"zero_match": [], "partial": [0], "all_rows": [0, 1]}[gate]
    for row in range(2):
        if row not in selected:
            assert _same(got[row], values[row])


def test_the_matrix_has_admitted_and_refused_cells_for_every_kind() -> None:
    for labels in LABELS.values():
        verdicts = {gated_source_admitted(t, labels) for _, t, _ in ZOO}
        assert verdicts == {True, False}


def test_both_text_widths_are_on_the_list_and_numeric_kinds_are_not_crossed() -> None:
    assert gated_source_admitted(pa.float64(), [2.5])
    assert gated_source_admitted(pa.string(), ["X"])
    assert gated_source_admitted(pa.large_string(), ["X"])
    # string_view is not text for this engine, so it stays refused.
    assert not gated_source_admitted(pa.string_view(), ["X"])
    # A numeric source under string labels, and text under numeric labels, stay refused.
    assert not gated_source_admitted(pa.int64(), ["X"])
    assert not gated_source_admitted(pa.large_string(), [7])
    assert not gated_source_admitted(pa.large_string(), [2.5])


@pytest.mark.parametrize("when", ["g > 100", "g == 1", "g >= 0"], ids=["zero", "partial", "all"])
def test_a_large_string_source_runs_whole_frame_like_a_string_source(
    tmp_path: Path, when: str
) -> None:
    labels = ["X", "Y", "Z"]
    (tmp_path / "s").mkdir()
    (tmp_path / "l").mkdir()
    narrow = _run(tmp_path / "s", pa.string(), ["picked", MARKER], labels, when)
    wide = _run(tmp_path / "l", pa.large_string(), ["picked", MARKER], labels, when)
    assert wide.column("c").cast(pa.string()).to_pylist() == narrow.column("c").to_pylist()
    assert wide.column("c").cast(pa.string()).equals(narrow.column("c"))


@NEEDS_COMPANION
def test_large_string_is_admitted_chunked_and_matches_the_string_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.native._c8_i_support import run_oracle_leg
    from tests.native._chunked_entry_support import categorical, make_config, passthrough

    config = make_config([{**categorical("s"), "when": "p == 'x'"}, passthrough("p")])
    outs = {}
    for name, typ in (("string", pa.string()), ("large_string", pa.large_string())):
        table = pa.table({"s": pa.array(["a", "b"], typ), "p": pa.array(["x", "y"])})
        result, _ = run_oracle_leg(config, [table.slice(0, 1), table.slice(1)], monkeypatch)
        outs[name] = pa.concat_tables(result).column("s").cast(pa.string()).to_pylist()
    assert outs["large_string"] == outs["string"]
    assert outs["string"][1] == "b"  # the row the gate leaves keeps its value


def test_decimal_source_with_string_labels_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ExecutionError) as exc:
        _run(tmp_path, *ZOO[10][1:], ["X"], "g == 1")
    assert exc.value.code == _CODE


def test_dictionary_source_with_string_labels_is_refused_not_a_pandas_error(
    tmp_path: Path,
) -> None:
    with pytest.raises(ExecutionError) as exc:
        _run(tmp_path, *ZOO[4][1:], ["X"], "g == 1")
    assert exc.value.code == _CODE


def test_int32_source_with_int_labels_and_a_zero_match_gate_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ExecutionError) as exc:
        _run(tmp_path, pa.int32(), [1, 2], [7], "g > 100")
    assert exc.value.code == _CODE


def test_zero_match_gates_give_the_label_type(tmp_path: Path) -> None:
    assert _run(tmp_path, pa.int64(), [1, 2], [7], "g > 100").column("c").type == pa.int64()
    assert (
        _run(tmp_path, pa.string(), [None, None], ["X"], "g > 100").column("c").type == pa.string()
    )
    assert _run(tmp_path, pa.null(), [None, None], [2.5], "g > 100").column("c").type == (
        pa.float64()
    )


def test_a_gated_matching_kind_keeps_the_unselected_row(tmp_path: Path) -> None:
    out = _run(tmp_path, pa.string(), ["picked", "kept"], ["X"], "g == 1").column("c")
    assert out.to_pylist() == ["X", "kept"]


def test_the_gate_cannot_launder_the_pandas_form(tmp_path: Path) -> None:
    # An object-typed decimal and a plain int32 are refused from the schema, not from a mask.
    assert not gated_source_admitted(pa.decimal128(5, 2), ["X"])
    assert not gated_source_admitted(pa.int32(), [7])
    assert pd.api.types.is_object_dtype(pd.Series([decimal.Decimal("1")]))


def _routes(table: pa.Table, when: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Each chunked route on the same gated config: the output column type, or the code."""
    from tests.native._c8_i_support import run_native_below_gate, run_oracle_leg
    from tests.native._chunked_entry_support import categorical, make_config, passthrough

    config = make_config([{**categorical("s"), "when": when}, passthrough("p")])
    chunks = [table.slice(0, 1), table.slice(1)]
    out: dict[str, Any] = {}
    for name, run in (
        ("oracle", lambda: run_oracle_leg(config, chunks, monkeypatch, below_gate=True)),
        ("native", lambda: run_native_below_gate(config, chunks)),
    ):
        try:
            result, _ = run()
            out[name] = (pa.concat_tables(result).field("s").type, None)
        except (ExecutionError, PlanCompileError) as exc:
            out[name] = (None, exc.code)
    return out


@NEEDS_COMPANION
@pytest.mark.parametrize(
    ("typ", "values", "code"),
    [
        (pa.int32(), [1, 2], _CODE),
        (pa.decimal128(5, 2), [decimal.Decimal("1.25"), decimal.Decimal("2.50")], _CODE),
        (pa.string(), ["a", None], None),
    ],
    ids=["int32", "decimal", "string"],
)
def test_the_chunked_routes_give_the_same_type_or_the_same_code(
    typ: pa.DataType, values: list[Any], code: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    table = pa.table({"s": pa.array(values, typ), "p": pa.array(["x", "y"])})
    routes = _routes(table, "p == 'zzz'", monkeypatch)
    verdicts = {v for v in routes.values()}
    assert len(verdicts) == 1, routes
    got_type, got_code = verdicts.pop()
    if code is None:
        assert got_type == pa.string()
    else:
        assert got_code in _CODES


@pytest.mark.parametrize("gate", GATES)
def test_a_null_source_under_an_int_label_gives_null_int64_on_every_gate(
    tmp_path: Path, gate: str
) -> None:
    # The pinned cell of the gated write: a retained null beside a null draw keeps the label type.
    out = _run(tmp_path, pa.null(), [None, None], [7], GATES[gate]).column("c")
    assert out.type == pa.int64()
    assert out.to_pylist() == [None, None]
