"""`when:` gate positions and the earlier-writer rule for nullable-int Faker columns."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._strategies import _composite as _composite_handler
from decoy_engine.generation.composite import frame_members
from decoy_engine.relationships._namespace import NamespaceBinding, NamespaceRegistry
from tests._declared_schema import UNDECLARED_ON_PURPOSE
from tests._refusal_text import assert_summary_text
from tests.unit.execution import _c5c_a_support as sup
from tests.unit.execution.when import _write_support as ws

pytestmark = pytest.mark.filterwarnings("ignore")

_INT = sup.int_registry()


def _plan(when: str | None, provider: str = "address_zip") -> Any:
    return sup.plan_of(
        {
            "n": sup.faker_seed(provider=provider, when=when),
            "f": sup.seed_of("passthrough"),
        }
    )


def _expected_map(
    values: list[int | None], *, registry: Any, provider: str = "address_zip"
) -> dict[int, Any]:
    keys = sorted({v for v in values if v is not None})
    clean = sup.run(
        _plan(None, provider),
        pa.table({"n": pa.array(keys, type=pa.int64()), "f": pa.array([0] * len(keys))}),
        registry=registry,
    )
    return dict(zip(keys, sup.column(clean), strict=True))


_VALUES: list[int | None] = [3, None, 5, 2**53 + 1, None, 7, 5]


def _table_with_exact_ints(
    flags: list[Any], values: list[int | None] = _VALUES, index: Any = None
) -> pa.Table:
    """int64 with nulls in Arrow; an optional non-default index rides in the metadata."""
    df = pd.DataFrame({"f": flags})
    if index is not None:
        df.index = index
    table = pa.Table.from_pandas(df, preserve_index=index is not None)
    return table.append_column("n", pa.array(values, type=pa.int64()))


def _check_numeric(
    flags: list[int], *, index: Any = None, row_offset: int = 0, registry: Any = _INT
) -> None:
    table = _table_with_exact_ints(flags, index=index)
    out = sup.column(sup.run(_plan("f == 1"), table, registry=registry, row_offset=row_offset))
    expected = _expected_map(_VALUES, registry=registry)
    for i, (src, flag, got) in enumerate(zip(_VALUES, flags, out, strict=True)):
        if src is None:
            assert got is None or pd.isna(got), i
        elif flag == 1:
            assert got == expected[src], i
        else:
            assert got == src and isinstance(got, int), i


@pytest.mark.parametrize(
    "flags",
    [[1, 0, 1, 0, 0, 1, 0], [1, 1, 1, 1, 1, 1, 1], [0, 1, 0, 1, 1, 0, 1]],
    ids=["some", "all", "nulls_and_big_selected"],
)
def test_numeric_output_under_a_gate_maps_selected_rows_only(flags: list[int]) -> None:
    _check_numeric(flags)


def test_non_default_index_is_positional() -> None:
    _check_numeric([1, 0, 1, 0, 1, 1, 0], index=pd.Index(list("gfedcba")))


def test_integer_index_that_is_not_a_range() -> None:
    _check_numeric([0, 1, 1, 0, 0, 1, 1], index=pd.Index([50, 40, 30, 20, 10, 5, 1]))


def test_duplicate_index_is_positional() -> None:
    _check_numeric([1, 0, 1, 0, 0, 1, 0], index=pd.Index([0, 0, 1, 1, 2, 2, 2]))


def test_nonzero_chunk_offset_does_not_shift_positions() -> None:
    _check_numeric([1, 0, 1, 0, 0, 1, 0], row_offset=1_000_000)


def test_nullable_boolean_predicate_with_na_selects_like_loc() -> None:
    # `flag == 1` over a pandas nullable Int64 yields <NA> for the null flag rows.
    flags = pd.array([1, None, 1, 0, None, 1, 0], dtype="Int64")
    df = pd.DataFrame({"f": flags})
    table = pa.Table.from_pandas(df, preserve_index=False).append_column(
        "n", pa.array(_VALUES, type=pa.int64())
    )
    out = sup.column(sup.run(_plan("f == 1"), table, registry=_INT))
    expected = _expected_map(_VALUES, registry=_INT)
    selected = [0, 2, 5]
    for i, (src, got) in enumerate(zip(_VALUES, out, strict=True)):
        if src is None:
            assert got is None or pd.isna(got)
        elif i in selected:
            assert got == expected[src]
        else:
            assert got == src and isinstance(got, int)


# 3b. String output ----------------------------------------------------------------


def test_string_output_partial_gate_keeps_the_mixed_type_rejection() -> None:
    table = _table_with_exact_ints([1, 0, 1, 0, 0, 1, 0])
    with pytest.raises(ExecutionError) as exc:
        sup.run(_plan("f == 1", "person_email"), table)
    assert exc.value.code == "gated_string_output_on_numeric_unsupported"


def test_string_output_gate_selecting_every_non_null_value_succeeds() -> None:
    flags = [1, 0, 1, 1, 0, 1, 1]  # the null rows (1 and 4) are the excluded ones
    out = sup.column(sup.run(_plan("f == 1", "person_email"), _table_with_exact_ints(flags)))
    assert out[1] is None and out[4] is None
    assert all(isinstance(out[i], str) for i in (0, 2, 3, 5, 6))
    clean = _expected_map(_VALUES, registry=sup.REG, provider="person_email")
    assert [out[i] for i in (0, 2, 3, 5, 6)] == [clean[_VALUES[i]] for i in (0, 2, 3, 5, 6)]


def test_string_output_all_rows_gate_succeeds() -> None:
    out = sup.column(
        sup.run(_plan("f == 1", "person_email"), _table_with_exact_ints([1] * len(_VALUES)))
    )
    assert out[1] is None and isinstance(out[0], str)


def test_zero_row_gate_never_runs_faker() -> None:
    out = sup.column(
        sup.run(_plan("f == 99", "person_email"), _table_with_exact_ints([1] * len(_VALUES)))
    )
    assert out[0] == 3.0 and out[1] is None


# 3c. Unrelated strategy under an NA predicate -------------------------------------


def test_redact_under_a_nullable_boolean_na_predicate_succeeds() -> None:
    flags = pd.array([1, None, 1, 0], dtype="Int64")
    table = pa.Table.from_pandas(
        pd.DataFrame({"f": flags, "s": ["a", "b", "c", "d"]}), preserve_index=False
    )
    plan = sup.plan_of({"s": sup.seed_of("redact", when="f == 1"), "f": sup.seed_of("passthrough")})
    out = sup.run(plan, table).outputs["t"].column("s").to_pylist()
    assert out[0] != "a" and out[2] != "c"
    assert out[1] == "b" and out[3] == "d"


# 5. Earlier writer ----------------------------------------------------------------


def _composite(columns: tuple[str, ...], bundle: list[dict[str, str]]) -> Any:
    return sup.ColumnSeed(
        namespace=None,
        strategy="composite",
        provider="composite_custom",
        backend_type="composite",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=False,
        provider_config=(("bundle", bundle),),
        coherent_with=columns,
    )


def _composite_ns(columns: tuple[str, ...]) -> NamespaceRegistry:
    return NamespaceRegistry(
        bindings=(NamespaceBinding(namespace="comp_ns", declared_by=(("t", columns),)),)
    )


def composite_before_faker_job(n_values: list[int | None]) -> Any:
    """Composite ("a","n") sorts before the scalar ("n",): Faker reads the composite's strings."""
    plan = sup.plan_of(
        {
            "a": _composite(
                ("n",),
                [
                    {"column": "a", "provider": "person_first_name"},
                    {"column": "n", "provider": "person_last_name"},
                ],
            ),
            "n": sup.faker_seed(provider="person_last_name"),
        }
    )
    table = pa.table(
        {"a": pa.array(["x"] * len(n_values)), "n": pa.array(n_values, type=pa.int64())}
    )
    return sup.run(plan, table, namespaces=_composite_ns(("a", "n")))


