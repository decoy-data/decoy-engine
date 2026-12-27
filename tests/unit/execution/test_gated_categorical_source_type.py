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
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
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


def _singleton(name: str) -> dict[str, Any]:
    """The chunked-entry categorical column with the one label `X`, so every selected row is `X`."""
    from tests.native._chunked_entry_support import categorical

    return {**categorical(name), "provider_config": {"categories": ["X"]}}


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
    # One type from the schema alone: the label type, for every source width and every gate.
    assert out.type == category_output_type(labels)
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
    assert wide.column("c").type == narrow.column("c").type == pa.string()
    assert wide.column("c").to_pylist() == narrow.column("c").to_pylist()
    assert wide.column("c").equals(narrow.column("c"))


@NEEDS_COMPANION
def test_large_string_is_admitted_chunked_and_matches_the_string_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.native._c8_i_support import run_oracle_leg
    from tests.native._chunked_entry_support import make_config, passthrough

    config = make_config([{**_singleton("s"), "when": "p == 'x'"}, passthrough("p")])
    outs = {}
    for name, typ in (("string", pa.string()), ("large_string", pa.large_string())):
        table = pa.table({"s": pa.array(["a", "b"], typ), "p": pa.array(["x", "y"])})
        result, _ = run_oracle_leg(config, [table.slice(0, 1), table.slice(1)], monkeypatch)
        assert {t.schema.field("s").type for t in result} == {pa.string()}
        outs[name] = pa.concat_tables(result).column("s").to_pylist()
    assert outs["large_string"] == outs["string"] == ["X", "b"]


@NEEDS_COMPANION
@pytest.mark.parametrize("below_gate", [True, False], ids=["oracle_below", "oracle"])
def test_large_string_gate_matching_part_then_all_of_the_chunks_keeps_one_schema(
    monkeypatch: pytest.MonkeyPatch, below_gate: bool
) -> None:
    from tests.native._c8_i_support import run_oracle_leg
    from tests.native._chunked_entry_support import make_config, passthrough

    config = make_config([{**_singleton("s"), "when": "p == 'x'"}, passthrough("p")])
    # Chunk 1: the gate matches one of two rows. Chunk 2: it matches every row.
    table = pa.table(
        {
            "s": pa.array(["a", "b", "c", "d"], pa.large_string()),
            "p": pa.array(["x", "y", "x", "x"]),
        }
    )
    result, _ = run_oracle_leg(
        config, [table.slice(0, 2), table.slice(2)], monkeypatch, below_gate=below_gate
    )
    assert {t.schema.field("s").type for t in result} == {pa.string()}
    assert pa.concat_tables(result).column("s").to_pylist() == ["X", "b", "X", "X"]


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


# ---------------------------------------------------------------------------
# Output width (ENGINE-REPIN--GATED-LARGE-STRING): a gated text categorical emits `string`
# whatever the gate matched, the pandas storage, the route or the chunk boundaries.
# ---------------------------------------------------------------------------

_EXPECTED = {
    "g > 100": ["picked", "kept"],  # zero match
    "g == 1": ["X", "kept"],  # partial
    "g >= 0": ["X", "X"],  # all
}
_STORAGES: dict[str, Any] = {
    "arrow_large": lambda v: pd.array(v, dtype=pd.ArrowDtype(pa.large_string())),
    "string_pyarrow": lambda v: pd.array(v, dtype=pd.StringDtype(storage="pyarrow")),
    "arrow_string": lambda v: pd.array(v, dtype=pd.ArrowDtype(pa.string())),
    "string_python": lambda v: pd.array(v, dtype=pd.StringDtype(storage="python")),
    "object": lambda v: pd.array(v, dtype=object),
}
_WIDE_STORAGES = {"arrow_large", "string_pyarrow"}


def _gate_frame(values: list[Any], storage: str) -> pd.DataFrame:
    return pd.DataFrame(
        {"c": _STORAGES[storage](values), "g": list(range(1, len(values) + 1))},
    )


