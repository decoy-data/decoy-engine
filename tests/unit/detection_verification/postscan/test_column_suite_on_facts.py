"""The runner computes residual PII and policy validation on column facts and gets what the
resident frame checks get, whatever the batch layout."""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from dataclasses import asdict, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.fileaccess import FileAccessReadError
from decoy_engine.verification.postmask import (
    TableBatches,
    from_table,
    run_post_mask,
    run_post_mask_tables,
)
from decoy_engine.verification.postmask import _column_facts as column_facts_module
from decoy_engine.verification.postmask import runner as runner_module
from decoy_engine.verification.postmask._column_facts import column_facts, standalone_writes
from decoy_engine.verification.postmask.policy_validation import (
    check_policy_validation,
    policy_findings,
)
from decoy_engine.verification.postmask.residual_pii import (
    check_residual_pii,
    residual_pii_findings,
)

CANARY = "CANARY-7f3a"
LIMIT = "256MB"
EMAILS = [f"user{i}@realmail.com" for i in range(100)]
FAKE = [f"fake{i}@masked.example" for i in range(100)]


def _findings(facts, config, failed=None):
    """`residual_pii_findings` with the writer query the frame path computes for these tables."""
    schemas = {table: list(columns) for table, columns in facts.items()}
    return residual_pii_findings(facts, config, failed, writes=standalone_writes(config, schemas))


def _cfg(*columns: tuple[str, str]) -> dict[str, Any]:
    return {
        "version": 2,
        "tables": [{"name": "t", "columns": [{"name": c, "strategy": s} for c, s in columns]}],
    }


def _small_batches(table: TableBatches, size: int) -> TableBatches:
    """The same table, read in batches of `size` rows."""

    def read(columns: Sequence[str], _batch_rows: int) -> Iterator[pa.RecordBatch]:
        return table.read(columns, size)

    return replace(table, read=read)


def _facts(src: pd.DataFrame | None, out: pd.DataFrame, size: int, scratch: Path):
    src_t = (
        None if src is None else _small_batches(from_table("t", pa.Table.from_pandas(src)), size)
    )
    out_t = _small_batches(from_table("t", pa.Table.from_pandas(out)), size)
    facts = {
        "t": column_facts(src_t, out_t, out_t.schema.names, scratch=scratch, memory_limit=LIMIT)
    }
    return {"t": src_t} if src_t is not None else {}, {"t": out_t}, facts


# (source, output, config): every shape the decision tables branch on.
FIXTURES = {
    "identical_faker": (
        pd.DataFrame({"email": EMAILS}),
        pd.DataFrame({"email": EMAILS}),
        _cfg(("email", "faker")),
    ),
    "partly_identical_faker": (
        pd.DataFrame({"email": EMAILS}),
        pd.DataFrame({"email": EMAILS[:8] + FAKE[8:]}),
        _cfg(("email", "faker")),
    ),
    "synthetic_faker": (
        pd.DataFrame({"email": EMAILS}),
        pd.DataFrame({"email": FAKE}),
        _cfg(("email", "faker")),
    ),
    "unconfigured": (pd.DataFrame({"email": EMAILS}), pd.DataFrame({"email": EMAILS}), _cfg()),
    "passthrough": (
        pd.DataFrame({"email": EMAILS}),
        pd.DataFrame({"email": EMAILS}),
        _cfg(("email", "passthrough")),
    ),
    "hash_survivor": (
        pd.DataFrame({"email": EMAILS}),
        pd.DataFrame({"email": FAKE}),
        _cfg(("email", "hash")),
    ),
    "shuffle_full_identity": (
        pd.DataFrame({"email": EMAILS}),
        pd.DataFrame({"email": EMAILS}),
        _cfg(("email", "shuffle")),
    ),
    "constant_source": (
        pd.DataFrame({"email": ["a@b.com"] * 60}),
        pd.DataFrame({"email": ["a@b.com"] * 60}),
        _cfg(("email", "faker")),
    ),
    "nulls": (
        pd.DataFrame({"email": EMAILS[:50] + [None] * 50}),
        pd.DataFrame({"email": [None] * 10 + EMAILS[10:50] + [None] * 50}),
        _cfg(("email", "faker")),
    ),
    "row_count_mismatch": (
        pd.DataFrame({"email": EMAILS}),
        pd.DataFrame({"email": EMAILS[:60]}),
        _cfg(("email", "faker")),
    ),
    "configured_column_missing": (
        pd.DataFrame({"email": EMAILS}),
        pd.DataFrame({"email": EMAILS}),
        _cfg(("email", "faker"), ("ghost", "hash")),
    ),
    "plain_noop_mask": (
        pd.DataFrame({"code": [f"c{i}" for i in range(40)]}),
        pd.DataFrame({"code": [f"c{i}" for i in range(40)]}),
        _cfg(("code", "hash")),
    ),
}