def faker_before_composite_job(n_values: list[int | None]) -> Any:
    """Scalar ("n",) sorts before the composite ("n","z"), which overwrites n afterwards."""
    plan = sup.plan_of(
        {
            "z": _composite(
                ("n",),
                [
                    {"column": "n", "provider": "person_last_name"},
                    {"column": "z", "provider": "person_first_name"},
                ],
            ),
            "n": sup.faker_seed(provider="person_last_name"),
        }
    )
    table = pa.table(
        {"z": pa.array(["x"] * len(n_values)), "n": pa.array(n_values, type=pa.int64())}
    )
    return sup.run(plan, table, namespaces=_composite_ns(("n", "z")))


def test_a_column_written_by_an_earlier_composite_is_not_keyed_from_the_source_ints() -> None:
    values: list[int | None] = [1, None, 3]
    got = sup.column(composite_before_faker_job(values))
    exact_keyed = sup.column(
        sup.run(
            sup.plan_of({"n": sup.faker_seed(provider="person_last_name")}),
            pa.table({"n": pa.array(values, type=pa.int64())}),
        )
    )
    assert got != exact_keyed
    # The group keys on its whole tuple: a populated row is a name, the null member stays null.
    assert isinstance(got[0], str) and isinstance(got[2], str)
    assert got[1] is None


