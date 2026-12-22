"""GEO-KEEP: the one place the acceptance package runs a job and reads rows back.

`deliver` runs one masked table through `run_pipeline` with post-validation on, and fails if the
product validation reported a failed check. `run_pipeline` is called nowhere else in this
package. The MASK-VALUE-KEYED `run_case` is not reused: its Rule A refuses any delivered value
that is some row's source value, and these cases need real city names on both sides.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

TABLE = "t"
ROUTES: dict[str, dict[str, Any]] = {
    "whole": {"execution_mode": "full_frame"},
    "sequential": {"execution_mode": "sequential"},
}
GROUP = ("city", "zip")


def group_columns(
    provider: str = "composite_city_state_zip",
    *,
    keep: bool = True,
    dtype: str = "string",
    extra: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """The YAML form of section 4.2: masked members carry `keep`, `state` is a passthrough column."""
    masked = ["city", "zip", *(["street_address"] if provider == "composite_address" else [])]
    config = {"keep": ["state"]} if keep else {}
    cols: list[dict[str, Any]] = []
    for name in masked:
        entry: dict[str, Any] = {
            "name": name,
            "dtype": dtype,
            "strategy": "faker",
            "provider": provider,
            "coherent_with": [m for m in masked if m != name] + ([] if keep else ["state"]),
            **({"provider_config": dict(config)} if config else {}),
            **(extra or {}),
        }
        cols.append(entry)
    if keep:
        cols.append({"name": "state", "dtype": dtype, "strategy": "passthrough"})
    else:
        cols.append(
            {
                "name": "state",
                "dtype": dtype,
                "strategy": "faker",
                "provider": provider,
                "coherent_with": masked,
            }
        )
    return cols


def source_table(
    cities: list[Any],
    states: list[Any],
    zips: list[Any],
    *,
    streets: list[Any] | None = None,
    text: pa.DataType | None = None,
) -> pa.Table:
    text = text or pa.string()
    data: dict[str, pa.Array] = {
        "rid": pa.array([f"r{i:04d}" for i in range(len(cities))]),
        "city": pa.array(cities, type=text),
        "state": pa.array(states, type=text),
        "zip": pa.array(zips, type=text),
    }
    if streets is not None:
        data["street_address"] = pa.array(streets, type=text)
    return pa.table(data)


def raw_config(
    columns: list[dict[str, Any]],
    tmp: Path,
    *,
    route: str = "whole",
    extras: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cols = [{"name": "rid", "strategy": "passthrough"}, *columns]
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {},
        "sources": {TABLE: {"type": "file", "format": "parquet", "path": str(tmp / "t.parquet")}},
        "tables": [{"name": TABLE, "columns": cols}],
        "targets": {
            TABLE: {"type": "file", "format": "parquet", "path": str(tmp / "t.out.parquet")}
        },
    }
    if route == "sequential":
        # The sequential route runs a job that has a relationship; `dim` is an unrelated parent.
        raw["sources"]["dim"] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp / "dim.parquet"),
        }
        raw["targets"]["dim"] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp / "dim.out.parquet"),
        }
        raw["tables"][0]["columns"].append({"name": "fk", "strategy": "hash", "namespace": "fk_ns"})
        raw["tables"].append(
            {"name": "dim", "columns": [{"name": "k", "strategy": "hash", "namespace": "fk_ns"}]}
        )
        raw["relationships"] = [
            {
                "parent": {"table": "dim", "columns": ["k"]},
                "children": [{"table": TABLE, "columns": ["fk"]}],
                "orphan_policy": "preserve",
                "namespace": "fk_ns",
            }
        ]
    raw.update(extras or {})
    return raw


def deliver(
    columns: list[dict[str, Any]],
    table: pa.Table,
    tmp: Path,
    *,
    route: str = "whole",
    post_validation: bool | None = None,
    extras: dict[str, Any] | None = None,
    key_provider: Any = THROWAWAY_KEY_PROVIDER,
    strict: bool = True,
    **run_kwargs: Any,
) -> Any:
    """Run the job and return the `ExecutionResult`. Raises whatever the product raises.

    With `strict` (the default) a failed product validation check fails the call."""
    tmp.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, tmp / "t.parquet")
    sources: dict[str, pa.Table] = {TABLE: table}
    if route == "sequential":
        n = table.num_rows
        table = table.append_column("fk", pa.array([str(1 + i % 4) for i in range(n)]))
        sources[TABLE] = table
        sources["dim"] = pa.table({"k": pa.array(["1", "2", "3", "4"])})
        pq.write_table(table, tmp / "t.parquet")
        pq.write_table(sources["dim"], tmp / "dim.parquet")
    config = PipelineConfig.model_validate(
        raw_config(columns, tmp, route=route, extras=extras)
    ).model_dump()
    result = run_pipeline(
        config,
        sources=sources,
        engine_version="geo-keep",
        key_provider=key_provider,
        # The sequential route does not run post-validation (it is refused as ineligible).
        post_validation=(route == "whole") if post_validation is None else post_validation,
        **{**ROUTES[route], **run_kwargs},
    )
    failed = [c["code"] for c in result.quality_metrics.get("failed_checks", [])]
    assert not strict or not failed, f"product validation failed: {failed}"
    return result


def failed_checks(result: Any) -> list[str]:
    return [c["code"] for c in result.quality_metrics.get("failed_checks", [])]


def rows(result: Any) -> list[dict[str, Any]]:
    return sorted(result.outputs[TABLE].to_pylist(), key=lambda r: r["rid"])


def warning_counts(result: Any) -> dict[str, int]:
    return {
        w.code: int(w.detail["rows"]) for w in result.warnings if w.code.startswith("locality_")
    }


def validated_config(columns: list[dict[str, Any]], tmp: Path, **extras: Any) -> dict[str, Any]:
    """The compiled config dict of one keep or full-mask table, with `leak_check` enabled."""
    raw = raw_config(columns, tmp, extras={"validators": [{"name": "leak_check"}], **extras})
    return PipelineConfig.model_validate(raw).model_dump()


def leak_report(
    columns: list[dict[str, Any]], tmp: Path, outputs: pa.Table, source: pa.Table
) -> Any:
    """The `leak_check` validator over the delivered table and its source."""
    from decoy_engine.validators import validate

    return validate({TABLE: outputs}, validated_config(columns, tmp), sources={TABLE: source})


def tamper_leakage(monkeypatch: Any, column: str, source: pa.Table, *, share: float = 0.05) -> None:
    """Make the post-validation `leakage` scan see `column` restored to its source in `share` of rows.

    This stands in for a later writer that puts source cells back. It rewrites what the scan
    reads and runs the real scan, so the verdict is the product's."""
    import dataclasses

    from decoy_engine.validation.post import _runner

    real = dict(_runner.SCANS)["leakage"]

    def scan(ctx: Any) -> Any:
        out = ctx.outputs[TABLE]
        k = max(1, round(out.num_rows * share))
        cells = source[column].combine_chunks().cast(out.schema.field(column).type)
        mixed = pa.concat_arrays([cells.slice(0, k), out[column].combine_chunks().slice(k)])
        index = out.schema.get_field_index(column)
        tampered = out.set_column(index, column, mixed)
        return real(dataclasses.replace(ctx, outputs={**ctx.outputs, TABLE: tampered}))

    monkeypatch.setattr(
        _runner, "SCANS", tuple((n, scan if n == "leakage" else f) for n, f in _runner.SCANS)
    )


def restore_cells(
    outputs: pa.Table, column: str, source: pa.Table, *, share: float = 0.05
) -> pa.Table:
    """`outputs` with the first `share` of `column` put back to the source cells."""
    k = max(1, round(outputs.num_rows * share))
    cells = source[column].combine_chunks().cast(outputs.schema.field(column).type)
    mixed = pa.concat_arrays([cells.slice(0, k), outputs[column].combine_chunks().slice(k)])
    return outputs.set_column(outputs.schema.get_field_index(column), column, mixed)