@pytest.mark.parametrize("size", [7, 1000])
@pytest.mark.parametrize("name", list(FIXTURES))
def test_the_facts_checks_equal_the_resident_frame_checks(name: str, size: int, tmp_path: Path):
    src, out, config = FIXTURES[name]
    src_t, out_t, facts = _facts(src, out, size, tmp_path)
    assert _findings(facts, config) == check_residual_pii(
        {"t": out}, config, source_frames={"t": src}
    )
    assert policy_findings(config, src_t, out_t, facts) == check_policy_validation(
        {"t": src}, {"t": out}, config
    )


@pytest.mark.parametrize("name", list(FIXTURES))
def test_run_post_mask_reports_what_the_frame_checks_report(name: str):
    src, out, config = FIXTURES[name]
    report = run_post_mask({"t": src}, {"t": out}, config=config)
    residual = check_residual_pii({"t": out}, config, source_frames={"t": src})
    policy = check_policy_validation({"t": src}, {"t": out}, config)
    assert [f["severity"] for f in report["residual_pii"]] == [f.severity for f in residual]
    assert [f["message"] for f in report["residual_pii"]] == [f.message for f in residual]
    assert [f["severity"] for f in report["policy_validation"]] == [f.severity for f in policy]
    assert [f["message"] for f in report["policy_validation"]] == [f.message for f in policy]


def test_a_table_without_a_source_gets_the_detector_findings_only(tmp_path: Path):
    _src, out, config = FIXTURES["unconfigured"]
    _s, _o, facts = _facts(None, out, 7, tmp_path)
    (finding,) = _findings(facts, config)
    assert finding.source_compared is False and finding.severity == "warning"
    assert (
        policy_findings(config, {}, {"t": from_table("t", pa.Table.from_pandas(out))}, facts) == []
    )


def test_a_column_near_min_rate_escalates_as_on_the_resident_path(tmp_path: Path):
    # 6 of 100 rows keep their source value: the 5% floor warns on a substitution strategy.
    out = EMAILS[:6] + FAKE[6:]
    src_df, out_df = pd.DataFrame({"email": EMAILS}), pd.DataFrame({"email": out})
    config = _cfg(("email", "faker"))
    src_t, out_t, facts = _facts(src_df, out_df, 7, tmp_path)
    (finding,) = _findings(facts, config)
    assert finding.severity == "warning"
    assert finding.source_identity_rate == 0.06
    assert [finding] == check_residual_pii({"t": out_df}, config, source_frames={"t": src_df})
    # A detector rate near its floor is a sum over batches, not an average of them.
    assert policy_findings(config, src_t, out_t, facts)[0].severity == "info"


def test_an_integer_column_holding_a_null_is_read_as_whole_numbers(tmp_path: Path):
    """pandas holds such a column as floats and Arrow as integers; both read as whole numbers."""
    zips = [10000 + i for i in range(20)]
    out = pa.table({"zip": pa.array([None, *zips[1:]], pa.int64())})
    src = pa.table({"zip": pa.array(zips, pa.int64())})
    config = _cfg(("zip", "faker"))
    src_t, out_t = from_table("t", src), from_table("t", out)
    facts = {"t": column_facts(src_t, out_t, ["zip"], scratch=tmp_path, memory_limit=LIMIT)}
    moved = _findings(facts, config)
    frame = check_residual_pii({"t": out.to_pandas()}, config, source_frames={"t": src.to_pandas()})
    assert [f.detector_id for f in moved] == ["us_zip"]
    assert [f.detector_id for f in frame] == ["us_zip"]


def test_the_runner_tables_entry_equals_the_frame_entry(tmp_path: Path):
    src, out, config = FIXTURES["partly_identical_faker"]
    from_frames = run_post_mask({"t": src}, {"t": out}, config=config)
    from_tables = run_post_mask_tables(
        {"t": from_table("t", pa.Table.from_pandas(src))},
        {"t": from_table("t", pa.Table.from_pandas(out))},
        config=config,
        keys=(),
        scratch=tmp_path,
        memory_limit=LIMIT,
    )
    for report in (from_frames, from_tables):
        report.pop("generated_at")
    assert from_frames == from_tables