def test_a_node_that_runs_before_the_composite_is_exact_and_the_composite_wins() -> None:
    """The group keys on the whole tuple, so a null row differs; the rows that agree must not."""
    nullable = faker_before_composite_job([1, None, 3])
    clean = faker_before_composite_job([1, 2, 3])
    for column in ("n", "z"):
        got, want = sup.column(nullable, column), sup.column(clean, column)
        assert [got[0], got[2]] == [want[0], want[2]]
    assert sup.column(nullable)[1] is None
    assert sup.column(nullable, "z")[1] is not None  # the populated peer survives the null member


def _frames_entering_the_composite(writer: Any, values: list[int | None]) -> list[bytes | None]:
    """The framed keys the composite generator receives when `writer` runs on `n` before it."""
    with (
        patch.object(sup, "faker_seed", return_value=writer),
        patch.object(_composite_handler, "frame_members", wraps=frame_members) as seen,
    ):
        faker_before_composite_job(values)
    (members,) = seen.call_args.args
    return frame_members(members)


def test_a_writer_that_sets_equal_values_gives_equal_tuples_the_same_key() -> None:
    """A source never matches the frame through float64: ids 2**53 and 2**53+1 collapse there.

    The writer is an exact integer formula: a one-value faker range is refused as having no
    alternative, so it can no longer stand in for a constant writer."""
    big = 2**53
    writer = sup.seed_of("formula", formula=str(big))
    frames = _frames_entering_the_composite(writer, [big, big + 1, None])
    assert frames[0] == frames[1]


def test_a_redaction_to_the_projected_float_gives_equal_tuples_the_same_key() -> None:
    """The redacted float equals the legacy projection of 2**53; it is still the handler's write,
    so the source ids 2**53 and 2**53+1 are never restored under it."""
    big = 2**53
    writer = sup.seed_of("redact", redact_with=float(big))
    frames = _frames_entering_the_composite(writer, [big, big + 1, None])
    assert frames[0] is not None and frames[0] == frames[1]
    assert frames[2] != frames[0]


def test_a_gate_that_selects_no_row_keeps_the_exact_source_ints() -> None:
    big = 2**53
    gated = sup.faker_seed(provider="person_last_name", when="n < 0")
    frames = _frames_entering_the_composite(gated, [big, big + 1, None])
    assert frames[0] != frames[1]


