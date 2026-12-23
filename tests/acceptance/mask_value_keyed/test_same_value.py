"""AT-1, AT-2, AT-3, AT-6, AT-7 (key and repeat), AT-8: a value maps to one output, whatever the
rows around it do."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution._strategies._faker import FakerStrategyHandler
from decoy_engine.execution._strategies._formula import FormulaStrategyHandler
from decoy_engine.keyprovider import SecretKeyProvider
from tests.acceptance.mask_value_keyed._cases import (
    BIG_INT,
    CASES,
    TYPED_SOURCES,
    Case,
    Target,
    case_params,
    nested_doc,
    nested_leaf_keys,
    nested_leaf_map,
)
from tests.acceptance.mask_value_keyed._delivery import (
    Delivered,
    DeliveryError,
    Refused,
    attempt_case,
    refusal_code,
    run_case,
)
from tests.acceptance.mask_value_keyed._expect import (
    BASE_NEIGHBOR_REFUSALS,
    expect,
)

ALL = case_params()


def case_objects() -> list[Case]:
    return [
        c for c in CASES.values() if not (c.extra.get("neighbor_only") or c.extra.get("own_tests"))
    ]


ROTATED_KEY = SecretKeyProvider(b"rotated-throwaway-secret-0123456789!", key_version="v2")


def _by_key(d: Delivered) -> dict[str, dict[Any, Any]]:
    return {t.label: d.by_key(t) for t in d.case.targets}


def _keys(case: Case) -> list[Any]:
    base, _ = case.keys("text", 4)
    return [base[0], base[1], base[0], None, base[2], base[1]]


def _dense(case: Case) -> list[Any]:
    return _keys(case)


@pytest.mark.parametrize("case", ALL)
def test_at1_same_value_same_output(case: Case, request: pytest.FixtureRequest, tmp_path: Path):
    # Eight rows per value: a position draw over a few choices would repeat by chance on two.
    base, _ = case.keys("text", 3)
    keys = [k for k in base for _ in range(8)]
    delivered = run_case(case, "whole", tmp_path, keys=keys)
    expect(request, "AT-1", case.id)
    _by_key(delivered)  # raises when one key delivered two values
    for i in range(0, 24, 8):
        assert len(set(delivered.values()[i : i + 8])) == 1


@pytest.mark.parametrize("case", ALL)
def test_product_validation_cell(case: Case, tmp_path: Path):
    """Each case runs once on the whole-frame route with post-validation on and a passing result."""
    run_case(case, "whole", tmp_path, keys=_dense(case), post_validation=True)


@pytest.mark.parametrize("case", ALL)
def test_at2_reordered_input(case: Case, request: pytest.FixtureRequest, tmp_path: Path):
    keys = _dense(case)
    first = run_case(case, "whole", tmp_path / "a", keys=keys)
    second = run_case(case, "whole", tmp_path / "b", keys=list(reversed(keys)))
    expect(request, "AT-2", case.id)
    assert _by_key(first) == _by_key(second)


@pytest.mark.parametrize("case", ALL)
def test_at3_subset_of_distinct_values(case: Case, request: pytest.FixtureRequest, tmp_path: Path):
    keys = _dense(case)
    full = run_case(case, "whole", tmp_path / "a", keys=keys)
    distinct = [k for k in dict.fromkeys(keys) if k is not None]
    part = run_case(case, "whole", tmp_path / "b", keys=distinct)
    expect(request, "AT-3", case.id)
    assert _by_key(full) == _by_key(part)


def _typed_params() -> list[Any]:
    return [
        pytest.param(c, kind, id=f"{c.id}-{kind}")
        for c in case_objects()
        for kind in TYPED_SOURCES
        if kind in c.types and kind != "text"
    ]


@pytest.mark.parametrize(("case", "kind"), _typed_params())
def test_at3_typed_source_delivers(
    case: Case, kind: str, request: pytest.FixtureRequest, tmp_path: Path
):
    values, arrow = case.keys(kind, 3 if kind != "bool" else 2)
    keys = [values[0], values[1], values[0], None, values[-1]]
    if case.family == "CAT" and kind == "integer":
        # An integer column with a null is refused before any draw, on every route.
        out = attempt_case(case, "whole", tmp_path, keys=keys, key_type=arrow)
        assert refusal_code(out) == "null_bearing_int_unsupported"
        return
    if case.id == "S-" and kind == "bool":
        # Two bool keys against a two-value pool at scale 0.5: the fixed draws land on two pool
        # values and the target is one, so the scale rule refuses (a one-value pool cannot serve).
        out = attempt_case(case, "whole", tmp_path / "d", keys=keys, key_type=arrow)
        assert refusal_code(out) == "uniqueness_impossible"
        return
    delivered = run_case(case, "whole", tmp_path / "d", keys=keys, key_type=arrow)
    run_case(case, "whole", tmp_path / "pv", keys=keys, key_type=arrow, post_validation=True)
    expect(request, "AT-3-typed", f"{case.id}-{kind}")
    _by_key(delivered)
    assert delivered.values()[0] == delivered.values()[2]


@pytest.mark.parametrize(
    "case", [pytest.param(c, id=c.id) for c in CASES.values() if c.extra.get("neighbor")]
)
def test_at3_a_neighbor_null_does_not_change_a_delivered_value(
    case: Case, request: pytest.FixtureRequest, tmp_path: Path
):
    """An Arrow integer beside a null widens to float in pandas. The delivered value of the
    surviving row must not move, so the comparison is of values, not of key bytes."""
    values, arrow = case.keys("integer", 1)
    alone = run_case(case, "whole", tmp_path / "b", keys=[values[0]], key_type=arrow)
    trigger = BASE_NEIGHBOR_REFUSALS.get(case.id)
    if trigger is not None:
        # Recorded base refusal of the null-bearing delivery, owned by the slice in the table.
        out = attempt_case(case, "whole", tmp_path / "a", keys=[values[0], None], key_type=arrow)
        assert isinstance(out, Refused) and isinstance(out.exc, RowErrorsFailedError)
        assert {r.trigger for r in out.exc.records} == {trigger}
        return
    # The null-bearing run is a delivery too: a leak beside a null fails here, outside the mark.
    with_null = run_case(case, "whole", tmp_path / "a", keys=[values[0], None], key_type=arrow)
    expect(request, "AT-3-neighbor", case.id)
    for target in case.targets:
        assert with_null.values(target)[0] == alone.values(target)[0]


@pytest.mark.parametrize("case", [p for p in ALL if p.values[0].id != "R"])
def test_at6_two_tables_same_value(case: Case, request: pytest.FixtureRequest, tmp_path: Path):
    keys = _dense(case)
    one = run_case(case, "whole", tmp_path / "a", keys=keys, table_name="orders")
    shuffled = [keys[i] for i in (3, 0, 5, 1, 4, 2) if i < len(keys)]
    two = run_case(case, "whole", tmp_path / "b", keys=shuffled, table_name="members")
    expect(request, "AT-6", case.id)
    assert _by_key(one) == _by_key(two)


@pytest.mark.parametrize("case", ALL)
def test_at7_same_key_repeats(case: Case, tmp_path: Path):
    keys = _dense(case)
    a = run_case(case, "whole", tmp_path / "a", keys=keys)
    b = run_case(case, "whole", tmp_path / "b", keys=keys)
    assert a.rows == b.rows


@pytest.mark.parametrize("case", ALL)
def test_at7_a_rotated_key_changes_the_output(
    case: Case, request: pytest.FixtureRequest, tmp_path: Path
):
    keys = _dense(case)
    a = run_case(case, "whole", tmp_path / "a", keys=keys)
    b = run_case(case, "whole", tmp_path / "b", keys=keys, key_provider=ROTATED_KEY)
    expect(request, "AT-7-key", case.id)
    assert a.rows != b.rows


@pytest.mark.parametrize("case", case_params("U", "M"))
def test_at8_one_to_one_on_surviving_pairs(
    case: Case, request: pytest.FixtureRequest, tmp_path: Path
):
    keys, _ = case.keys("text", 12)
    rows = [*keys, *keys[:4], None]
    delivered = run_case(case, "whole", tmp_path, keys=rows)
    expect(request, "AT-8", case.id)
    pairs = {(k, v) for k, v in zip(delivered.keys, delivered.values(), strict=True) if k}
    assert len({k for k, _ in pairs}) == len({v for _, v in pairs}) == len(pairs)


class _MarkRecorder:
    """Stands in for `request`: records the xfail marks a test applies, applies none."""

    def __init__(self) -> None:
        self.marks: list[Any] = []

    def applymarker(self, mark: Any) -> None:
        self.marks.append(mark)


def _leak_when(monkeypatch: pytest.MonkeyPatch, handler: Any, leaks: Any) -> None:
    """Make `handler.run` return its input column unmasked on the calls where `leaks(df, n)`."""
    real = handler.run
    calls = {"n": 0}

    def run(self: Any, df: Any, column: str, *rest: Any) -> Any:
        calls["n"] += 1
        before = df[column].copy()
        out, warnings = real(self, df, column, *rest)
        if leaks(df, calls["n"]):
            out[column] = before
        return out, warnings

    monkeypatch.setattr(handler, "run", run)


def test_a_leak_only_beside_a_null_fails_before_the_xfail_mark(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """T2 for AT-3 neighbor: the null-bearing delivery runs outside the mark, so a source restored
    only there is a FAILED test (a DeliveryError with no xfail applied), never an expected one."""
    _leak_when(monkeypatch, FormulaStrategyHandler, lambda df, _n: bool(df["fl"].isna().any()))
    marks = _MarkRecorder()
    with pytest.raises(DeliveryError, match="Rule A"):
        test_at3_a_neighbor_null_does_not_change_a_delivered_value(
            CASES["FD-len"],
            marks,
            tmp_path,  # type: ignore[arg-type]
        )
    assert marks.marks == []


def test_a_leak_only_in_the_post_validation_run_fails_before_the_xfail_mark(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """T2 for AT-3 typed: the post-validation delivery runs outside the mark."""
    _leak_when(monkeypatch, FakerStrategyHandler, lambda _df, n: n >= 2)
    marks = _MarkRecorder()
    case = CASES["U"]
    with pytest.raises(DeliveryError, match="Rule A"):
        test_at3_typed_source_delivers(case, "integer", marks, tmp_path)  # type: ignore[arg-type]
    assert marks.marks == []


def _docs(*docs: str | None) -> pa.Table:
    return pa.table(
        {"rid": pa.array([f"r{i:03d}" for i in range(len(docs))]), "payload": pa.array(list(docs))}
    )


@pytest.mark.parametrize("neighbor", [None, 0.5], ids=["null-leaf", "fractional-leaf"])
@pytest.mark.parametrize("case_id", ["NC-code_set-int", "NC-formula-int"])
def test_a_nested_integer_leaf_keeps_its_draw_beside_a_null_or_fractional_leaf(
    case_id: str, neighbor: Any, tmp_path: Path
):
    """A leaf past float64's exact range is the key of its own draw: a null or a fractional leaf
    in another document must not widen it, and its rounded neighbor must draw differently."""
    case = CASES[case_id]
    label = case.targets[0].label
    alone = run_case(case, "whole", tmp_path / "a", table=_docs(nested_doc(BIG_INT)))
    mixed = run_case(
        case, "whole", tmp_path / "b", table=_docs(nested_doc(BIG_INT), nested_doc(neighbor))
    )
    rounded = run_case(case, "whole", tmp_path / "c", table=_docs(nested_doc(BIG_INT - 1)))
    first = mixed.rows["r000"][label]
    assert first == alone.rows["r000"][label]
    # The guard can go red: the rounded integer draws a different value from the exact one.
    assert first != rounded.rows["r000"][label]
    if neighbor is None:
        assert mixed.rows["r001"][label] == [None]


@pytest.mark.parametrize(
    ("nested_id", "flat_id", "flat_target"),
    [("NC-faker-default", "R", Target("v")), ("NC-formula-default", "FD", Target("fa"))],
)
def test_a_nested_child_with_no_namespace_draws_as_the_flat_column(
    nested_id: str, flat_id: str, flat_target: Target, tmp_path: Path
):
    """AT-1 and AT-6 on delivered output: no namespace on the column or the child means the
    strategy default scope, so each leaf equals the flat column of the same settings."""
    keys = _keys(CASES[nested_id])
    nested = run_case(CASES[nested_id], "whole", tmp_path / "n", keys=keys)
    leaves = sorted({leaf for k in keys if k is not None for leaf in nested_leaf_keys(k)})
    flat = run_case(CASES[flat_id], "whole", tmp_path / "f", keys=leaves)
    assert nested_leaf_map(nested.rows, keys, nested.case.targets[0]) == flat.by_key(flat_target)