def test_a_coded_error_in_the_facts_pass_propagates_as_the_same_object(
    monkeypatch: pytest.MonkeyPatch,
):
    error = FileAccessReadError("sources.t.path")

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise error

    # A frame's distinct counts are read from its cells, before the batch pass.
    monkeypatch.setattr(column_facts_module, "distinct_values", boom)
    src, out, config = FIXTURES["synthetic_faker"]
    with pytest.raises(FileAccessReadError) as info:
        run_post_mask({"t": src}, {"t": out}, config=config)
    assert info.value is error


def test_no_value_reaches_the_report_or_a_log_line(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    hits = [f"{CANARY}{i}@realmail.com" for i in range(40)]
    src, out = pd.DataFrame({"email": hits}), pd.DataFrame({"email": hits})
    config = _cfg(("email", "faker"))
    with caplog.at_level(logging.DEBUG):
        report = run_post_mask({"t": src}, {"t": out}, config=config)
    assert report["residual_pii"] and CANARY not in repr(report) and CANARY not in caplog.text

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError(f"duckdb failed on {CANARY}")

    monkeypatch.setattr(runner_module, "column_facts", boom)
    with caplog.at_level(logging.DEBUG):
        report = run_post_mask({"t": src}, {"t": out}, config=config)
    assert [(f["table"], f["severity"]) for f in report["residual_pii"]] == [("t", "error")]
    assert [f["severity"] for f in report["policy_validation"]] == ["error"]
    assert "RuntimeError" in report["residual_pii"][0]["message"]
    assert CANARY not in repr(report) and CANARY not in caplog.text


SSN = [f"{100 + i:03d}-45-{6000 + i}" for i in range(30)]


def _oracle(src: dict[str, pd.DataFrame], out: dict[str, pd.DataFrame], config: dict[str, Any]):
    return (
        [asdict(f) for f in check_residual_pii(out, config, source_frames=src)],
        [asdict(f) for f in check_policy_validation(src, out, config)],
    )


def _parity(src: dict[str, pd.DataFrame], out: dict[str, pd.DataFrame], config: dict[str, Any]):
    report = run_post_mask(src, out, config=config)
    residual, policy = _oracle(src, out, config)
    assert report["residual_pii"] == residual
    assert report["policy_validation"] == policy
    return report


def _two_tables(bad: pd.DataFrame) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    clean = pd.DataFrame({"email": EMAILS[:40], "ssn": SSN + [None] * 10})
    frames = {"bad": bad, "clean": clean.iloc[:40].reset_index(drop=True)}
    config = {
        "version": 2,
        "tables": [
            {"name": "bad", "columns": [{"name": "ssn", "strategy": "faker"}]},
            {"name": "clean", "columns": [{"name": "email", "strategy": "faker"}]},
        ],
    }
    return frames, config


BAD_COLUMNS = {
    "mixed_int_and_str": [10001, "10002", 10003, "x"] * 7 + [10005, 10006],
    "decimal_with_float": [Decimal("1.5"), 2.5, Decimal("3.5"), 4.5] * 7 + [1.0, 2.0],
    "set_cells": [{1, 2}, {3}] * 15,
}


@pytest.mark.parametrize("name", list(BAD_COLUMNS))
def test_one_unconvertible_column_leaves_every_other_finding_as_on_the_frame_checks(name: str):
    bad = pd.DataFrame({"ssn": SSN, "odd": BAD_COLUMNS[name]})
    frames, config = _two_tables(bad)
    report = _parity(frames, frames, config)
    # The unmasked ssn and the clean table's email are both reported, not an error row.
    assert {(f["table"], f["column"], f["severity"]) for f in report["residual_pii"]} >= {
        ("bad", "ssn", "fail"),
        ("clean", "email", "fail"),
    }
    assert "error" not in {f["severity"] for f in report["residual_pii"]}


def test_a_zip_column_of_mixed_int_and_str_is_compared_as_on_the_frame_checks():
    zips = [10000 + i if i % 3 else str(10000 + i) for i in range(60)]
    frame = pd.DataFrame({"email": EMAILS[:60], "zip": zips})
    config = _cfg(("email", "faker"), ("zip", "faker"))
    report = _parity({"t": frame}, {"t": frame}, config)
    assert ("zip", "fail") in {(f["column"], f["severity"]) for f in report["residual_pii"]}


@pytest.mark.parametrize(
    "cells",
    [
        pa.array([[1, 2], [3]] * 15, pa.list_(pa.int64())),
        pa.array([[("a", 1)], [("b", 2)]] * 15, pa.map_(pa.string(), pa.int64())),
    ],
    ids=["list", "map"],
)
def test_an_unconfigured_list_or_map_column_leaves_the_other_columns_findings(cells: pa.Array):
    frame = pa.table({"ssn": SSN, "cells": cells}).to_pandas()
    config = _cfg()
    report = _parity({"t": frame}, {"t": frame}, config)
    assert ("ssn", "fail") in {(f["column"], f["severity"]) for f in report["residual_pii"]}


def test_a_configured_list_column_is_compared_like_any_other():
    """List cells compare as lists on both paths, so a hash that left them unchanged fails."""
    frame = pa.table(
        {"ssn": SSN, "cells": pa.array([[1, 2], [3]] * 15, pa.list_(pa.int64()))}
    ).to_pandas()
    config = _cfg(("ssn", "faker"), ("cells", "hash"))
    report = run_post_mask({"t": frame}, {"t": frame}, config=config)
    by_column = {f["column"]: f for f in report["policy_validation"]}
    assert by_column["cells"]["severity"] == "fail"
    assert by_column["ssn"]["severity"] == "fail"
    assert ("ssn", "fail") in {(f["column"], f["severity"]) for f in report["residual_pii"]}


def test_a_table_whose_facts_fail_does_not_fail_the_other_table(monkeypatch: pytest.MonkeyPatch):
    frames, config = _two_tables(pd.DataFrame({"ssn": SSN}))
    real = runner_module.column_facts

    def facts(source: Any, output: Any, *args: Any, **kwargs: Any) -> Any:
        if output.name == "bad":
            raise RuntimeError(f"broke on {CANARY}")
        return real(source, output, *args, **kwargs)

    monkeypatch.setattr(runner_module, "column_facts", facts)
    report = run_post_mask(frames, frames, config=config)
    fails = {(f["table"], f["column"]) for f in report["residual_pii"] if f["severity"] == "fail"}
    assert ("clean", "email") in fails and {t for t, _ in fails} == {"clean"}
    errors = [f for f in report["residual_pii"] if f["severity"] == "error"]
    assert [f["table"] for f in errors] == ["bad"] and "RuntimeError" in errors[0]["message"]
    assert [(f["table"], f["severity"]) for f in report["policy_validation"]] == [
        ("bad", "error"),
        ("clean", "fail"),
    ]
    assert CANARY not in repr(report)


def test_a_mixed_dtype_two_table_run_equals_the_frame_checks():
    n = 60
    src = {
        "a": pd.DataFrame(
            {
                "email": EMAILS[:n],
                "age": pd.array(list(range(n)), "Int64"),
                "score": [float(i) if i % 7 else float("nan") for i in range(n)],
                "flag": [bool(i % 2) for i in range(n)],
                "seen": pd.date_range("2026-01-01", periods=n, tz="UTC"),
                "tier": pd.Categorical([f"t{i % 3}" for i in range(n)]),
            }
        ),
        "b": pd.DataFrame({"code": [f"c{i}" for i in range(n)], "n": list(range(n))}),
    }
    out = {k: v.copy() for k, v in src.items()}
    out["a"]["email"] = FAKE[:n]
    out["b"]["n"] = [i + 1 for i in range(n)]
    config = {
        "version": 2,
        "tables": [
            {"name": "a", "columns": [{"name": c, "strategy": "faker"} for c in src["a"].columns]},
            {"name": "b", "columns": [{"name": c, "strategy": "hash"} for c in src["b"].columns]},
        ],
    }
    _parity(src, out, config)


def test_run_post_mask_tables_refuses_a_memory_limit_above_the_cap(tmp_path: Path):
    t = {"t": from_table("t", pa.table({"c": ["a", "b"]}))}
    for limit in ("513MB", "2GB"):
        with pytest.raises(ValueError):
            run_post_mask_tables(t, t, config=_cfg(), keys=(), scratch=tmp_path, memory_limit=limit)
    run_post_mask_tables(t, t, config=_cfg(), keys=(), scratch=tmp_path, memory_limit="512MB")


def test_a_failed_source_comparison_is_an_error_finding_not_a_quiet_downgrade(
    monkeypatch: pytest.MonkeyPatch,
):
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError(f"compare failed on {CANARY}")

    monkeypatch.setattr(column_facts_module, "_add_identity", boom)
    frame = pd.DataFrame({"email": EMAILS})
    report = run_post_mask({"t": frame}, {"t": frame}, config=_cfg(("email", "faker")))
    (finding,) = report["residual_pii"]
    assert finding["severity"] == "error" and finding["source_compared"] is False
    assert "RuntimeError" in finding["message"] and CANARY not in repr(report)


def _distinct_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("distinct failed")

    # Both readers: the batch pass counts with DuckDB, a resident frame from its cells.
    monkeypatch.setattr(column_facts_module, "column_distinct", boom)
    monkeypatch.setattr(column_facts_module, "distinct_values", boom)


def test_a_failed_distinct_count_that_decides_the_grade_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
):
    """Full identity fails a varied source and is fine on a constant one, so an uncounted
    source is neither: the check reports that it could not decide, and keeps the rate."""
    _distinct_fails(monkeypatch)
    frame = pd.DataFrame({"email": EMAILS})
    report = run_post_mask({"t": frame}, {"t": frame}, config=_cfg(("email", "faker")))
    (finding,) = report["residual_pii"]
    assert finding["severity"] == "error" and finding["source_compared"] is True
    assert finding["source_identity_rate"] == 1.0 and "RuntimeError" in finding["message"]