def _gate(df: pd.DataFrame, when: str, labels: list[str] | None = None) -> pd.DataFrame:
    from decoy_engine.execution._strategies._categorical import CategoricalStrategyHandler
    from decoy_engine.execution._when_gate import run_with_when_gate
    from tests.unit.execution.test_categorical_seeded_nondet import _Ctx, _seed

    plan = _seed({"categories": labels or ["X"]}, deterministic=True, when=when)
    out, _ = run_with_when_gate(
        CategoricalStrategyHandler(),
        df,
        "c",
        plan,
        _Ctx(mask_root=THROWAWAY_KEY_PROVIDER.mask_key()),
    )
    return out


def _arrow_of(series: pd.Series) -> Any:
    return pa.Array.from_pandas(series)


@pytest.mark.parametrize("when", list(_EXPECTED), ids=["zero", "partial", "all"])
@pytest.mark.parametrize("storage", list(_STORAGES))
def test_the_gate_gives_one_string_field_over_every_pandas_text_storage(
    storage: str, when: str
) -> None:
    df = _gate_frame(["picked", "kept"], storage)
    if storage in _WIDE_STORAGES:
        assert _arrow_of(df["c"]).type == pa.large_string()
    out = _gate(df, when)
    got = _arrow_of(out["c"])
    assert got.type == pa.string()
    assert got.to_pylist() == _EXPECTED[when]
    assert list(out.index) == [0, 1]


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        ("g > 100", ["picked", None, "kept"]),
        ("g == 3", ["picked", None, "X"]),
        ("g >= 0", ["X", None, "X"]),
    ],
    ids=["zero", "partial", "all"],
)
def test_the_gate_keeps_the_frame_index_and_typed_nulls(when: str, expected: list[Any]) -> None:
    df = _gate_frame(["picked", None, "kept"], "string_pyarrow")
    df.index = pd.Index([10, 20, 30])
    out = _gate(df, when)
    assert list(out.index) == [10, 20, 30]
    assert _arrow_of(out["c"]).type == pa.string()
    assert _arrow_of(out["c"]).to_pylist() == expected


@pytest.mark.parametrize("when", list(_EXPECTED), ids=["zero", "partial", "all"])
def test_a_pandas_origin_arrow_table_gives_string_on_every_gate(tmp_path: Path, when: str) -> None:
    # A plain Arrow fixture hides the defect: a pandas-origin table carries `large_string`
    # and pandas metadata, and the option must be scoped over construction and the run.
    with pd.option_context("mode.string_storage", "pyarrow"):
        frame = pd.DataFrame(
            {"c": pd.array(["picked", "kept"], dtype="string[pyarrow]"), "g": [1, 2]}
        )
        source = pa.Table.from_pandas(frame, preserve_index=False)
        assert source.field("c").type == pa.large_string()
        assert source.schema.pandas_metadata is not None
        cols = [_col(["X"], when), {"name": "g", "strategy": "passthrough"}]
        out = _run_two(tmp_path, source, cols)
    assert out.field("c").type == pa.string()
    assert out.column("c").to_pylist() == _EXPECTED[when]


@NEEDS_COMPANION
@pytest.mark.parametrize(
    "when", ["p == 'zzz'", "p == 'x'", "p != 'zzz'"], ids=["zero", "partial", "all"]
)
@pytest.mark.parametrize("typ", [pa.string(), pa.large_string()], ids=["string", "large_string"])
def test_the_whole_frame_and_the_chunked_oracle_agree_on_rows_and_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: str, typ: pa.DataType
) -> None:
    from tests.native._c8_i_support import run_oracle_leg
    from tests.native._chunked_entry_support import make_config, passthrough
    from tests.native.test_chunked_entry_values_schema import _full_frame

    config = make_config([{**_singleton("s"), "when": when}, passthrough("p")])
    table = pa.table({"s": pa.array(["a", "b"], typ), "p": pa.array(["x", "y"])})
    result, _ = run_oracle_leg(config, [table.slice(0, 1), table.slice(1)], monkeypatch)
    whole = _full_frame(config, table, tmp_path)
    expected = {"p == 'zzz'": ["a", "b"], "p == 'x'": ["X", "b"], "p != 'zzz'": ["X", "X"]}[when]
    assert {t.schema.field("s").type for t in result} == {pa.string()}
    merged = pa.concat_tables(result)
    assert merged.column("s").to_pylist() == whole.column("s").to_pylist() == expected
    assert [(f.name, f.type) for f in merged.schema] == [(f.name, f.type) for f in whole.schema]