def test_float_source_under_an_earlier_writer_keys_by_value() -> None:
    """Floats run under the value-keyed default, an earlier writer on another column or not."""
    table = pa.table(
        {
            "a": pa.array(["x", "y", "z"]),
            "n": pa.array([1.5, None, 1.5], type=pa.float64()),
        }
    )
    plan = sup.plan_of({"a": sup.seed_of("passthrough"), "n": sup.faker_seed()})
    out = sup.column(sup.run(plan, table))
    assert out[0] == out[2]
    assert out[1] is None


# 6. Exact-int redesign: the frame holds the exact integers ---------------------------------

_BIG = 2**53
_RD_VALUES: list[int | None] = [_BIG, _BIG + 1, 7, None]
_RD_FLAGS = [0, 0, 1, 0]


def _rd_table(values: list[int | None], flags: list[int] | None = None) -> pa.Table:
    return pa.table(
        {
            "f": pa.array(_RD_FLAGS if flags is None else flags),
            "z": pa.array(["x"] * len(values)),
            "n": pa.array(values, type=pa.int64()),
        }
    )


def _rd_run(writer: Any, table: pa.Table) -> tuple[Any, list[list[pd.Series]]]:
    """Run writer(n) then the composite (n, z), which writes only its peer z.

    Returns the result and a copy of the members the composite received, taken at call time."""
    seen: list[list[pd.Series]] = []

    def spy(members: Any) -> Any:
        seen.append([m.copy() for m in members])
        return frame_members(members)

    plan = sup.plan_of(
        {
            "f": sup.seed_of("passthrough"),
            "n": writer,
            "z": _composite(("n",), [{"column": "z", "provider": "person_first_name"}]),
        }
    )
    with patch.object(_composite_handler, "frame_members", spy):
        result = sup.run(plan, table, namespaces=_composite_ns(("n", "z")))
    return result, seen


def _rd_frames(members: list[pd.Series]) -> list[bytes | None]:
    return frame_members(members)


def _rd_control(values: list[int | None]) -> list[bytes | None]:
    """The keys the composite builds when n arrives untouched, null-free or not."""
    _, seen = _rd_run(sup.seed_of("passthrough"), _rd_table(values))
    return _rd_frames(seen[0])


@pytest.mark.parametrize(
    ("writer", "delivered"),
    [
        (sup.seed_of("passthrough"), _RD_VALUES),
        # A zero-match gate keeps the exact int64 column (GATED-TYPE-LEAK).
        (sup.seed_of("redact", when="f == 9", redact_with=10), _RD_VALUES),
    ],
    ids=["passthrough", "zero_match_gate"],
)
def test_exact_redesign_untouched_n_keys_exactly(writer: Any, delivered: list[Any]) -> None:
    result, seen = _rd_run(writer, _rd_table(_RD_VALUES))
    frames = _rd_frames(seen[0])
    control = _rd_control([_BIG, _BIG + 1, 7, 99])
    assert frames[:3] == control[:3]
    assert frames[0] != frames[1]
    assert frames[3] != control[3]  # the null member keys on its own marker
    assert result.outputs["t"].column("n").to_pylist() == delivered
    assert result.outputs["t"].column("n").type == pa.int64()


def test_exact_redesign_partial_write_keeps_untouched_keys_and_delivers_int64() -> None:
    writer = sup.seed_of("redact", when="f == 1", redact_with=10)
    result, seen = _rd_run(writer, _rd_table(_RD_VALUES))
    frames = _rd_frames(seen[0])
    control = _rd_control([_BIG, _BIG + 1, 10, 99])
    assert frames[:3] == control[:3]
    assert frames[3] != control[3]
    delivered = result.outputs["t"].column("n")
    assert delivered.to_pylist() == [_BIG, _BIG + 1, 10, None]
    assert delivered.type == pa.int64()


