"""A column the run renders with a declared `output_format` is compared value against value, on
every path that decides identity. All values are made up."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import compile_inverse, profile_descriptors
from decoy_engine.execution import run_pipeline, run_pipeline_isolated
from decoy_engine.execution._strategies._date_shift import DateShiftStrategyHandler
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.internal.cell_identity import IdentityFacts
from decoy_engine.profile import build_lazy_source
from decoy_engine.verification.postmask import (
    PostScanBlockedError,
    run_post_mask,
    run_post_mask_tables,
)
from decoy_engine.verification.postmask._kept import KeptRows
from decoy_engine.verification.postmask._stream_input import TableBatches, from_table
from decoy_engine.verification.postmask.policy_validation import check_policy_validation
from decoy_engine.verification.postmask.residual_pii import check_residual_pii

ROWS = 12
MDY = {"id": "date/strptime/v1", "format": "%m/%d/%Y"}
SAME = {"id": "date/strftime/v1", "format": "%m/%d/%Y"}
OTHER = {"id": "date/strftime/v1", "format": "%d.%m.%Y"}
DATES = [f"01/{1 + i:02d}/2020" for i in range(ROWS)]
INTEGER = {"id": "integer/ascii/v1", "signed": True, "bit_width": 64}


def _date_column(output: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "name": "d",
        "strategy": "date_shift",
        "namespace": "d",
        "provider_config": {"min_days": 1, "max_days": 9},
        "error_policy": "fail",
        "logical_type": "date",
        "parse_format": MDY,
        "output_format": output,
        **extra,
    }


def _config(folder: Path, column: dict[str, Any], linked: bool = False) -> dict[str, Any]:
    ids = [f"{100 + i}" for i in range(ROWS)]
    child = {"pid": ids, "d": DATES} if linked else {"d": DATES}
    tables: dict[str, Any] = {"t": ([column], child)}
    key = {
        "strategy": "hash",
        "namespace": "k",
        "error_policy": "fail",
        "logical_type": "integer",
        "parse_format": INTEGER,
    }
    if linked:
        tables = {
            "p": ([{"name": "id", **key}], {"id": ids}),
            "t": ([{"name": "pid", **key}, column], child),
        }
    for name, (_, texts) in tables.items():
        rows = [",".join(row) for row in zip(*texts.values(), strict=True)]
        (folder / f"{name}.csv").write_text("\n".join([",".join(texts), *rows]) + "\n")
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7},
        "post_scan": {"integrity": True},
        "sources": {
            n: {"type": "file", "format": "csv", "has_header": True, "path": f"{folder}/{n}.csv"}
            for n in tables
        },
        "tables": [{"name": n, "columns": c} for n, (c, _) in tables.items()],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": f"/dev/null.{n}"} for n in tables
        },
    }
    if linked:
        raw["relationships"] = [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "t", "columns": ["pid"]}],
                "orphan_policy": "preserve",
                "namespace": "k",
            }
        ]
    return PipelineConfig.model_validate(raw).model_dump()


def _run(config: dict[str, Any], **knobs: Any) -> Any:
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    return run_pipeline(config, sources, engine_version="contract", **knobs)


def _unshifted(monkeypatch: pytest.MonkeyPatch) -> None:
    """The mask does not fire: the handler hands its column back as it got it."""
    monkeypatch.setattr(DateShiftStrategyHandler, "run", lambda self, df, c, p, ctx: (df, []))


def _failed(report: dict[str, Any]) -> list[str]:
    return [f["column"] for f in report["policy_validation"] if f["severity"] == "fail"]


WAYS: dict[str, tuple[bool, dict[str, Any]]] = {
    # the frame comparison of a resident table
    "resident": (False, {"auto_chunk": False, "tuning": RunTuning(unified_slice=False)}),
    # the same, after collected chunks
    "collected-chunks": (False, {"auto_chunk_threshold_rows": 5, "chunk_size_rows": 4}),
    # the batch comparison of a staged sink
    "sequential-sink": (True, {"execution_mode": "sequential"}),
    "sequential-collected": (True, {"execution_mode": "sequential"}),
}


def _blocked(tmp_path: Path, way: str, output: dict[str, Any], **extra: Any) -> dict[str, Any]:
    linked, knobs = WAYS[way]
    config = _config(tmp_path, _date_column(output, **extra), linked)
    if way == "sequential-sink":
        knobs = {**knobs, "sink": ParquetTransactionalSink(tmp_path / "out")}
    with pytest.raises(PostScanBlockedError) as caught:
        _run(config, **knobs)
    assert not list((tmp_path / "out").glob("*.parquet"))
    return caught.value.report


@pytest.mark.parametrize(
    ("way", "output"),
    [
        ("resident", SAME),
        ("resident", OTHER),
        ("collected-chunks", SAME),
        ("collected-chunks", OTHER),
        ("sequential-sink", SAME),
        ("sequential-sink", OTHER),
        # Still compared as text until the route hands over its rows.
        ("sequential-collected", SAME),
    ],
)
def test_an_unchanged_date_blocks_whatever_it_is_rendered_as(
    way: str, output: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _unshifted(monkeypatch)

    assert _failed(_blocked(tmp_path, way, output)) == ["d"]


@pytest.mark.parametrize("way", ["resident", "collected-chunks", "sequential-sink"])
def test_each_path_reads_the_output_back_through_the_contract(
    way: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mutation: with the read-back taken away the unchanged date is published again."""
    from decoy_engine.verification.postmask._contracts import OutputContract

    _unshifted(monkeypatch)
    monkeypatch.setattr(OutputContract, "sides", lambda self, src, out: (src, out))
    linked, knobs = WAYS[way]
    config = _config(tmp_path, _date_column(OTHER), linked)
    if way == "sequential-sink":
        knobs = {**knobs, "sink": ParquetTransactionalSink(tmp_path / "out")}

    _run(config, **knobs)