def test_a_failed_distinct_count_that_cannot_change_the_grade_keeps_it(
    monkeypatch: pytest.MonkeyPatch,
):
    _distinct_fails(monkeypatch)
    src = pd.DataFrame({"email": EMAILS})
    out = pd.DataFrame({"email": FAKE})
    report = run_post_mask({"t": src}, {"t": out}, config=_cfg(("email", "faker")))
    (finding,) = report["residual_pii"]
    assert finding["severity"] == "info" and finding["source_identity_rate"] == 0.0


def test_a_column_converted_natively_on_one_side_only_still_compares_equal_values():
    zips = [10000 + i for i in range(60)]
    src = pd.DataFrame({"zip": zips})
    out = pd.DataFrame({"zip": pd.Series([*zips[:-1], "x"], dtype=object)})
    report = _parity({"t": src}, {"t": out}, _cfg(("zip", "faker")))
    (finding,) = report["residual_pii"]
    assert finding["severity"] == "fail" and finding["source_identity_rate"] > 0.9


def test_a_float_source_and_an_int_output_of_the_same_number_count_as_identical():
    zips = [10000 + i for i in range(60)]
    # The one str forces the text comparison on this column.
    src = pd.DataFrame({"zip": pd.Series([*map(float, zips), 99999.0])})
    out = pd.DataFrame({"zip": pd.Series([*zips, "x"], dtype=object)})
    report = _parity({"t": src}, {"t": out}, _cfg(("zip", "faker")))
    (finding,) = report["residual_pii"]
    assert finding["severity"] == "fail"
    assert finding["source_identity_rate"] == pytest.approx(60 / 61)