@pytest.mark.parametrize(("write", "kind"), [(-1, int)], ids=["negative"])
def test_exact_redesign_partial_write_preserves_the_scalar_kind(write: Any, kind: type) -> None:
    writer = sup.seed_of("redact", when="f == 1", redact_with=write)
    _, seen = _rd_run(writer, _rd_table(_RD_VALUES))
    n = next(m for m in seen[0] if m.name == "n")
    cells = n.tolist()
    assert type(cells[2]) is kind
    assert cells[0] == _BIG and cells[1] == _BIG + 1 and type(cells[0]) is int
    assert pd.isna(cells[3])


def _assert_kind_refusal(exc: ExecutionError, strategy: str, produced: str) -> None:
    """The coded gated refusal: the registered summary, with no name and no value."""
    assert exc.code == "gated_string_output_on_numeric_unsupported"
    # The text is the registered summary only; `strategy` and `produced` select the case.
    assert_summary_text(exc)
    text = str(exc)
    assert str(_BIG) not in text and str(_BIG + 1) not in text


@pytest.mark.parametrize(
    ("write", "produced"), [(True, "bool"), (0.5, "float")], ids=["bool", "fraction"]
)
def test_exact_redesign_kind_change_beside_exact_integers_is_refused(
    write: Any, produced: str
) -> None:
    """A bool or a fraction cannot sit beside the retained exact integers (GATED-TYPE-LEAK)."""
    writer = sup.seed_of("redact", when="f == 1", redact_with=write)
    with pytest.raises(ExecutionError) as exc:
        _rd_run(writer, _rd_table(_RD_VALUES))
    _assert_kind_refusal(exc.value, "redact", produced)
    assert str(write) not in str(exc.value)


def test_exact_redesign_whole_float_write_keeps_the_exact_int64() -> None:
    writer = sup.seed_of("redact", when="f == 1", redact_with=10.0)
    result, seen = _rd_run(writer, _rd_table(_RD_VALUES))
    frames = _rd_frames(seen[0])
    assert frames[:3] == _rd_control([_BIG, _BIG + 1, 10, 99])[:3]
    delivered = result.outputs["t"].column("n")
    assert delivered.type == pa.int64()
    assert delivered.to_pylist() == [_BIG, _BIG + 1, 10, None]


def test_exact_redesign_gated_redact_writes_the_new_large_value_and_the_null() -> None:
    big = 2**53 + 1
    writer = sup.seed_of("redact", when="f == 1", redact_with=big)
    flags = [1, 0, 1, 0]
    _, seen = _rd_run(writer, _rd_table([7, 8, None, 9], flags))
    cells = next(m for m in seen[0] if m.name == "n").tolist()
    assert cells[0] == big and cells[1] == 8 and pd.isna(cells[2]) and cells[3] == 9


# 7. Exact-int redesign: readers that are not keyed keep the legacy float view ----------------


def _rd_formula_run(values: list[Any], arrow_type: pa.DataType) -> list[Any]:
    """formula str(value) on n, then a composite (n, z) that writes only z."""
    plan = sup.plan_of(
        {
            "n": sup.seed_of("formula", formula="str(value)"),
            "z": _composite(("n",), [{"column": "z", "provider": "person_first_name"}]),
        }
    )
    table = pa.table({"z": pa.array(["x"] * len(values)), "n": pa.array(values, type=arrow_type)})
    result = sup.run(plan, table, namespaces=_composite_ns(("n", "z")))
    return result.outputs["t"].column("n").to_pylist()


@pytest.mark.parametrize("arrow_type", [pa.int64(), pa.int32(), pa.uint64()], ids=str)
def test_exact_redesign_legacy_formula_reader_sees_float_beside_a_null(
    arrow_type: pa.DataType,
) -> None:
    assert _rd_formula_run([7, None], arrow_type) == ["7.0", None]


def test_exact_redesign_legacy_formula_reader_sees_int_without_a_null() -> None:
    assert _rd_formula_run([7, 8], pa.int64()) == ["7", "8"]