@NEEDS_COMPANION
@pytest.mark.parametrize(
    "when", ["p == 'zzz'", "p == 'x'", "p != 'zzz'"], ids=["zero", "partial", "all"]
)
def test_a_narrow_string_control_runs_native_and_matches_the_oracle(
    monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    from tests.native._c8_i_support import run_native, run_oracle_leg
    from tests.native._chunked_entry_support import make_config, passthrough

    config = make_config([{**_singleton("s"), "when": when}, passthrough("p")])
    table = pa.table({"s": pa.array(["a", "b"], pa.string()), "p": pa.array(["x", "y"])})
    chunks = [table.slice(0, 1), table.slice(1)]
    native, evidence = run_native(config, chunks)
    oracle, _ = run_oracle_leg(config, chunks, monkeypatch)
    assert evidence.native_admitted is True, evidence
    assert {t.schema.field("s").type for t in native} == {pa.string()}
    assert pa.concat_tables(native).to_pylist() == pa.concat_tables(oracle).to_pylist()


# --- The width guard: the one offset limit, lowered so a few bytes stand for 2 GiB. ---


@pytest.fixture
def four_byte_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy_engine import _arrow_types

    monkeypatch.setattr(_arrow_types, "_OFFSET_LIMIT", 4)


def _span(chunk: pa.Array) -> int:
    from decoy_engine._arrow_types import _span_bytes

    return _span_bytes(chunk)


def _legal_string_chunks(column: Any) -> list[Any]:
    chunks = column.chunks if isinstance(column, pa.ChunkedArray) else [column]
    assert all(c.type == pa.string() for c in chunks)
    assert all(_span(c) <= 4 for c in chunks)
    return list(chunks)


WIDE_VALUES = ["éé", None, "abcd"]  # 4 + 0 + 4 bytes: over the limit as one array, each row legal
FIVE = "abcde"  # one value over the limit by itself


@pytest.mark.parametrize("storage", ["arrow_large", "string_pyarrow", "object"])
def test_the_gate_splits_wide_output_into_legal_string_chunks(
    four_byte_limit: None, storage: str
) -> None:
    df = _gate_frame(WIDE_VALUES, storage)
    out = _gate(df, "g > 100")
    column = _arrow_of(out["c"])
    assert column.type == pa.string()
    assert column.to_pylist() == WIDE_VALUES
    chunks = _legal_string_chunks(column)
    assert len(chunks) >= 2


def _refusal_is_value_free(exc: Any) -> None:
    assert exc.value.code == "chunked_schema_mismatch"
    assert FIVE not in str(exc.value)
    assert exc.value.__cause__ is None
    assert exc.value.__context__ is None


@pytest.mark.parametrize("storage", ["arrow_large", "string_pyarrow"])
@pytest.mark.parametrize("when", ["g > 100", "g == 2"], ids=["zero", "partial_keeps_it"])
def test_a_retained_value_over_the_limit_is_refused_value_free(
    four_byte_limit: None, storage: str, when: str
) -> None:
    df = _gate_frame([FIVE, "kept"], storage)
    with pytest.raises(ExecutionError) as exc:
        _gate(df, when)
    _refusal_is_value_free(exc)


def test_replacing_the_over_limit_row_is_no_reason_to_refuse(four_byte_limit: None) -> None:
    out = _gate(_gate_frame([FIVE, "kept"], "arrow_large"), "g == 1")
    column = _arrow_of(out["c"])
    assert column.to_pylist() == ["X", "kept"]
    _legal_string_chunks(column)


def _rule_for(first: pa.Table) -> Any:
    from decoy_engine.execution.native._chunked_schema_rule import build_schema_rule
    from decoy_engine.providers_v2 import get_default_registry
    from tests.native._chunked_entry_support import TABLE, make_config, passthrough

    config = make_config([{**_singleton("s"), "when": "p == 'x'"}, passthrough("p")])
    return build_schema_rule(config, table=TABLE, first=first, registry=get_default_registry())


def _chunk(values: list[Any], typ: pa.DataType | None = None) -> pa.Table:
    typ = typ or pa.large_string()
    return pa.table({"s": pa.array(values, typ), "p": pa.array(["x"] * len(values), pa.string())})


@pytest.mark.parametrize("typ", [pa.string(), pa.large_string(), pa.null()])
def test_the_chunk_rule_pins_every_admitted_source_width(typ: pa.DataType) -> None:
    from decoy_engine.execution.native._chunked_schema_rule import (
        gated_text_categorical_pinned_columns,
    )

    first = pa.table(
        {
            "s": pa.nulls(2) if typ == pa.null() else pa.array(["a", "b"], typ),
            "p": pa.array(["x", "y"]),
        }
    )
    rule = _rule_for(first)
    assert "s" in rule.string_columns
    configured = {"s": {**_singleton("s"), "when": "p == 'x'"}}
    assert gated_text_categorical_pinned_columns(configured, first.schema) == {"s"}


def test_the_chunk_rule_pins_nothing_it_should_not() -> None:
    from decoy_engine.execution.native._chunked_schema_rule import (
        gated_text_categorical_pinned_columns,
    )

    gated = {**_singleton("s"), "when": "p == 'x'"}
    ungated = _singleton("s")
    numeric = {**gated, "provider_config": {"categories": [7]}}
    large = pa.schema([("s", pa.large_string())])
    assert gated_text_categorical_pinned_columns({"s": ungated}, large) == frozenset()
    assert gated_text_categorical_pinned_columns({"s": numeric}, large) == frozenset()
    assert (
        gated_text_categorical_pinned_columns({"s": gated}, pa.schema([("s", pa.int64())]))
        == frozenset()
    )


def test_the_chunk_rule_splits_wide_output_and_keeps_every_value(four_byte_limit: None) -> None:
    from decoy_engine.execution.native._chunked_schema_rule import normalize_chunk

    produced = _chunk(WIDE_VALUES)
    rule = _rule_for(produced)
    out = normalize_chunk(rule, produced, produced, table="t", chunk_index=0)
    assert out.schema.field("s").type == pa.string()
    assert out.column("s").to_pylist() == WIDE_VALUES
    assert len(_legal_string_chunks(out.column("s"))) >= 2


def test_the_chunk_rule_refuses_a_value_over_the_limit_and_names_no_value(
    four_byte_limit: None,
) -> None:
    from decoy_engine.execution.native._chunked_schema_rule import normalize_chunk

    first = _chunk(["ab", "cd"])
    rule = _rule_for(first)
    ok = normalize_chunk(rule, first, first, table="t", chunk_index=0)
    assert ok.column("s").to_pylist() == ["ab", "cd"]
    later = _chunk([FIVE, "x"])
    with pytest.raises(ExecutionError) as exc:
        normalize_chunk(rule, later, later, table="t", chunk_index=1)
    _refusal_is_value_free(exc)


def test_the_chunk_rule_does_not_refuse_a_short_label_over_a_large_source(
    four_byte_limit: None,
) -> None:
    from decoy_engine.execution.native._chunked_schema_rule import normalize_chunk

    source = _chunk([FIVE, "kept"])
    produced = _chunk(["X", "kept"])
    rule = _rule_for(source)
    out = normalize_chunk(rule, produced, source, table="t", chunk_index=0)
    assert out.column("s").to_pylist() == ["X", "kept"]


def test_the_chunk_rule_gives_an_empty_or_all_null_chunk_the_string_field(
    four_byte_limit: None,
) -> None:
    from decoy_engine.execution.native._chunked_schema_rule import normalize_chunk

    first = _chunk(["a"])
    rule = _rule_for(first)
    for produced in (_chunk([]), _chunk([None, None]), _chunk([None], pa.null())):
        out = normalize_chunk(rule, produced, produced, table="t", chunk_index=0)
        assert out.schema.field("s").type == pa.string()
        assert out.column("s").to_pylist() == produced.column("s").to_pylist()


# --- Selected labels: a narrow source does not bound the size of the labels it selects. ---


def _masked(
    labels: tuple[str, ...], source: list[str], mask: list[bool], *, positional: bool
) -> Any:
    from decoy_engine.execution.native._categorical_prepared import PreparedCategorical
    from decoy_engine.execution.native._operator_params import CategoricalParams
    from decoy_engine.execution.native._operator_step import run_kernel_step_masked
    from tests.native._r1b_support import MASK_KEY, real_kernels

    return run_kernel_step_masked(
        CategoricalParams(PreparedCategorical(labels, None, positional=positional), "ns"),
        pa.array(source, pa.string()),
        pa.array(mask),
        mask_key=MASK_KEY,
        native_threads=1,
        index_kernel=real_kernels()[0],
        row_offset=3,
        table="t",
        column="c",
    )


@NEEDS_COMPANION
@pytest.mark.parametrize("positional", [False, True], ids=["keyed", "positional"])
def test_native_selected_labels_span_legal_pieces_when_all_rows_are_selected(
    four_byte_limit: None, positional: bool
) -> None:
    result = _masked(("abcd",), ["a", "b", "c"], [True, True, True], positional=positional)
    assert result.out.to_pylist() == ["abcd"] * 3
    assert len(_legal_string_chunks(result.out)) == 3


@NEEDS_COMPANION
@pytest.mark.parametrize("positional", [False, True], ids=["keyed", "positional"])
def test_native_selected_labels_scatter_into_legal_pieces(
    four_byte_limit: None, positional: bool
) -> None:
    result = _masked(("abcd",), ["a", "b", "c"], [True, False, True], positional=positional)
    assert result.out.to_pylist() == ["abcd", "b", "abcd"]
    _legal_string_chunks(result.out)


@NEEDS_COMPANION
@pytest.mark.parametrize("positional", [False, True], ids=["keyed", "positional"])
def test_native_selected_label_over_the_limit_is_refused_like_a_retained_value(
    four_byte_limit: None, positional: bool
) -> None:
    with pytest.raises(ExecutionError) as exc:
        _masked((FIVE,), ["a", "b"], [True, False], positional=positional)
    _refusal_is_value_free(exc)


@NEEDS_COMPANION
@pytest.mark.parametrize("positional", [False, True], ids=["keyed", "positional"])
def test_native_zero_match_never_builds_an_unused_oversized_label(
    four_byte_limit: None, positional: bool
) -> None:
    result = _masked((FIVE,), ["a", "b"], [False, False], positional=positional)
    assert result.out.to_pylist() == ["a", "b"]


@NEEDS_COMPANION
def test_native_selected_labels_reach_every_chunk_of_a_chunked_source(
    four_byte_limit: None,
) -> None:
    from decoy_engine.execution.native._categorical_prepared import PreparedCategorical
    from decoy_engine.execution.native._operator_params import CategoricalParams
    from decoy_engine.execution.native._operator_step import run_kernel_step_masked
    from tests.native._r1b_support import MASK_KEY, real_kernels

    source = pa.chunked_array([pa.array(["a", "b"]), pa.array(["c", "d"])], pa.string())
    result = run_kernel_step_masked(
        CategoricalParams(PreparedCategorical(("abcd",), None), "ns"),
        source,
        pa.array([True, False, False, True]),
        mask_key=MASK_KEY,
        native_threads=1,
        index_kernel=real_kernels()[0],
    )
    assert result.out.to_pylist() == ["abcd", "b", "c", "abcd"]
    _legal_string_chunks(result.out)


@NEEDS_COMPANION
@pytest.mark.parametrize("when", ["g == 1", "g >= 0"], ids=["partial", "all"])
def test_the_whole_frame_adapter_keeps_four_byte_labels_whole(
    tmp_path: Path, four_byte_limit: None, when: str
) -> None:
    out = _run(tmp_path, pa.string(), ["a", "b"], ["abcd"], when).column("c")
    assert out.to_pylist() == {"g == 1": ["abcd", "b"], "g >= 0": ["abcd", "abcd"]}[when]
    _legal_string_chunks(out)


@NEEDS_COMPANION
def test_the_whole_frame_adapter_refuses_a_selected_label_over_the_limit(
    tmp_path: Path, four_byte_limit: None
) -> None:
    with pytest.raises(ExecutionError) as exc:
        _run(tmp_path, pa.string(), ["a", "b"], [FIVE], "g == 1")
    _refusal_is_value_free(exc)
    # An unmatched gate never builds the label.
    out = _run(tmp_path, pa.string(), ["a", "b"], [FIVE], "g > 100").column("c")
    assert out.to_pylist() == ["a", "b"]
