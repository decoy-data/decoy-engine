"""Which sampled values may reach quality_summary.sampled_values."""

from __future__ import annotations

import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa

from decoy_engine.execution._adapter import ExecutionResult
from decoy_engine.plan._types import ColumnSeed, SeedEnvelope, TableSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry
from decoy_engine.validation.post import PostValidationRunner
from decoy_engine.validation.post._checks import SCANS


def _seed(strategy: str) -> ColumnSeed:
    return ColumnSeed(
        namespace="ns",
        strategy=strategy,
        provider="person_name",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=(),
        coherent_with=(),
    )


def _run(
    strategy: str,
    src: pa.Array,
    out: pa.Array,
    *,
    counts: dict[tuple[str, str], tuple[int, int]] | None = None,
    dropped: frozenset[str] | None = frozenset(),
    declared: Any = None,
) -> Any:
    plan = SimpleNamespace(
        seed_envelope=SeedEnvelope(
            job_seed=b"\x00" * 8,
            per_table=(("t", TableSeed(per_column=(("c", _seed(strategy)),), per_group=())),),
        ),
        declared_casting=declared,
    )
    result = ExecutionResult(outputs={"t": pa.table({"c": out})}, own_row_counts=counts or {})
    return PostValidationRunner().run(
        plan=plan,
        execution_result=result,
        sources={"t": pa.table({"c": src})},
        profile=SimpleNamespace(tables=()),
        registry=get_default_registry(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(bindings=()),
        config={
            "post_validation": True,
            "post_validation_skip": [n for n, _ in SCANS if n not in {"leakage", "sampled_values"}],
        },
        cast_dropped_tables=dropped,
    )


def _withheld(summary: Any) -> list[Any]:
    return [w for w in summary.quality_warnings if w.code == "sampled_values_withheld"]


def test_text_date_shift_with_zero_shift_fails_and_withholds_samples() -> None:
    days = pa.array(["2020-1-2"] * 3)
    summary = _run("date_shift", days, days, counts={("t", "c"): (3, 3)})
    assert "leakage" in summary.failed_checks
    assert summary.sampled_values == {}
    assert _withheld(summary)


def test_copied_typed_date_is_stripped_when_runner_is_called_directly() -> None:
    src = pa.array([datetime.date(2020, 1, 2), datetime.date(2020, 1, 3)], pa.date32())
    out = pa.array([datetime.date(2020, 1, 2), datetime.date(2020, 2, 9)], pa.date32())
    summary = _run("date_shift", src, out, counts={("t", "c"): (2, 1)})
    assert summary.sampled_values == {"t.c": [datetime.date(2020, 2, 9)]}


def test_table_with_a_cast_quarantined_row_withholds_its_samples() -> None:
    src = pa.array([datetime.date(2020, 1, 2), datetime.date(2020, 1, 3)], pa.date32())
    out = pa.array([datetime.date(2020, 1, 3), datetime.date(2020, 2, 9)], pa.date32())
    summary = _run("date_shift", src, out, counts={("t", "c"): (2, 0)}, dropped=frozenset({"t"}))
    assert summary.sampled_values == {}
    assert _withheld(summary)


def test_top_code_integer_written_as_text_is_withheld() -> None:
    summary = _run("top_code", pa.array([42, 7], pa.int64()), pa.array(["42", "7"]))
    assert "42" not in str(summary.sampled_values)
    assert summary.sampled_values == {}


def test_nested_struct_source_is_withheld_and_the_run_completes() -> None:
    kind = pa.struct([("k", pa.string())])
    col = pa.array([{"k": "a"}, {"k": "b"}], kind)
    summary = _run("nested", col, col)
    assert summary.sampled_values == {}
    assert _withheld(summary)


def test_typed_date_source_with_text_output_is_withheld() -> None:
    src = pa.array([datetime.date(2020, 1, 2)], pa.date32())
    summary = _run("date_shift", src, pa.array(["2020-01-02"]), counts={("t", "c"): (1, 1)})
    assert summary.sampled_values == {}
    assert _withheld(summary)


def test_fresh_text_strategy_keeps_samples_minus_source_values() -> None:
    summary = _run(
        "faker",
        pa.array(["Al", "Bo"]),
        pa.array(["Al", "Cy"]),
        counts={("t", "c"): (2, 1)},
    )
    assert summary.sampled_values == {"t.c": ["Cy"]}


def _padded_plan(tmp_path: Path, name: str = "c") -> Any:
    """A plan whose column `c` is declared string and published padded to 4 characters."""
    from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract
    from tests.acceptance._f06_support import column, config, validate, write_csv

    pad = {
        "id": "string/exact/v1",
        "width": 4,
        "width_unit": "code_points",
        "pad": " ",
        "align": "left",
    }
    cols = [
        column(
            name,
            logical_type="string",
            parse_format={"id": "string/exact/v1"},
            output_format=pad,
        )
    ]
    path = write_csv(tmp_path / "t.csv", [name], [["Al"]])
    return compile_declared_casting_contract(validate(config(cols, source_path=path, table="t")))


def test_public_runner_call_withholds_a_column_the_plan_renders(tmp_path: Path) -> None:
    # The caller passes no formatted-column argument: the runner reads it from the plan.
    summary = _run(
        "faker",
        pa.array(["Al", "Bo"]),
        pa.array(["Al  ", "Cy  "]),
        counts={("t", "c"): (2, 0)},
        declared=_padded_plan(tmp_path),
    )
    assert "Al  " not in str(summary.sampled_values)
    notes = _withheld(summary)
    assert len(notes) == 1
    assert notes[0].detail["reason"] == "output_formatted"


def test_old_call_without_cast_dropped_tables_works_on_a_plan_without_declared_casting() -> None:
    summary = _run(
        "faker",
        pa.array(["Al", "Bo"]),
        pa.array(["Cy", "Di"]),
        counts={("t", "c"): (2, 0)},
        dropped=None,
    )
    assert summary.sampled_values == {"t.c": ["Cy", "Di"]}


def test_missing_cast_dropped_tables_fails_closed_when_the_plan_declares_casting(
    tmp_path: Path,
) -> None:
    import pytest

    with pytest.raises(ValueError, match="cast_dropped_tables"):
        _run(
            "faker",
            pa.array(["Al"]),
            pa.array(["Cy  "]),
            counts={("t", "c"): (1, 0)},
            dropped=None,
            declared=_padded_plan(tmp_path),
        )


def test_missing_cast_dropped_tables_fails_closed_even_when_samples_are_skipped(
    tmp_path: Path,
) -> None:
    import pytest

    from decoy_engine.validation.post import PostValidationRunner

    plan = SimpleNamespace(
        seed_envelope=SeedEnvelope(job_seed=b"\x00" * 8, per_table=()),
        declared_casting=_padded_plan(tmp_path),
    )
    with pytest.raises(ValueError, match="cast_dropped_tables"):
        PostValidationRunner().run(
            plan=plan,  # type: ignore[arg-type]
            execution_result=ExecutionResult(outputs={}),
            sources={},
            profile=SimpleNamespace(tables=()),  # type: ignore[arg-type]
            registry=get_default_registry(),
            relationship_graph=RelationshipGraph(edges=(), ordering=()),
            namespace_registry=NamespaceRegistry(bindings=()),
            config={"post_validation": True, "post_validation_skip": ["sampled_values"]},
        )