def _mixed_job(tmp_path: Any, b_row: int) -> tuple[Any, pa.Table]:
    ref_a = ws.reference(tmp_path / "ra.parquet", a=["off"], n=[True])
    ref_b = ws.reference(tmp_path / "rb.parquet", b=["off"], n=[7])
    plan = sup.plan_of(
        {
            "a": ws.joint(ref_a, ["a", "n"], key_by="ka", when="a == 'on'"),
            "b": ws.joint(ref_b, ["b", "n"], key_by="kb", when="b == 'on'"),
            "m": _composite(("n",), [{"column": "m", "provider": "person_first_name"}]),
            "n": sup.seed_of("formula", formula="str(value)"),
            "ka": sup.seed_of("passthrough"),
            "kb": sup.seed_of("passthrough"),
        }
    )
    rows = 4
    table = pa.table(
        {
            "a": pa.array(["on", "off", "off", "off"]),
            "b": pa.array(["off" if i != b_row else "on" for i in range(rows)]),
            "ka": pa.array(["k"] * rows),
            "kb": pa.array(["k"] * rows),
            "m": pa.array(["x"] * rows),
            "n": pa.array([3, 7, 7, None], type=pa.int64()),
        }
    )
    return plan, table


@pytest.mark.parametrize("b_row", [1, 2])
def test_exact_redesign_legacy_mixed_writes(tmp_path: Any, b_row: int) -> None:
    """A gated joint write of a bool beside the retained exact integers is refused before any
    later node keys on the column (GATED-TYPE-LEAK), whichever row the second writer picks."""
    plan, table = _mixed_job(tmp_path, b_row)
    seen: list[pd.Series] = []

    def spy(members: Any) -> Any:
        seen.extend(m.copy() for m in members if m.name == "n")
        return frame_members(members)

    with patch.object(_composite_handler, "frame_members", spy):
        with pytest.raises(ExecutionError) as exc:
            sup.run(plan, table, namespaces=_composite_ns(("m", "n")))
    assert exc.value.__cause__ is None
    assert exc.value.code == "gated_string_output_on_numeric_unsupported"
    assert_summary_text(exc.value)
    assert seen == []  # refused before the composite keyed on a mixed column


@pytest.mark.parametrize("matched", [True, False])
def test_exact_redesign_legacy_homogeneous_write_then_formula(tmp_path: Any, matched: bool) -> None:
    ref = ws.reference(tmp_path / "r.parquet", a=["off"], n=[7])
    plan = sup.plan_of(
        {
            "a": ws.joint(ref, ["a", "n"], key_by="ka", when="a == 'on'"),
            "m": _composite(("n",), [{"column": "m", "provider": "person_first_name"}]),
            "n": sup.seed_of("formula", formula="str(value)"),
            "ka": sup.seed_of("passthrough"),
        }
    )
    table = pa.table(
        {
            "a": pa.array(["on" if matched else "off", "off", "off", "off"]),
            "ka": pa.array(["k"] * 4),
            "m": pa.array(["x"] * 4),
            "n": pa.array([3, 7, 7, None], type=pa.int64()),
        }
    )
    out = sup.run(plan, table, namespaces=_composite_ns(("m", "n")))
    got = out.outputs["t"].column("n").to_pylist()
    # A gated-write target ingests exact, so the formula reads integers whether or not the gate
    # matched: no float64 view ("7.0") reaches it.
    assert got == (["7", "7", "7", None] if matched else ["3", "7", "7", None])


# 8. Exact-int redesign: keyed readers after a real earlier writer, ingest check ---------------


def _rd_reader(strategy: str) -> Any:
    if strategy == "hash":
        return ws.seed("hash", namespace="nm", deterministic=True)
    return ws.seed(
        "faker",
        deterministic=True,
        namespace="nm",
        provider="person_last_name",
        backend_type="faker",
        cardinality_mode="reuse",
    )


