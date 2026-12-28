"""Own-row leak check, pipeline level: REMAP scratch frames and rows dropped by quarantine.

The leakage scan counts each delivered row against its own source row. Two ways that goes wrong
are pinned here: an orphan-remap scratch frame must not change what the scan reads, and the
source must stay aligned with the delivered rows through quarantine.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies._date_shift import DateShiftStrategyHandler
from decoy_engine.execution._strategies._faker import FakerStrategyHandler
from tests._declared_schema import declare_rest

_GOOD_CARD = "4111111111111111"
_BAD_CARD = "4532015112830367"  # fails the luhn check, so quarantine drops the row


def _quality_codes(result: Any, key: str) -> list[Any]:
    return [
        w for w in result.quality_metrics["quality_summary"]["quality_warnings"] if key in w["code"]
    ]


def _failed(result: Any) -> list[str]:
    return [c["code"] for c in result.quality_metrics["failed_checks"]]


# --- REMAP: the parent handler also runs on a scratch frame of orphan keys ---------------------


def _remap_job(
    tmp_path: Path, orphans: int, *, parent_when: bool = False
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    parent = pa.table(
        {
            "id": pa.array(["2020-01-10", "2020-02-11", "2020-03-12"]),
            "g": pa.array(["go", "go", "skip"]),
        }
    )
    child = pa.table(
        {
            "pid": pa.array(
                ["2020-01-10", "2020-02-11", *[f"2021-0{i + 1}-15" for i in range(orphans)]]
            )
        }
    )
    pq.write_table(parent, tmp_path / "parent.parquet")
    pq.write_table(child, tmp_path / "child.parquet")

    def date_col(name: str, **extra: Any) -> dict[str, Any]:
        return {
            "name": name,
            "strategy": "date_shift",
            "namespace": "fk_ns",
            "provider_config": {"date_format": "%Y-%m-%d", "min_days": 1, "max_days": 30},
            **extra,
        }

    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            t: {"type": "file", "path": str(tmp_path / f"{t}.parquet"), "format": "parquet"}
            for t in ("parent", "child")
        },
        "targets": {
            t: {"type": "file", "path": str(tmp_path / f"{t}.out.parquet"), "format": "parquet"}
            for t in ("parent", "child")
        },
        "tables": [
            {
                "name": "parent",
                "columns": [
                    date_col("id", **({"when": "g == 'go'"} if parent_when else {})),
                    {"name": "g", "strategy": "passthrough"},
                ],
            },
            {
                "name": "child",
                # A child under a gated parent key has to say that it follows the parent.
                "columns": [
                    {"name": "pid", "strategy": "from_parent"} if parent_when else date_col("pid")
                ],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["pid"]}],
                "orphan_policy": "remap",
                "namespace": "fk_ns",
            }
        ],
    }
    cfg = PipelineConfig.model_validate(declare_rest(raw)).model_dump()
    return cfg, {"parent": parent, "child": child}


def _run(cfg: dict[str, Any], sources: dict[str, pa.Table]) -> Any:
    return run_pipeline(cfg, sources, engine_version="own-rows", post_validation=True)


@pytest.mark.parametrize("orphans", [2, 3])
def test_orphan_remap_runs_a_date_shift_parent_and_the_check_still_reads_it(
    tmp_path: Path, orphans: int
) -> None:
    result = _run(*_remap_job(tmp_path, orphans))
    assert not _quality_codes(result, reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED)
    assert not _quality_codes(result, reasons.warning.SOURCE_VALUE_LEAK)


def test_a_parent_left_unchanged_is_still_reported_with_three_orphans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    keep_source(monkeypatch, DateShiftStrategyHandler)
    result = _run(*_remap_job(tmp_path, 3))
    leaks = [
        w for w in _quality_codes(result, reasons.warning.SOURCE_VALUE_LEAK) if w["column"] == "id"
    ]
    assert [w["detail"]["leaked_count"] for w in leaks] == [3]


def test_a_gated_parent_takes_the_value_set_path_with_orphan_remap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The parent is gated, so the scan does not row-judge it. The rows the gate skipped keep
    # their source value, which the value-set check reports; no warning-only skip is emitted.
    keep_source(monkeypatch, DateShiftStrategyHandler)
    result = _run(*_remap_job(tmp_path, 3, parent_when=True))
    assert [
        w for w in _quality_codes(result, reasons.warning.SOURCE_VALUE_LEAK) if w["column"] == "id"
    ]
    assert not _quality_codes(result, reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED)


def keep_source(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    """Run the real handler (it records its rows), then put the source cells back."""
    real = handler.run

    def run(self: Any, df: Any, column: str, plan: Any, ctx: Any) -> Any:
        before = df[column].copy()
        out, warnings = real(self, df, column, plan, ctx)
        out[column] = before
        return out, warnings

    monkeypatch.setattr(handler, "run", run)


# --- Quarantine runs after the handlers: the mask and the source drop the same rows ------------

_ROWS = 60


def _quarantine_job(
    tmp_path: Path, bad_rows: set[int], *, gated: bool = False
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    src = pa.table(
        {
            "name": pa.array([f"N{i}" for i in range(_ROWS)]),
            "cc": pa.array([_BAD_CARD if i in bad_rows else _GOOD_CARD for i in range(_ROWS)]),
            "grp": pa.array(["go"] * (_ROWS - 5) + ["skip"] * 5),
        }
    )
    pq.write_table(src, tmp_path / "t.parquet")
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            "t": {"type": "file", "path": str(tmp_path / "t.parquet"), "format": "parquet"}
        },
        "targets": {
            "t": {"type": "file", "path": str(tmp_path / "t.out.parquet"), "format": "parquet"}
        },
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "name",
                        "strategy": "faker",
                        "provider": "person_first_name",
                        "deterministic": True,
                        "namespace": "ns",
                        **({"when": "grp == 'go'"} if gated else {}),
                    },
                    {"name": "cc", "strategy": "passthrough"},
                    {"name": "grp", "strategy": "passthrough"},
                ],
            }
        ],
        "validators": [{"name": "luhn", "columns": {"t": ["cc"]}}],
        "quarantine": {
            "enabled": True,
            "output_path": str(tmp_path / "quarantine.jsonl"),
            "triggers": ["validation_fail"],
        },
    }
    cfg = PipelineConfig.model_validate(declare_rest(raw)).model_dump()
    return cfg, {"t": src}


def _copy_rows(monkeypatch: pytest.MonkeyPatch, rows: set[int]) -> None:
    real = FakerStrategyHandler.run

    def run(self: Any, df: Any, column: str, plan: Any, ctx: Any) -> Any:
        before = df[column].copy()
        out, warnings = real(self, df, column, plan, ctx)
        for i in rows:
            out.iloc[i, out.columns.get_loc(column)] = before.iloc[i]
        return out, warnings

    monkeypatch.setattr(FakerStrategyHandler, "run", run)


def test_a_leak_that_only_shows_after_quarantine_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One copied row of 60 is under the 0.02 ratio; 20 other rows are quarantined, so the 40
    # delivered rows hold it at 1/40 = 0.025, over the ratio.
    _copy_rows(monkeypatch, {0})
    result = _run(*_quarantine_job(tmp_path, set(range(1, 21))))
    assert result.outputs["t"].num_rows == 40
    assert "leakage" in _failed(result)


def test_a_leak_that_quarantine_removed_is_not_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two copied rows of 60 would fail the ratio, but quarantine removed exactly those two.
    _copy_rows(monkeypatch, {0, 1})
    result = _run(*_quarantine_job(tmp_path, {0, 1}))
    assert result.outputs["t"].num_rows == 58
    assert "leakage" not in _failed(result)


def test_a_gated_column_takes_the_value_set_path_through_quarantine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The same job with a `when:` gate: the column is not row-judged, so copied cells fail the
    # value-set check, as on main.
    _copy_rows(monkeypatch, {0, 1})
    result = _run(*_quarantine_job(tmp_path, {0, 1}, gated=True))
    assert result.outputs["t"].num_rows == 58
    assert "leakage" in _failed(result)
    assert not _quality_codes(result, reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED)


# --- FK children: not row-judged, they take the value-set path as on main ------------------------


def test_a_child_of_a_preserved_parent_date_is_judged_by_value_set(
    tmp_path: Path,
) -> None:
    cfg, sources = _remap_job(tmp_path, 0)
    day = "2020-01-10"
    cfg["tables"][0]["columns"][0]["provider_config"]["preserve_values"] = [day]
    # The child cannot list the date itself, so the parent's rule as written is no option for it.
    cfg["tables"][1]["columns"] = [{"name": "pid", "strategy": "from_parent"}]
    sources["child"] = pa.table({"pid": [day] * 3})
    result = _run(cfg, sources)
    leaks = [
        w for w in _quality_codes(result, reasons.warning.SOURCE_VALUE_LEAK) if w["column"] == "pid"
    ]
    # Distinct values, as main counts them: a row-level path would report all three rows.
    assert [w["detail"]["leaked_count"] for w in leaks] == [1]
    assert not _quality_codes(result, reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED)


def test_an_integer_key_masked_to_email_text_is_clean_on_an_fk_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.unit.execution import test_c5c_a_nullable_int_faker as job

    seen: list[Any] = []

    def run_checked(cfg: dict[str, Any], sources: dict[str, pa.Table], **kw: Any) -> Any:
        seen.append(run_pipeline(cfg, sources, post_validation=True, **kw))
        return seen[-1]

    monkeypatch.setattr(job, "run_pipeline", run_checked)
    job._fk_child_job(tmp_path, [1, None, 3], [5, None, 7])
    [result] = seen
    assert "leakage" not in _failed(result)
    assert not [w for w in _quality_codes(result, "leak") if w["column"] == "pid"]