def _frames(source: list[Any], output: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    return (
        {"t": pd.DataFrame({"d": pd.Series(source, dtype=object)})},
        {"t": pd.DataFrame({"d": pd.Series(output, dtype=object)})},
    )


def _frame_config(output: dict[str, Any], logical: str = "date", **extra: Any) -> dict[str, Any]:
    column = {"name": "d", "strategy": "date_shift", "logical_type": logical, **extra}
    return {"tables": [{"name": "t", "columns": [{**column, "output_format": output}]}]}


def test_the_standalone_checks_use_the_contract() -> None:
    dates = [dt.date(2020, 1, 1 + i) for i in range(ROWS)]
    source, output = _frames(dates, [d.strftime("%d.%m.%Y") for d in dates])
    config = _frame_config(OTHER)

    (finding,) = check_policy_validation(source, output, config, source_is_raw=False)
    assert (finding.severity, finding.bytes_identical) == ("fail", True)
    residual = check_residual_pii(output, config, source_frames=source, source_is_raw=False)
    assert all(r.severity == "fail" for r in residual if r.detector_id)


def test_a_changed_date_that_reads_like_its_source_text_is_not_unchanged() -> None:
    """2 January read day first, 1 February written month first: both spell 02/01."""
    before = [dt.date(2020, 1, 2), dt.date(2021, 1, 2)]
    after = ["02/01/2020", "02/01/2021"]
    source, output = _frames(before, after)

    (finding,) = check_policy_validation(source, output, _frame_config(SAME), source_is_raw=False)

    assert (finding.severity, finding.bytes_identical) == ("info", False)


def test_a_source_the_output_format_cannot_hold_is_not_rendered() -> None:
    source = {"t": pd.DataFrame({"d": pd.Series([123456789, 987654321], dtype="int64")})}
    output = {"t": pd.DataFrame({"d": pd.Series(["000001", "000002"], dtype=object)})}
    narrow = {
        "id": "integer/zero-pad/v1",
        "width": 6,
        "width_unit": "code_points",
        "signed": True,
        "bit_width": 64,
    }

    (finding,) = check_policy_validation(
        source, output, _frame_config(narrow, "integer"), source_is_raw=False
    )

    assert finding.severity == "info"


def test_a_cell_the_formatter_would_not_write_is_a_failed_check() -> None:
    source = {"t": pd.DataFrame({"d": pd.Series([3, 4], dtype="int64")})}
    output = {"t": pd.DataFrame({"d": pd.Series(["3", "4"], dtype=object)})}
    padded = {
        "id": "integer/zero-pad/v1",
        "width": 6,
        "width_unit": "code_points",
        "signed": True,
        "bit_width": 64,
    }

    (finding,) = check_policy_validation(
        source, output, _frame_config(padded, "integer"), source_is_raw=False
    )

    assert finding.severity == "error"


def test_a_null_stays_null() -> None:
    source = {"t": pd.DataFrame({"d": pd.Series([dt.date(2020, 1, 1), None], dtype=object)})}
    output = {"t": pd.DataFrame({"d": pd.Series(["01.01.2020", None], dtype=object)})}

    (finding,) = check_policy_validation(source, output, _frame_config(OTHER), source_is_raw=False)

    assert (finding.severity, finding.bytes_identical) == ("info", True)


def test_the_inverse_takes_only_the_exact_form() -> None:
    padded = compile_inverse(
        {
            "id": "integer/zero-pad/v1",
            "width": 6,
            "width_unit": "code_points",
            "signed": True,
            "bit_width": 64,
        }
    )
    assert padded("000003") == 3
    for other in ("3", "0000003", " 00003"):
        with pytest.raises(ValueError):
            padded(other)
    assert compile_inverse(OTHER)("02.01.2020") == dt.date(2020, 1, 2)
    with pytest.raises(ValueError):
        compile_inverse(OTHER)("2.1.2020")


def _published(dates: list[str]) -> TableBatches:
    table = pa.table({"d": pa.array(dates)})
    return TableBatches(
        "t", table.schema, table.num_rows, lambda columns, rows: iter(table.to_batches())
    )


@pytest.mark.parametrize("mutated", [False, True], ids=["contract", "mutation"])
def test_the_rows_a_condition_selects_and_the_strict_survivors_read_the_output_back(
    mutated: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.verification.postmask import _kept
    from decoy_engine.verification.postmask._contracts import OutputContract, output_contracts

    if mutated:
        monkeypatch.setattr(OutputContract, "sides", lambda self, src, out: (src, out))
    dates = [dt.date(2020, 1, 1 + i) for i in range(4)]
    typed = pa.table({"d": pa.array(dates)})
    source = TableBatches("t", typed.schema, 4, lambda c, n: iter(typed.to_batches()))
    contracts = output_contracts(_frame_config(OTHER))["t"]
    output = _published([d.strftime("%d.%m.%Y") for d in dates])
    output = _kept.rows_of(
        TableBatches("t", output.schema, 4, output.read, contracts=contracts),
        "d",
        np.ones(4, dtype=bool),
    )

    found = _kept._survivor(source, output, "d", SimpleNamespace(spans=None))  # type: ignore[arg-type]

    # The published cells are what the detector reads: four European dates, all left as they were.
    assert (found is None) if mutated else (found.detector_id, found.hits) == ("eu_date", 4)


def test_a_conditional_column_is_judged_on_its_selected_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dates = [dt.date(2020, 1, 1 + i) for i in range(ROWS)]
    source = {
        "t": pd.DataFrame(
            {"d": pd.Series(dates, dtype=object), "k": ["yes"] * (ROWS // 2) + ["no"] * (ROWS // 2)}
        )
    }
    output = {
        "t": pd.DataFrame(
            {
                "d": pd.Series([d.strftime("%d.%m.%Y") for d in dates], dtype=object),
                "k": source["t"]["k"],
            }
        )
    }
    config = _frame_config(OTHER, when="k == 'yes'", provider_config={})

    report = run_post_mask(source, output, config=config)

    assert _failed(report) == ["d"]


ZEROS = {
    "id": "integer/zero-pad/v1",
    "width": 6,
    "width_unit": "code_points",
    "signed": True,
    "bit_width": 64,
}


def _text_source(output: list[str]) -> list[Any]:
    source = {"t": pd.DataFrame({"d": pd.Series(["3", "4"], dtype=object)})}
    published = {"t": pd.DataFrame({"d": pd.Series(output, dtype=object)})}
    config = _frame_config(ZEROS, "integer", parse_format=INTEGER)
    return check_policy_validation(source, published, config)


def test_a_source_held_as_text_is_parsed_before_it_is_compared() -> None:
    (unchanged,) = _text_source(["000003", "000004"])
    (malformed,) = _text_source(["7", "8"])

    assert (unchanged.severity, unchanged.bytes_identical) == ("fail", True)
    assert malformed.severity == "error"


def _preserved() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    dates = [dt.date(2020, 1, 1), dt.date(2020, 1, 2)] * 6
    source, output = _frames(dates, [d.strftime("%d.%m.%Y") for d in dates])
    source = {"t": source["t"].rename(columns={"d": "date_of_birth"})}
    output = {"t": output["t"].rename(columns={"d": "date_of_birth"})}
    config = _frame_config(OTHER, provider_config={"preserve_values": ["2020-01-01", "2020-01-02"]})
    config["tables"][0]["columns"][0]["name"] = "date_of_birth"
    return source, output, config


def test_preserved_dates_do_not_fail_the_standalone_checks() -> None:
    source, output, config = _preserved()

    (policy,) = check_policy_validation(source, output, config, source_is_raw=False)
    residual = check_residual_pii(output, config, source_frames=source, source_is_raw=False)

    assert policy.severity == "info"
    assert [r.severity for r in residual if r.severity in ("fail", "error")] == []


def test_a_detector_still_counts_the_published_cells() -> None:
    source, output, config = _preserved()
    config["tables"][0]["columns"][0]["provider_config"] = {}

    (finding,) = check_residual_pii(output, config, source_frames=source, source_is_raw=False)

    assert (finding.detector_id, finding.severity) == ("eu_date", "fail")
    assert finding.match_rate == 1.0


@pytest.mark.parametrize("sources", [False, True], ids=["no-source", "rows-differ"])
def test_the_published_form_is_checked_without_a_paired_source(sources: bool) -> None:
    source, output = _frames([dt.date(2020, 1, 1)] * 3, ["7", "8"])
    config = _frame_config(ZEROS, "integer")

    residual = check_residual_pii(
        output, config, source_frames=source if sources else None, source_is_raw=False
    )

    assert [r.severity for r in residual] == ["error"]
    if sources:
        (policy,) = check_policy_validation(source, output, config, source_is_raw=False)
        assert policy.severity == "error"


def test_the_report_checks_the_form_of_a_column_without_a_source() -> None:
    _, output = _frames([1, 2], ["7", "8"])
    source = {"t": pd.DataFrame({"other": [1, 2]})}

    report = run_post_mask(source, output, config=_frame_config(ZEROS, "integer"))

    assert [r["severity"] for r in report["residual_pii"]] == ["error"]


def test_identity_cached_before_the_contract_is_not_used(tmp_path: Path) -> None:
    dates = [dt.date(2020, 1, 1 + i) for i in range(ROWS)]
    source = from_table("t", pa.table({"d": pa.array(dates)}))
    published = from_table("t", pa.table({"d": [d.strftime("%d.%m.%Y") for d in dates]}))
    stale = replace(published, identity={"d": IdentityFacts(ROWS, 0, False)})

    report = run_post_mask_tables(
        {"t": source},
        {"t": stale},
        config=_frame_config(OTHER),
        keys=(),
        source_is_raw=False,
        scratch=tmp_path,
        memory_limit="256MB",
    )

    assert _failed(report) == ["d"]


@pytest.mark.parametrize("mutated", [False, True], ids=["contract", "mutation"])
def test_the_selected_rows_are_judged_apart_from_the_whole_column(
    mutated: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rows left on purpose differ from their source here, so the whole column does too; only
    the selected rows, read back through the contract, show that the mask did not fire."""
    from decoy_engine.verification.postmask._contracts import OutputContract

    if mutated:
        monkeypatch.setattr(OutputContract, "sides", lambda self, src, out: (src, out))
    dates = [dt.date(2020, 1, 1 + i) for i in range(ROWS)]
    selected = np.arange(ROWS) < ROWS // 2
    published = [
        (d if keep else d + dt.timedelta(days=40)).strftime("%d.%m.%Y")
        for d, keep in zip(dates, selected, strict=True)
    ]
    source, output = _frames(dates, published)
    kept = {("t", "d"): KeptRows.of(~selected, ~selected)}

    report = run_post_mask(source, output, config=_frame_config(OTHER), _kept=kept)

    assert (_failed(report) == []) is mutated


def test_the_isolated_child_reads_the_output_back(tmp_path: Path) -> None:
    """A width of one leaves every number as it is, so the child's run must be withheld."""
    column = {
        "name": "d",
        "strategy": "bucketize",
        "provider_config": {"width": 1},
        "error_policy": "fail",
        "logical_type": "integer",
        "parse_format": INTEGER,
        "output_format": ZEROS,
    }
    (tmp_path / "t.csv").write_text("d\n" + "".join(f"{10 + i}\n" for i in range(ROWS)))
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "post_scan": {"integrity": True},
        "sources": {
            "t": {"type": "file", "format": "csv", "has_header": True, "path": f"{tmp_path}/t.csv"}
        },
        "tables": [{"name": "t", "columns": [column]}],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "/dev/null"}},
    }
    config = PipelineConfig.model_validate(raw).model_dump()
    sources = {"t": pa.table({"d": [str(10 + i) for i in range(ROWS)]})}

    result = run_pipeline_isolated(
        config,
        sources,
        isolate=True,
        output_dir=tmp_path / "committed",
        engine_version="contract",
    )

    assert result.isolated is True
    assert result.outcome == "blocked", (result.error, result.reason)
    assert _failed(result.quality_metrics["post_scan_integrity"]) == ["d"]
    assert not (tmp_path / "committed").exists()


def test_preserved_dates_held_as_text_do_not_fail_the_standalone_checks() -> None:
    typed, output, config = _preserved()
    source = {"t": typed["t"].apply(lambda col: col.map(lambda d: d.strftime("%m/%d/%Y")))}
    config["tables"][0]["columns"][0]["parse_format"] = MDY

    (policy,) = check_policy_validation(source, output, config)
    residual = check_residual_pii(output, config, source_frames=source)

    assert policy.severity == "info"
    assert [r.severity for r in residual if r.severity in ("fail", "error")] == []


def test_dictionary_text_is_a_type_the_casting_refuses(tmp_path: Path) -> None:
    dates = [dt.date(2020, 1, 1 + i) for i in range(ROWS)]
    text = pa.array([d.strftime("%m/%d/%Y") for d in dates]).dictionary_encode()
    source = from_table("t", pa.table({"d": text}))
    output = from_table("t", pa.table({"d": [d.strftime("%d.%m.%Y") for d in dates]}))

    report = run_post_mask_tables(
        {"t": source},
        {"t": output},
        config=_frame_config(OTHER, parse_format=MDY),
        keys=(),
        scratch=tmp_path,
        memory_limit="256MB",
    )

    assert [f["severity"] for f in report["policy_validation"]] == ["error"]


def test_a_declared_word_of_a_binary_column_is_read_by_the_casting(tmp_path: Path) -> None:
    """The word is declared as hex and is also a valid packed number; the source holds its
    bytes, and the run reads them as no value."""
    packed = {"id": "cobol/comp-3/v1", "precision": 5, "scale": 0, "signed": True}
    words = {"id": "sentinel/exact/v1", "values": ["00000c"]}
    cells = [bytes.fromhex("00000c"), bytes.fromhex("12345c"), bytes.fromhex("00007c")]
    source = from_table("t", pa.table({"d": pa.array(cells, pa.binary())}))
    output = from_table("t", pa.table({"d": pa.array([None, "12345", "7"])}))
    plain = {"id": "decimal/plain/v1", "precision": 5, "scale": 0}
    config = _frame_config(plain, "decimal", parse_format=packed, sentinel_to_null=words)

    report = run_post_mask_tables(
        {"t": source},
        {"t": output},
        config=config,
        keys=(),
        scratch=tmp_path,
        memory_limit="256MB",
    )

    assert _failed(report) == ["d"]


def test_a_padded_string_left_unchanged_is_found_where_the_source_is_compared_as_written() -> None:
    source, output = _frames(["AB", "CD"], ["  AB", "  CD"])
    padded = {"id": "string/exact/v1", "width": 4, "width_unit": "code_points", "align": "right"}
    config = _frame_config(padded, "string", parse_format={"id": "string/exact/v1"})

    report = run_post_mask(source, output, config=config, _source_as_written=True)

    assert _failed(report) == ["d"]


def test_fixed_size_binary_is_cast_as_the_run_casts_it(tmp_path: Path) -> None:
    packed = {"id": "cobol/comp-3/v1", "precision": 5, "scale": 0, "signed": True}
    cells = [bytes.fromhex("12345c"), bytes.fromhex("00007c")]
    source = from_table("t", pa.table({"d": pa.array(cells, pa.binary(3))}))
    output = from_table("t", pa.table({"d": pa.array(["12345", "7"])}))
    plain = {"id": "decimal/plain/v1", "precision": 5, "scale": 0}

    report = run_post_mask_tables(
        {"t": source},
        {"t": output},
        config=_frame_config(plain, "decimal", parse_format=packed),
        keys=(),
        scratch=tmp_path,
        memory_limit="256MB",
    )

    assert _failed(report) == ["d"]


def test_a_declared_word_of_a_string_column_does_not_hide_the_rows_left_as_they_were() -> None:
    source, output = _frames(["NA", "AB", "CD"], [None, "AB", "CD"])
    exact = {"id": "string/exact/v1"}
    words = {"id": "sentinel/exact/v1", "values": ["NA"]}
    config = _frame_config(exact, "string", parse_format=exact, sentinel_to_null=words)

    (policy,) = check_policy_validation(source, output, config)

    assert (policy.severity, policy.bytes_identical) == ("fail", True)


def test_a_constant_column_is_counted_on_the_typed_values() -> None:
    source, output = _frames(["10", "NA"], ["10", None])
    words = {"id": "sentinel/exact/v1", "values": ["NA"]}
    narrow = {"id": "integer/ascii/v1"}
    config = _frame_config(narrow, "integer", parse_format=INTEGER, sentinel_to_null=words)

    (policy,) = check_policy_validation(source, output, config)

    assert policy.severity == "info"


def test_a_column_the_casting_refuses_is_a_failed_check() -> None:
    source = {"t": pd.DataFrame({"d": pd.Series(["7", 8], dtype=object)})}
    output = {"t": pd.DataFrame({"d": pd.Series(["7", "8"], dtype=object)})}
    config = _frame_config(ZEROS, "integer", parse_format=INTEGER)

    (policy,) = check_policy_validation(source, output, config)
    residual = check_residual_pii(output, config, source_frames=source)

    assert policy.severity == "error"
    assert "error" in [r.severity for r in residual]


@pytest.mark.parametrize("way", ["resident", "collected-chunks", "sequential-sink"])
def test_a_run_never_casts_a_source_in_the_checks(
    way: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run hands the checks typed sources and says so."""
    from decoy_engine.verification.postmask import _typed_sources

    def cast(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a run's source was cast again by a check")

    monkeypatch.setattr(_typed_sources, "type_source_column", cast)
    _unshifted(monkeypatch)

    assert _failed(_blocked(tmp_path, way, OTHER)) == ["d"]