@pytest.mark.parametrize("route", ["full_frame", "sequential"])
@pytest.mark.parametrize("strategy", ["hash", "faker"])
def test_exact_redesign_keyed_reader_after_a_secondary_writer_matches_the_control(
    tmp_path: Any, strategy: str, route: str
) -> None:
    run = ws.run if route == "full_frame" else ws.run_sequential
    ref = ws.reference(tmp_path / "r.parquet", a=["off"], n=[10])
    base = {
        "k": pa.array(["k"] * 4),
        "a": pa.array(["off", "off", "on", "off"]),
    }
    table = pa.table({**base, "n": pa.array(_RD_VALUES, type=pa.int64())})
    plan = ws.plan(
        [
            ("a", ws.joint(ref, ["a", "n"], key_by="k", when="a == 'on'")),
            ("n", _rd_reader(strategy)),
        ]
    )
    got = run(plan, table, bound=(("n",),), unconfigured_column_policy=UNDECLARED_ON_PURPOSE)
    control_table = pa.table({**base, "n": pa.array([_BIG, _BIG + 1, 10, None], type=pa.int64())})
    control_plan = ws.plan([("a", ws.seed("passthrough")), ("n", _rd_reader(strategy))])
    control = run(
        control_plan,
        control_table,
        bound=(("n",),),
        unconfigured_column_policy=UNDECLARED_ON_PURPOSE,
    )
    assert got.column("n").to_pylist() == control.column("n").to_pylist()
    tokens = got.column("n").to_pylist()
    assert tokens[0] != tokens[1]  # 2**53 and 2**53+1 stay two keys


@pytest.mark.parametrize("entry", ["full_frame", "sequential"])
def test_exact_redesign_ingest_check_refuses_a_dropped_keyed_selection(entry: str) -> None:
    from decoy_engine.execution._fk_keys import LosslessInts

    def without_keyed(self: LosslessInts, table: str, source: Any = None) -> set[str]:
        return set(self.exact.get(table, ())) | set(self.when_read.get(table, frozenset()))

    plan = ws.plan([("z", _composite(("n",), [{"column": "z", "provider": "person_first_name"}]))])
    table = pa.table(
        {"z": pa.array(["x"] * 3), "n": pa.array([_BIG, _BIG + 1, None], type=pa.int64())}
    )
    run = ws.run if entry == "full_frame" else ws.run_sequential
    # E8 reads every nullable integer exact on its own, which would hide the dropped selection;
    # switch that ingress off so this test still reaches the check it names.
    with (
        patch.object(LosslessInts, "for_table", without_keyed),
        patch("decoy_engine.execution._fk_keys.null_bearing_int_fields", lambda _t: []),
    ):
        with pytest.raises(Exception) as exc:
            run(plan, table, bound=(("n", "z"),), unconfigured_column_policy=UNDECLARED_ON_PURPOSE)
    assert getattr(exc.value, "code", None) == "exact_int_null_mask_mismatch"
    run(plan, table, bound=(("n", "z"),), unconfigured_column_policy=UNDECLARED_ON_PURPOSE)


_SECRET_IDS = [_BIG + 7, None, _BIG + 9]


@pytest.mark.parametrize(
    "held",
    [
        pd.Series([_BIG + 7, None], dtype="Int64", name="n"),
        pd.Series([_BIG + 7, _BIG + 9, None], dtype="Int64", name="n"),
    ],
    ids=["short_frame", "null_moved"],
)
def test_exact_redesign_ingest_check_refuses_a_misaligned_exact_column(held: pd.Series) -> None:
    """Each alignment check on its own: the dtype is right, only the length or a null differs."""
    from decoy_engine.execution._exact_int_sources import sampling_source

    col, tbl = "acct_no_c0l", "payroll_t4bl"
    source = pa.table({col: pa.array(_SECRET_IDS, type=pa.int64())})
    with pytest.raises(Exception) as exc:
        sampling_source(tbl, source, held.rename(col).to_frame(), [col])
    assert getattr(exc.value, "code", None) == "exact_int_null_mask_mismatch"
    text = str(exc.value)
    assert col not in text and tbl not in text
    assert all(str(v) not in text for v in _SECRET_IDS if v is not None)
    aligned = pd.Series(_SECRET_IDS, dtype="Int64", name=col).to_frame()
    sampling_source(tbl, source, aligned, [col])


