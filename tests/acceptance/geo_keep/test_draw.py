"""GEO-KEEP G2 acceptance: the draw leaves out the row's own values, and both leak checks agree.

Each proof pins the key so that, with the exclusion switched off, the first draw returns the
row's own value on every row. The pin is checked in the same file (`*_pin_is_live`), so a change
of key, namespace or table that moves it fails there and not as a silent pass here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from decoy_engine.generation.composite import _address, load_locality_table
from decoy_engine.generation.composite._address import CompositeAddress
from decoy_engine.generation.composite._locality import Locality
from decoy_engine.internal.own_value import own_value_rows
from decoy_engine.validators import plan_scope
from tests.acceptance.geo_keep._delivery import (
    TABLE,
    deliver,
    failed_checks,
    group_columns,
    leak_report,
    restore_cells,
    rows,
    source_table,
    tamper_leakage,
    validated_config,
    warning_counts,
)

ROWS = 2000
# An unknown state spelling: the row draws from the whole table. With this key the unfiltered
# draw of this exact source tuple is the tuple itself (found by running every table row).
PIN_K5 = ("Sorrento", "Tex", "32776")
STREET_POOL = ["Elm Road", "Oak Lane", "Elm Road", "Pine Court", "Elm Road", "Ash Way", "Elm Road"]
OWN_STREET = "Elm Road"


def _no_block(monkeypatch: pytest.MonkeyPatch) -> None:
    """Switch the locality exclusion off: no source row, city or zip is ever blocked."""
    monkeypatch.setattr(Locality, "block", lambda self, scope, **kw: np.empty(0, dtype=np.int64))


def _no_city_block(monkeypatch: pytest.MonkeyPatch) -> None:
    """Leave the source city out of the block: only the ZIP (and, on a full mask, the state) stay."""
    real = Locality.block
    monkeypatch.setattr(
        Locality, "block", lambda self, scope, **kw: real(self, scope, **{**kw, "city": None})
    )


def _no_street_exclusion(monkeypatch: pytest.MonkeyPatch) -> None:
    """Switch the street exclusion off: the first keyed draw is delivered as drawn."""

    def first_draw(source: Any, values: Any, *, draw: Any, **kw: Any) -> Any:
        return np.asarray(draw(np.arange(len(source)), "", values.size))

    monkeypatch.setattr(_address, "keyed_slots", first_draw)


def _pool_with_duplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        CompositeAddress, "_street_pool", lambda self, spec: np.array(STREET_POOL, dtype=object)
    )


def _pin_k5_table() -> pa.Table:
    city, state, zip_ = PIN_K5
    return source_table([city] * ROWS, [state] * ROWS, [zip_] * ROWS)


# ---- AT-K5 ------------------------------------------------------------------------------------


def test_k5_pin_is_live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _no_block(monkeypatch)
    out = rows(deliver(group_columns(), _pin_k5_table(), tmp_path, post_validation=False))
    assert {(r["city"], r["zip"]) for r in out} == {(PIN_K5[0], PIN_K5[2])}


def test_k5_the_own_pair_is_excluded_and_both_checks_pass(tmp_path: Path) -> None:
    table = _pin_k5_table()
    result = deliver(group_columns(), table, tmp_path)
    out = rows(result)
    assert all(r["city"] != PIN_K5[0] and r["zip"] != PIN_K5[2] for r in out)
    assert {r["state"] for r in out} == {PIN_K5[1]}
    assert warning_counts(result)["locality_keep_unknown_value"] == ROWS
    report = leak_report(group_columns(), tmp_path / "v", result.outputs[TABLE], table)
    assert report.passed, report


def test_k5_both_checks_fail_when_the_exclusion_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_block(monkeypatch)
    table = _pin_k5_table()
    result = deliver(group_columns(), table, tmp_path, strict=False)
    assert "leakage" in failed_checks(result)
    assert not leak_report(group_columns(), tmp_path / "v", result.outputs[TABLE], table).passed


# ---- AT-K7 ------------------------------------------------------------------------------------


def _houston() -> pa.Table:
    return source_table(["Houston"] * ROWS, ["TX"] * ROWS, ["77001"] * ROWS)


def _texas_varied() -> pa.Table:
    tx = [t for t in load_locality_table() if t[1] == "TX"]
    picked = [tx[i % len(tx)] for i in range(ROWS)]
    return source_table([t[0] for t in picked], ["TX"] * ROWS, [t[2] for t in picked])


def test_k7_scope_skips_the_kept_state_and_checks_city_and_zip(tmp_path: Path) -> None:
    config = validated_config(group_columns(), tmp_path)
    scoped = {c.column: c for c in plan_scope(config, {"name": "leak_check"}).columns}
    assert scoped["state"].skip == "leak_check_skip_passthrough"
    for column in ("city", "zip"):
        assert (scoped[column].kind, scoped[column].skip) == ("transformative", None)


def test_k7_keep_run_passes_both_checks(tmp_path: Path) -> None:
    table = _houston()
    result = deliver(group_columns(), table, tmp_path)
    report = leak_report(group_columns(), tmp_path / "v", result.outputs[TABLE], table)
    assert report.passed, report
    assert {c for _, c, _ in report.results[0].skipped} == {"rid", "state"}


@pytest.mark.parametrize("column", ["city", "zip"])
def test_k7_a_later_writer_restoring_five_percent_fails_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, column: str
) -> None:
    table = _houston()
    clean = deliver(group_columns(), table, tmp_path / "a")
    broken = restore_cells(clean.outputs[TABLE], column, table)
    assert not leak_report(group_columns(), tmp_path / "v", broken, table).passed
    tamper_leakage(monkeypatch, column, table)
    result = deliver(group_columns(), table, tmp_path / "b", strict=False)
    assert "leakage" in failed_checks(result)


def test_k7_a_full_mask_checks_state_city_and_zip(tmp_path: Path) -> None:
    table = _texas_varied()
    columns = group_columns(keep=False)
    config = validated_config(columns, tmp_path)
    scoped = plan_scope(config, {"name": "leak_check"}).columns
    assert [c.skip for c in scoped if c.column in ("state", "city", "zip")] == [None] * 3
    assert {c.kind for c in scoped if c.column in ("state", "city", "zip")} == {"transformative"}
    result = deliver(columns, table, tmp_path)
    assert all(r["state"] != "TX" for r in rows(result))
    report = leak_report(columns, tmp_path / "v", result.outputs[TABLE], table)
    assert report.passed, report
    assert {c for _, c, _ in report.results[0].skipped} == {"rid"}


@pytest.mark.parametrize("column", ["state", "city", "zip"])
def test_k7_full_mask_restoring_five_percent_of_a_column_fails_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, column: str
) -> None:
    table = _texas_varied()
    columns = group_columns(keep=False)
    clean = deliver(columns, table, tmp_path / "a")
    broken = restore_cells(clean.outputs[TABLE], column, table)
    report = leak_report(columns, tmp_path / "v", broken, table)
    assert not report.passed
    tamper_leakage(monkeypatch, column, table)
    result = deliver(columns, table, tmp_path / "b", strict=False)
    assert "leakage" in failed_checks(result)


# ---- AT-K11 -----------------------------------------------------------------------------------


def _address_table(city: str, state: str, zip_: str) -> pa.Table:
    return source_table([city] * ROWS, [state] * ROWS, [zip_] * ROWS, streets=[OWN_STREET] * ROWS)


def _own_street_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str, str]:
    """A Texas source tuple whose unfiltered first draw selects a slot holding `OWN_STREET`.

    The pool holds that street in four of seven slots, so about four in seven tuples qualify."""
    _pool_with_duplicates(monkeypatch)
    _no_street_exclusion(monkeypatch)
    tx = [t for t in load_locality_table() if t[1] == "TX"][:300]
    table = source_table(
        [t[0] for t in tx],
        ["TX"] * len(tx),
        [t[2] for t in tx],
        streets=[OWN_STREET] * len(tx),
    )
    out = rows(deliver(group_columns("composite_address"), table, tmp_path, post_validation=False))
    hit = next(t for t, o in zip(tx, out, strict=True) if o["street_address"] == OWN_STREET)
    monkeypatch.undo()
    return hit[0], "TX", hit[2]


def _k11_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str = "whole") -> Any:
    city, state, zip_ = _own_street_source(tmp_path / "pin", monkeypatch)
    _pool_with_duplicates(monkeypatch)
    table = _address_table(city, state, zip_)
    result = deliver(group_columns("composite_address"), table, tmp_path / route, route=route)
    return table, result


def test_k11_pin_is_live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    city, state, zip_ = _own_street_source(tmp_path / "pin", monkeypatch)
    _pool_with_duplicates(monkeypatch)
    _no_street_exclusion(monkeypatch)
    table = _address_table(city, state, zip_)
    out = rows(
        deliver(group_columns("composite_address"), table, tmp_path / "x", post_validation=False)
    )
    assert {r["street_address"] for r in out} == {OWN_STREET}


def test_k11_no_own_street_is_delivered_and_the_checks_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    table, result = _k11_run(tmp_path, monkeypatch)
    out = rows(result)
    source_street = table["street_address"].to_pandas()
    drawn = result.outputs[TABLE]["street_address"].to_pandas()
    assert not own_value_rows(source_street, drawn).any()
    assert {r["street_address"] for r in out} <= set(STREET_POOL) - {OWN_STREET}
    assert {r["state"] for r in out} == {"TX"}
    assert all((r["city"], "TX", r["zip"]) in set(load_locality_table()) for r in out)
    columns = group_columns("composite_address")
    assert leak_report(columns, tmp_path / "v", result.outputs[TABLE], table).passed


def test_k11_the_street_check_fails_when_the_exclusion_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    city, state, zip_ = _own_street_source(tmp_path / "pin", monkeypatch)
    _pool_with_duplicates(monkeypatch)
    _no_street_exclusion(monkeypatch)
    table = _address_table(city, state, zip_)
    columns = group_columns("composite_address")
    result = deliver(columns, table, tmp_path / "x", strict=False)
    assert "leakage" in failed_checks(result)
    assert not leak_report(columns, tmp_path / "v", result.outputs[TABLE], table).passed


def test_k11_sequential_matches_whole_frame(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, whole = _k11_run(tmp_path, monkeypatch, "whole")
    _, sequential = _k11_run(tmp_path, monkeypatch, "sequential")
    keys = ("rid", "city", "state", "zip", "street_address")
    assert [{k: r[k] for k in keys} for r in rows(whole)] == [
        {k: r[k] for k in keys} for r in rows(sequential)
    ]


# ---- the city exclusion on its own (AT-K4) and for a binary city --------------------------------

# With the city block off, this Houston tuple's ZIP-only exclusion still leaves a Houston draw.
PIN_K4 = ("Houston", "TX", "77003")
# A binary city on a full mask. The state is unknown, so nothing else blocks Washington rows.
PIN_BINARY = (b"Washington", "ZZ", "00113")


def test_k4_pin_is_live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _no_city_block(monkeypatch)
    city, state, zip_ = PIN_K4
    table = source_table([city] * ROWS, [state] * ROWS, [zip_] * ROWS)
    out = rows(deliver(group_columns(), table, tmp_path, post_validation=False))
    assert {r["city"] for r in out} == {city}
    assert all(r["zip"] != zip_ for r in out)


def test_k4_the_city_block_alone_keeps_the_own_city_out(tmp_path: Path) -> None:
    city, state, zip_ = PIN_K4
    table = source_table([city] * ROWS, [state] * ROWS, [zip_] * ROWS)
    out = rows(deliver(group_columns(), table, tmp_path))
    assert all(r["city"] != city and r["state"] == state for r in out)


def _binary_columns(provider: str) -> list[dict[str, Any]]:
    columns = group_columns(provider, keep=False)
    for column in columns:
        column.pop("dtype")  # a full mask needs no declaration
    return columns


def _binary_table(provider: str) -> pa.Table:
    city, state, zip_ = PIN_BINARY
    data: dict[str, pa.Array] = {
        "rid": pa.array([f"r{i:04d}" for i in range(ROWS)]),
        "city": pa.array([city] * ROWS, type=pa.binary()),
        "state": pa.array([state] * ROWS),
        "zip": pa.array([zip_] * ROWS),
    }
    if provider == "composite_address":
        data["street_address"] = pa.array(["1 Main Street"] * ROWS)
    return pa.table(data)


@pytest.mark.parametrize("provider", ["composite_city_state_zip", "composite_address"])
def test_binary_city_pin_is_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    _no_city_block(monkeypatch)
    out = rows(
        deliver(_binary_columns(provider), _binary_table(provider), tmp_path, post_validation=False)
    )
    assert {r["city"] for r in out} == {"Washington"}


@pytest.mark.parametrize("provider", ["composite_city_state_zip", "composite_address"])
def test_a_binary_city_on_a_full_mask_never_returns_its_own_text(
    tmp_path: Path, provider: str
) -> None:
    columns, table = _binary_columns(provider), _binary_table(provider)
    result = deliver(columns, table, tmp_path)
    assert all(r["city"] != "Washington" for r in rows(result))
    assert leak_report(columns, tmp_path / "v", result.outputs[TABLE], table).passed


@pytest.mark.parametrize("provider", ["composite_city_state_zip", "composite_address"])
def test_both_checks_catch_the_binary_city_when_the_block_is_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    _no_city_block(monkeypatch)
    columns, table = _binary_columns(provider), _binary_table(provider)
    result = deliver(columns, table, tmp_path, strict=False)
    assert "leakage" in failed_checks(result)
    assert not leak_report(columns, tmp_path / "v", result.outputs[TABLE], table).passed