def test_a_decimal_and_a_float_of_the_same_number_count_as_identical():
    cells = [Decimal("1.50") if i % 2 else 2.25 for i in range(40)]
    src = pd.DataFrame({"email": EMAILS[:40], "amt": cells})
    out = pd.DataFrame(
        {"email": FAKE[:40], "amt": [1.5 if i % 2 else Decimal("2.250") for i in range(40)]}
    )
    report = _parity({"t": src}, {"t": out}, _cfg(("email", "faker"), ("amt", "hash")))
    finding = next(f for f in report["policy_validation"] if f["column"] == "amt")
    assert finding["bytes_identical"] is True and finding["severity"] == "fail"


def test_a_source_mostly_leaked_as_ints_from_a_float_column_is_still_a_fail():
    zips = [10000 + i for i in range(100)]
    src = pd.DataFrame({"zip": pd.Series([*map(float, zips[:99]), float("nan")])})
    leaked = [*zips[:60], *[f"Z{i}" for i in range(60, 99)], None]
    out = pd.DataFrame({"zip": pd.Series(leaked, dtype=object)})
    report = _parity({"t": src}, {"t": out}, _cfg(("zip", "faker")))
    (finding,) = report["residual_pii"]
    assert finding["severity"] == "fail"
    assert finding["source_identity_rate"] == pytest.approx(60 / 99)


def test_one_table_that_cannot_be_converted_does_not_hide_the_other(
    monkeypatch: pytest.MonkeyPatch,
):
    frames, config = _two_tables(pd.DataFrame({"ssn": SSN}))
    real = runner_module._frame_table

    def table(name: str, frame: Any, other: Any) -> Any:
        if name == "bad":
            raise RuntimeError(f"broke on {CANARY}")
        return real(name, frame, other)

    monkeypatch.setattr(runner_module, "_frame_table", table)
    report = run_post_mask(frames, frames, config=config)
    fails = {(f["table"], f["column"]) for f in report["residual_pii"] if f["severity"] == "fail"}
    assert ("clean", "email") in fails
    errors = [f for f in report["residual_pii"] if f["severity"] == "error"]
    assert [f["table"] for f in errors] == ["bad"] and "RuntimeError" in errors[0]["message"]
    assert CANARY not in repr(report)