@pytest.mark.parametrize("arrow_type", [pa.int32(), pa.uint32(), pa.uint64()], ids=str)
def test_exact_redesign_composite_member_keeps_its_width(arrow_type: pa.DataType) -> None:
    top = (
        2**31 - 1
        if arrow_type == pa.int32()
        else 2**32 - 1
        if arrow_type == pa.uint32()
        else 2**64 - 1
    )
    _, seen = _rd_run(
        sup.seed_of("passthrough"),
        pa.table(
            {
                "f": pa.array([0, 0, 0]),
                "z": pa.array(["x"] * 3),
                "n": pa.array([top, top - 1, None], type=arrow_type),
            }
        ),
    )
    n = next(m for m in seen[0] if m.name == "n")
    assert n.tolist()[:2] == [top, top - 1] and pd.isna(n.tolist()[2])
    assert (
        str(n.dtype) == {"int32": "Int32", "uint32": "UInt32", "uint64": "UInt64"}[str(arrow_type)]
    )


def test_exact_redesign_null_free_keyed_column_keeps_its_numpy_dtype() -> None:
    table = pa.table(
        {
            "f": pa.array([0, 0, 0]),
            "z": pa.array(["x"] * 3),
            "n": pa.array([_BIG, _BIG + 1, 7], type=pa.int64()),
        }
    )
    _, seen = _rd_run(sup.seed_of("passthrough"), table)
    assert next(m for m in seen[0] if m.name == "n").dtype == "int64"


# 9. T4: a non-keyed joint_mask writer onto a value-keyed integer column ------------------------


@pytest.mark.parametrize("route", ["full_frame", "sequential"])
def test_exact_redesign_joint_mask_writes_onto_a_value_keyed_integer_column(
    tmp_path: Any, route: str
) -> None:
    """The joint writer is not keyed; `n` is, through the composite (n, z). Integers above 2**53
    and the null come out exact. `n` is a gated-write target, so it ingests exact as a `when_read`
    column: no handler is ever handed a float64 view of it, so there is nothing to retire."""
    from decoy_engine.execution import _exact_int_sources

    run = ws.run if route == "full_frame" else ws.run_sequential
    ref = ws.reference(tmp_path / "r.parquet", a=["off"], n=[10])
    plan = ws.plan(
        [
            ("a", ws.joint(ref, ["a", "n"], key_by="k", when="a == 'on'")),
            ("z", _composite(("n",), [{"column": "z", "provider": "person_first_name"}])),
        ]
    )
    table = pa.table(
        {
            "k": pa.array(["k"] * 4),
            "a": pa.array(["off", "off", "on", "off"]),
            "z": pa.array(["x"] * 4),
            "n": pa.array(_RD_VALUES, type=pa.int64()),
        }
    )
    projected: list[str] = []
    real_project = _exact_int_sources.project_legacy

    def spy(df: pd.DataFrame, columns: Any) -> pd.DataFrame:
        columns = list(columns)
        projected.extend(columns)
        return real_project(df, columns)

    with patch.object(_exact_int_sources, "project_legacy", spy):
        out = run(
            plan, table, bound=(("n", "z"),), unconfigured_column_policy=UNDECLARED_ON_PURPOSE
        )
    assert out.column("n").to_pylist() == [_BIG, _BIG + 1, 10, None]
    assert out.column("n").type == pa.int64()
    assert "n" not in projected
