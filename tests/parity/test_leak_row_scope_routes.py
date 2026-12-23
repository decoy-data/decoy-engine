"""The leakage scan decides which rows of a faker or date_shift column it compares.

Each case passes a real route result to the public `PostValidationRunner.run`, leakage scan only.
A gated column takes the value-set path, a date_shift column's declared
`preserve_values` rows are left out, and every other column compares all its rows.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import RunTuning, reasons
from decoy_engine.validation.post import PostValidationRunner
from decoy_engine.validation.post._checks import SCANS
from tests.acceptance._f06_support import (
    INT64,
    PROTECTED_QUARANTINE,
    column,
    config,
    run,
    text_table,
    write_csv,
    zero_pad,
)
from tests.native._b8_support import run_one
from tests.native._chunked_entry_support import TABLE, make_config, passthrough, split
from tests.native.test_c8_iii_d2_native_positional_when import src
from tests.parity._d2b_shapes import run_seq, strs
from tests.parity._d2c_date_shift_data import date_payload_shape, date_shift_seed
from tests.physical.test_c8_iii_d2_unified_positional_when import two_col, when_on_c
from tests.physical.test_unified_slice_faker import NEEDS_COMPANION, Case
from tests.unit.execution.test_unified_slice_rendered_validation import _runtime
from tests.unit.execution.when import _write_support as ws

_LEAKAGE_ONLY = {
    "post_validation": True,
    "post_validation_skip": [n for n, _ in SCANS if n != "leakage"],
}
_GATE = "keep == 'NOPE'"  # selects no row


def _keyed_faker(name: str = "c", **extra: Any) -> dict[str, Any]:
    """A value-keyed faker (a written `deterministic: false` is refused)."""
    return {
        "name": name,
        "strategy": "faker",
        "provider": "person_first_name",
        "deterministic": True,
        "pool_size": 64,
        "namespace": "ns_f",
        **extra,
    }


def _scan(plan: Any, outputs: Any, sources: dict[str, pa.Table]) -> Any:
    summary = PostValidationRunner().run(
        plan=plan,
        execution_result=outputs,
        sources=sources,
        profile=None,  # type: ignore[arg-type]
        registry=ws.REG,
        relationship_graph=ws.NO_GRAPH,
        namespace_registry=None,  # type: ignore[arg-type]
        config=_LEAKAGE_ONLY,
    )
    assert summary is not None
    return summary


def _codes(summary: Any, code: str) -> list[Any]:
    return [w for w in summary.quality_warnings if w.code == code]


def _gated_takes_the_value_set_path(summary: Any, column_name: str = "c") -> None:
    """A gated column is not row-judged: nothing was selected, so every source value reappears."""
    assert "leakage" in summary.failed_checks
    assert not _codes(summary, reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED)
    [leak] = _codes(summary, reasons.warning.SOURCE_VALUE_LEAK)
    assert leak.column == column_name


@NEEDS_COMPANION
# A `when`-gated faker no longer reaches the unified lane (`when_predicate_not_native`): only the
# position-keyed faker did, and S2 made it unreachable. The pandas route is the full-frame route.
def test_a_gated_faker_with_no_selected_row_takes_the_value_set_path_on_the_full_frame_route(
    tmp_path: Path,
) -> None:
    source = two_col(37, lambda _: "k")
    columns = [_keyed_faker(), {"name": "keep", "strategy": "passthrough"}]
    case = Case(tmp_path, source, columns, mutate=when_on_c(_GATE))
    result = case.run(lane=False)
    assert result.outputs["t"]["c"].equals(source["c"])  # nothing was selected, nothing changed
    plan = ws.plan([("c", ws.seed("faker", when=_GATE))])
    _gated_takes_the_value_set_path(_scan(plan, result, {"t": source}))


@NEEDS_COMPANION
def test_each_native_chunk_result_of_a_gated_faker_takes_the_value_set_path(tmp_path: Path) -> None:
    n = 53
    source = src([None if i % 7 == 3 else f"src_{i % 5}" for i in range(n)], ["k"] * n)
    chunks = split(source, 11)
    run = run_one(make_config([_keyed_faker(when=_GATE), passthrough("keep")]), chunks)
    assert run.sink and len(run.sink) == len(chunks)
    plan = ws.plan([("c", ws.seed("faker", when=_GATE))], table=TABLE)
    for result, chunk in zip(run.sink, chunks, strict=True):
        _gated_takes_the_value_set_path(_scan(plan, result, {TABLE: chunk}))


_DATES = [dt.date(2024, 1, 5), dt.date(2024, 2, 6), dt.date(2024, 3, 7)]
_PRESERVED = (("preserve_values", [d.isoformat() for d in _DATES]),)


def _no_leak_note(summary: Any) -> None:
    assert "leakage" not in summary.failed_checks
    assert not _codes(summary, reasons.warning.SOURCE_VALUE_LEAK)
    assert not _codes(summary, reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED)


@NEEDS_COMPANION
@pytest.mark.parametrize("route", ["pandas", "unified"])
def test_dates_all_in_preserve_values_are_left_out_on_the_full_frame_routes(
    tmp_path: Path, route: str
) -> None:
    from tests.parity.test_date_shift_typed_unified import _config, _go, _table

    table = _table(_DATES)
    cfg = _config(tmp_path, table, preserve_values=[d.isoformat() for d in _DATES])
    result = _go(cfg, table, lane=route == "unified")
    assert result.outputs["t"].column("d").to_pylist() == _DATES  # kept on purpose
    plan = ws.plan([("d", ws.seed("date_shift", provider_config=_PRESERVED))])
    _no_leak_note(_scan(plan, result, {"t": table}))


def test_dates_all_in_preserve_values_are_left_out_on_the_sequential_route() -> None:
    values = strs([d.isoformat() for d in _DATES])
    seed = date_shift_seed(extra=_PRESERVED)  # text dates: the config carries a date_format
    shape = date_payload_shape({"d": (values, seed)})
    result = run_seq(shape)
    plan = ws.plan([("d", ws.seed("date_shift", provider_config=seed.provider_config))], table="P")
    summary = _scan(plan, result, {"P": shape.sources["P"]})
    _no_leak_note(summary)


def _faker_run(source: pa.Table, outputs: pa.Table, plan: Any) -> Any:
    from decoy_engine.execution._adapter import ExecutionResult

    return _scan(plan, ExecutionResult(outputs={"t": outputs}), {"t": source})


def test_an_ungated_faker_that_copied_its_source_fails() -> None:
    source = pa.table({"c": [f"v{i}" for i in range(20)]})
    plan = ws.plan([("c", ws.seed("faker"))])
    summary = _faker_run(source, source, plan)
    assert "leakage" in summary.failed_checks
    [leak] = _codes(summary, reasons.warning.SOURCE_VALUE_LEAK)
    assert leak.detail["leaked_count"] == 20


def test_three_sentinels_and_three_unmoved_dates_fail() -> None:
    dates = [*_DATES, dt.date(2024, 4, 8), dt.date(2024, 5, 9), dt.date(2024, 6, 10)]
    source = pa.table({"d": pa.array(dates, pa.date32())})
    plan = ws.plan([("d", ws.seed("date_shift", provider_config=_PRESERVED))])
    summary = _faker_run(source, source, plan)  # the sentinels stay, and so do three others
    assert "leakage" in summary.failed_checks
    [leak] = _codes(summary, reasons.warning.SOURCE_VALUE_LEAK)
    assert leak.detail["leaked_count"] == 3


_AGES = ["042", "7", "x", "1000", "5", "12", "0", "9"]


def _quarantine_cfg(tmp_path: Path, *, gated: bool) -> dict[str, Any]:
    path = write_csv(tmp_path / "g.csv", ["id", "name", "age"], [["1", "n", "1"]])
    name = _keyed_faker(name="name", **({"when": "id == 'NOPE'"} if gated else {}))
    cols = [
        column("id"),
        name,
        column(
            "age",
            logical_type="integer",
            parse_format=INT64,
            error_policy="quarantine",
            output_format=zero_pad(3),
        ),
    ]
    return config(cols, source_path=path, top={"protected_quarantine": PROTECTED_QUARANTINE})


@NEEDS_COMPANION
@pytest.mark.parametrize("gated", [True, False])
def test_a_sibling_losing_rows_in_output_quarantine_is_judged_row_by_row_for_an_ungated_faker(
    tmp_path: Path, gated: bool
) -> None:
    ids = [str(i) for i in range(len(_AGES))]
    source = text_table(id=ids, name=[f"n{i}" for i in ids], age=_AGES)
    result = run(
        _quarantine_cfg(tmp_path, gated=gated),
        {"people": source},
        auto_chunk=False,
        tuning=RunTuning(unified_slice=True),
        quarantine_runtime=_runtime(tmp_path / "q"),
        post_validation=True,
        post_validation_skip=[n for n, _ in SCANS if n != "leakage"],
    )
    out = result.outputs["people"]
    assert 0 < out.num_rows < source.num_rows  # the render dropped rows
    # The scan ran inside the job, on the real compiled plan with the sibling's cast declaration.
    quality = result.quality_metrics["quality_summary"]
    codes = [w["code"] for w in quality["quality_warnings"] if w["column"] == "name"]
    assert not [c for c in codes if c == reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED]
    # An ungated faker is row-judged and clean. A gated one takes the value-set path.
    assert (reasons.warning.SOURCE_VALUE_LEAK in codes) is gated
    assert ("leakage" in quality["failed_checks"]) is gated