def test_run_post_mask_tables_refuses_a_zero_memory_limit(tmp_path: Path):
    t = {"t": from_table("t", pa.table({"c": ["a", "b"]}))}
    for limit in ("0MB", "00MB"):
        with pytest.raises(ValueError, match="above zero") as caught:
            run_post_mask_tables(t, t, config=_cfg(), keys=(), scratch=tmp_path, memory_limit=limit)
        assert limit not in str(caught.value)


def test_a_failed_output_count_does_not_make_a_constant_source_escalate(
    monkeypatch: pytest.MonkeyPatch,
):
    # A resident frame counts source then output from its cells, one call per column.
    real = column_facts_module.distinct_values
    calls = {"n": 0}

    def second_fails(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("output count failed")
        return real(*args, **kwargs)

    monkeypatch.setattr(column_facts_module, "distinct_values", second_fails)
    frame = pd.DataFrame({"email": [EMAILS[0]] * 40})
    report = run_post_mask({"t": frame}, {"t": frame}, config=_cfg(("email", "faker")))
    (finding,) = report["residual_pii"]
    assert calls["n"] >= 2
    assert finding["source_compared"] is True
    assert finding["severity"] != "fail"


def test_a_float_source_with_nan_and_an_int_output_with_a_null_are_byte_identical():
    zips = [10000 + i for i in range(60)]
    src = pd.DataFrame({"zip": pd.Series([*map(float, zips), float("nan")])})
    out = pd.DataFrame({"zip": pd.Series([*zips, None], dtype=object)})
    report = _parity({"t": src}, {"t": out}, _cfg(("zip", "faker")))
    (finding,) = report["policy_validation"]
    assert finding["severity"] == "fail" and finding["bytes_identical"] is True


def test_a_float_source_and_an_int_output_with_one_different_number_are_not_identical():
    zips = [10000 + i for i in range(60)]
    src = pd.DataFrame({"zip": pd.Series([*map(float, zips), float("nan")])})
    out = pd.DataFrame({"zip": pd.Series([*zips[:-1], 99999, None], dtype=object)})
    report = _parity({"t": src}, {"t": out}, _cfg(("zip", "faker")))
    (finding,) = report["policy_validation"]
    assert finding["bytes_identical"] is False


_NULLS = [
    pytest.param(None, id="none"),
    pytest.param(float("nan"), id="float_nan"),
    pytest.param(pd.NA, id="pd_na"),
    pytest.param(pd.NaT, id="pd_nat"),
    pytest.param(np.datetime64("NaT"), id="numpy_nat"),
    pytest.param(Decimal("NaN"), id="decimal_nan"),
]


@pytest.mark.parametrize("null", _NULLS)
def test_every_null_family_is_not_comparable_on_the_text_fallback(null: object):
    # A stray int in a string column makes Arrow refuse it, so both sides ride the text fallback.
    values = [*SSN, 7, *([null] * 70)]
    src = pd.DataFrame({"ssn": pd.Series(values, dtype=object)})
    out = pd.DataFrame({"ssn": pd.Series(values, dtype=object)})
    report = _parity({"t": src}, {"t": out}, _cfg(("ssn", "faker")))
    (finding,) = report["residual_pii"]
    # Every comparable real value shipped unchanged: the nulls must not dilute the rate.
    assert finding["source_identity_rate"] == 1.0
    assert finding["severity"] == "fail"


def test_a_nullable_int_column_with_pd_na_keeps_the_identity_rate_of_the_real_values():
    src = pd.DataFrame({"ssn": pd.Series([*range(100, 130), *([pd.NA] * 70)], dtype="Int64")})
    out = pd.DataFrame({"ssn": pd.Series([*range(100, 130), *([pd.NA] * 70)], dtype=object)})
    out.loc[0, "ssn"] = "x"  # one text cell: Arrow refuses the object side, so both go to text
    report = _parity({"t": src}, {"t": out}, _cfg(("ssn", "faker")))
    assert report["policy_validation"] == _oracle({"t": src}, {"t": out}, _cfg(("ssn", "faker")))[1]


def test_an_object_column_with_nat_keeps_the_identity_rate_of_the_real_values():
    values = [*SSN, 7, *([pd.NaT] * 70)]
    src = pd.DataFrame({"ssn": pd.Series(values, dtype=object)})
    out = pd.DataFrame({"ssn": pd.Series(values, dtype=object)})
    report = _parity({"t": src}, {"t": out}, _cfg(("ssn", "faker")))
    assert report["residual_pii"][0]["source_identity_rate"] == 1.0


def _short_source(table: pa.Table) -> TableBatches:
    """Declares `table`'s rows but reads back only the first one (a source that may drop rows,
    so the row-count check does not refuse it)."""
    full = from_table("t", table)

    def read(columns: Sequence[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        for batch in full.read(columns, batch_rows):
            yield batch.slice(0, 1)
            return

    return replace(full, read=read, drops_rows=True)


def test_output_rows_past_a_short_source_are_still_inspected(tmp_path: Path):
    # The second output date is year 10000, which pandas cannot hold: the check must fail closed
    # on it even though the source stream ended after one row.
    day = pa.array([19000, 2_932_897], pa.date32())
    src = pa.table({"d": pa.array([19000, 19001], pa.date32())})
    out = pa.table({"d": day})
    report = run_post_mask_tables(
        {"t": _short_source(src)},
        {"t": from_table("t", out)},
        config=_cfg(("d", "hash")),
        keys=(),
        scratch=tmp_path,
        memory_limit=LIMIT,
    )
    assert report["error_count"] >= 1
    assert any(f["column"] == "d" and f["severity"] == "error" for f in report["residual_pii"])


def _days_list(days: list[int]) -> pa.Array:
    return pa.ListArray.from_arrays(
        list(range(len(days) + 1)), pa.array(days, pa.int32()).cast(pa.date32())
    )


def test_an_unreadable_output_date_before_the_source_ends_stays_reported(tmp_path: Path):
    # The unreadable value comes first, then the source stream ends early. The length mismatch
    # must not erase the inspection failure: both stay on the column's facts and the gate still
    # raises its unconditional error.
    from decoy_engine import reasons

    # A date inside a list is never widened, so the output still cannot be read.
    src = pa.table({"d": _days_list([19000, 19001, 19002])})
    out = pa.table({"d": _days_list([2_932_897, 19001, 19002])})
    facts = column_facts(
        _short_source(src),
        from_table("t", out),
        ["d"],
        scratch=tmp_path,
        memory_limit=LIMIT,
    )["d"]
    assert facts.identity_error == reasons.runtime.POSTMASK_SOURCE_LENGTH_MISMATCH
    assert facts.distinct_error == reasons.runtime.POSTMASK_COLUMN_NOT_INSPECTABLE
    report = run_post_mask_tables(
        {"t": _short_source(src)},
        {"t": from_table("t", out)},
        config=_cfg(("d", "hash")),
        keys=(),
        scratch=tmp_path,
        memory_limit=LIMIT,
    )
    assert any(
        f["column"] == "d"
        and f["severity"] == "error"
        and reasons.runtime.POSTMASK_COLUMN_NOT_INSPECTABLE in f["message"]
        for f in report["residual_pii"]
    )


def test_a_failed_distinct_count_does_not_hide_the_inspection_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    # All three failures land on one column: an unreadable output value, a source that ends
    # early, and an uncoded error from the distinct count. The inspection code must win on the
    # facts, so the gate still raises its unconditional error.
    from decoy_engine import reasons
    from decoy_engine.verification.postmask import _column_facts

    monkeypatch.setattr(_column_facts, "_distinct_or_error", lambda *a, **k: (0, "RuntimeError"))
    # A date inside a list is never widened, so the output still cannot be read.
    src = pa.table({"d": _days_list([19000, 19001, 19002])})
    out = pa.table({"d": _days_list([2_932_897, 19001, 19002])})
    facts = column_facts(
        _short_source(src),
        from_table("t", out),
        ["d"],
        scratch=tmp_path,
        memory_limit=LIMIT,
    )["d"]
    assert facts.identity_error == reasons.runtime.POSTMASK_SOURCE_LENGTH_MISMATCH
    assert facts.distinct_error == reasons.runtime.POSTMASK_COLUMN_NOT_INSPECTABLE
    report = run_post_mask_tables(
        {"t": _short_source(src)},
        {"t": from_table("t", out)},
        config=_cfg(("d", "hash")),
        keys=(),
        scratch=tmp_path,
        memory_limit=LIMIT,
    )
    assert any(
        f["column"] == "d"
        and f["severity"] == "error"
        and reasons.runtime.POSTMASK_COLUMN_NOT_INSPECTABLE in f["message"]
        for f in report["residual_pii"]
    )


def test_a_source_that_reads_short_marks_identity_unavailable(tmp_path: Path):
    src = pa.table({"e": ["a@x.com", "b@x.com"]})
    out = pa.table({"e": ["a@x.com", "c@x.com"]})
    facts = column_facts(
        _short_source(src),
        from_table("t", out),
        ["e"],
        scratch=tmp_path,
        memory_limit=LIMIT,
    )["e"]
    assert facts.identity_error is not None
    assert facts.comparable_rows == 0 and not facts.bytes_identical


def test_a_short_source_fails_every_compared_column_with_its_own_code_and_inspects_the_rest(
    tmp_path: Path,
):
    from decoy_engine import reasons

    emails = [f"user{i}@realmail.com" for i in range(60)]
    src = pa.table({"e": emails, "n": list(range(60))})
    out = pa.table({"e": emails, "n": list(range(60))})
    facts = column_facts(
        _short_source(src),
        from_table("t", out),
        ["e", "n"],
        scratch=tmp_path,
        memory_limit=LIMIT,
    )
    for column in ("e", "n"):
        assert facts[column].identity_error == reasons.runtime.POSTMASK_SOURCE_LENGTH_MISMATCH
        assert facts[column].comparable_rows == 0 and not facts[column].bytes_identical
    # The output rows past the end of the source stream still reach the detectors.
    assert facts["e"].detectors


def _stored_index_table(case: str) -> tuple[pa.Table, list[tuple[str, str]]]:
    emails = [f"user{i}@realmail.com" for i in range(20)]
    others = [f"person{i}@othermail.com" for i in range(20)]
    if case == "named":
        frame = pd.DataFrame({"email": emails, "n": range(20)}).set_index("email")
        columns = [("email", "redact")]
    elif case == "unnamed":
        frame = pd.DataFrame({"n": range(20)}, index=pd.Index(emails))
        columns = [("__index_level_0__", "redact")]
    else:
        # An index and a data column both called "email": Arrow keeps two distinct fields.
        frame = pd.DataFrame({"email": emails}, index=pd.Index(others, name="email"))
        columns = [("email", "redact"), ("__index_level_0__", "redact")]
    return pa.Table.from_pandas(frame), columns


@pytest.mark.parametrize("case", ["named", "unnamed", "collision"])
def test_a_stored_index_gets_the_same_verdict_on_the_resident_and_batch_gates(
    case: str, tmp_path: Path
):
    from decoy_engine.execution.pipeline.post_scan._sources import GateSources
    from decoy_engine.execution.pipeline.post_scan._suite import suite_frames

    table, columns = _stored_index_table(case)
    config = _cfg(*columns)
    src_frames, out_frames = suite_frames({"t": table}, {"t": table}, ["t"], GateSources.table)
    # Every physical field is a plain column under its own name, so the resident gate sees the
    # column set the batch gate reads.
    assert list(out_frames["t"].columns) == table.schema.names
    resident = run_post_mask(src_frames, out_frames, config=config)
    batch = run_post_mask_tables(
        {"t": from_table("t", table)},
        {"t": from_table("t", table)},
        config=config,
        keys=(),
        scratch=tmp_path,
        memory_limit=LIMIT,
    )
    for report in (resident, batch):
        report.pop("generated_at")
    assert resident["fail_count"] == batch["fail_count"] >= len(columns)
    assert resident["residual_pii"] == batch["residual_pii"]
    failed = {f["column"] for f in batch["residual_pii"] if f["severity"] == "fail"}
    assert failed == {c for c, _ in columns}


@pytest.mark.parametrize("arrow_type", [pa.int64(), pa.uint64()])
def test_big_nullable_integers_get_the_same_verdict_on_the_resident_and_batch_gates(
    arrow_type: pa.DataType, tmp_path: Path
):
    from decoy_engine.execution.pipeline.post_scan._sources import GateSources
    from decoy_engine.execution.pipeline.post_scan._suite import suite_frames

    big = 2**53
    src = pa.table({"n": pa.array([big, big + 2, None], arrow_type)})
    out = pa.table({"n": pa.array([big + 1, big + 2, None], arrow_type)})
    config = _cfg(("n", "redact"))
    src_frames, out_frames = suite_frames({"t": src}, {"t": out}, ["t"], GateSources.table)
    resident = run_post_mask(src_frames, out_frames, config=config)
    batch = run_post_mask_tables(
        {"t": from_table("t", src)},
        {"t": from_table("t", out)},
        config=config,
        keys=(),
        scratch=tmp_path,
        memory_limit=LIMIT,
    )
    for report in (resident, batch):
        report.pop("generated_at")
    assert resident == batch
    # Compared exactly, the columns differ in one row, so they are not byte-identical.
    facts = column_facts(
        from_table("t", src), from_table("t", out), ["n"], scratch=tmp_path, memory_limit=LIMIT
    )["n"]
    assert not facts.bytes_identical
    assert (out_frames["t"]["n"].astype(object).dropna().tolist()) == [big + 1, big + 2]
