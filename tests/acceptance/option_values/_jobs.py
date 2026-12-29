"""One two-table job per option under test, and each public entry that must judge it."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pa_csv
import pyarrow.parquet as pq

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution import run_pipeline
from decoy_engine.plan import compile_plan, run_config_only_checks
from decoy_engine.profile import Profile, TableProfile
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.plan.conftest import _col

ROWS = {
    "zip": ["60601", "94110", "10001"],
    "card": ["4111-1111", "4111-1112", "4111-1113"],
    "code": ["E11.9", "I10", "J45.909"],
    "day": ["2024-03-01", "2024-03-02", "2024-03-03"],
    "city": ["Chicago", "Boston", "Austin"],
    "amount": [10, 25, 42],
    "7": ["x", "x", "y"],
}
# strategy -> (the column it masks, the rest of the column entry, a complete set of options)
GOOD: dict[str, tuple[str, dict[str, Any], dict[str, Any]]] = {
    "geo_generalize": ("zip", {}, {"type": "zip", "cascade": ["zip5", "zip3", "suppress"]}),
    "fpe": ("card", {"namespace": "n"}, {"charset": "digits"}),
    "truncate": ("card", {}, {"length": 2}),
    "code_set": ("code", {"namespace": "n"}, {"code_set": "icd10"}),
    "bucket_perturb": ("day", {"namespace": "n"}, {"date_format": "%Y-%m-%d"}),
    "categorical": ("city", {"namespace": "n"}, {"categories": ["x", "y"]}),
    "joint_mask": (
        "city",
        {},
        {"columns": ["city"], "reference": "us_zip5_city_state", "key_by": "card"},
    ),
    "faker": ("city", {"provider": "address_city"}, {}),
    "hash": ("card", {"namespace": "n"}, {}),
    "redact": ("card", {}, {}),
    "bucketize": ("amount", {}, {"width": 10}),
    "date_shift": ("day", {"namespace": "n"}, {"date_format": "%Y-%m-%d"}),
    "text_mask": ("city", {"namespace": "n"}, {}),
    "derived": ("code", {}, {"expression": "amount + 1"}),
    "derived_aggregate": ("code", {}, {"column": "amount", "op": "sum"}),
    "grouped_series": ("code", {}, {"group_by": "7", "order_by": "day"}),
    "group_key": ("code", {}, {"group_by": "7"}),
    "windowed_date": ("city", {}, {"anchor": "day", "max_days": 5}),
}
# provider -> the columns of its group (none: the provider of one `faker` column)
GROUPS: dict[str, tuple[str, ...]] = {
    "composite_name_email": ("first_name", "last_name", "email"),
    "composite_custom": ("first", "second"),
}
NESTED_FORMS = ("single", "rules")


def job(folder: Path, column: dict[str, Any], *, kind: str = "parquet") -> dict[str, Any]:
    """The raw config of a job whose second table, `b`, holds `column` in place of its own."""
    sources, targets = {}, {}
    for name, rows in (("a", {"id": ["1", "2", "3"]}), ("b", ROWS)):
        path = folder / f"{name}.{kind}"
        (pq.write_table if kind == "parquet" else pa_csv.write_csv)(pa.table(rows), path)
        header = {} if kind == "parquet" else {"has_header": True}
        sources[name] = {"type": "file", "format": kind, "path": str(path), **header}
        targets[name] = {"type": "file", "format": kind, "path": str(folder / f"{name}.out")}
    columns = [
        column if name == column["name"] else {"name": name, "strategy": "passthrough"}
        for name in ROWS
    ]
    return {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "targets": targets,
        "tables": [
            {"name": "a", "columns": [{"name": "id", "strategy": "passthrough"}]},
            {"name": "b", "columns": columns},
        ],
    }


def column_of(strategy: str, options: dict[str, Any] | None, **extra: Any) -> dict[str, Any]:
    name, entry, _ = GOOD[strategy]
    column = {"name": name, "strategy": strategy, **entry, **extra}
    return column if options is None else {**column, "provider_config": options}


def provider_job(folder: Path, provider: str, options: dict[str, Any]) -> dict[str, Any]:
    """A job whose second table masks with `provider`: one column, or its whole group."""
    names = GROUPS.get(provider, ("city",))
    config = job(folder, column_of("faker", options, provider=provider))
    if provider not in GROUPS:
        return config
    path = config["sources"]["b"]["path"]
    pq.write_table(pa.table({name: ["a", "b", "c"] for name in names}), path)
    config["tables"][1]["columns"] = [
        {
            "name": name,
            "strategy": "faker",
            "provider": provider,
            "coherent_with": [other for other in names if other != name],
            "provider_config": options,
        }
        for name in names
    ]
    return config


def bundle(provider: str, options: dict[str, Any]) -> dict[str, Any]:
    """The options of `composite_custom` with `provider` as its first item."""
    items = [{"column": "first", "provider": provider, "config": options}]
    return {"bundle": [*items, {"column": "second", "provider": "address_city"}]}


def nested_column(strategy: str, options: dict[str, Any], form: str) -> dict[str, Any]:
    """`strategy` as the child of a nested column, in the single form or as a rule."""
    _, entry, _ = GOOD[strategy]
    child = {"target": "$.v", "strategy": strategy, "strategy_config": options}
    config = child if form == "single" else {"rules": [child]}
    return {"name": "city", "strategy": "nested", **entry, "provider_config": config}


def parsed(config: dict[str, Any]) -> dict[str, Any]:
    return PipelineConfig.model_validate(config).model_dump()


def tables_of(config: dict[str, Any]) -> dict[str, pa.Table]:
    out = {}
    for name, source in config["sources"].items():
        if source["format"] == "parquet":
            out[name] = pq.read_table(source["path"])
        else:
            header = Path(source["path"]).read_text("utf-8").splitlines()[0]
            text = {column.strip('"'): pa.string() for column in header.split(",")}
            convert = pa_csv.ConvertOptions(column_types=text)
            out[name] = pa_csv.read_csv(source["path"], convert_options=convert)
    return out


def _profile() -> Profile:
    def table(name: str, columns: list[str]) -> TableProfile:
        cols = tuple(_col(column, row_count=3, distinct_count=3) for column in columns)
        return TableProfile(name=name, row_count=3, columns=cols)

    return Profile(
        schema_version=1,
        tables=(table("a", ["id"]), table("b", list(ROWS))),
        relationships=(),
        profiled_at=datetime(2026, 1, 1),
        decoy_engine_version="0.1.0",
    )


def run(config: dict[str, Any], **kwargs: Any) -> Any:
    return run_pipeline(
        parsed(config),
        sources=tables_of(config),
        engine_version="option-values",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **kwargs,
    )


def compiled(config: dict[str, Any]) -> Any:
    return compile_plan(config, _profile(), decoy_engine_version="0.1.0", sources=NO_SOURCES)


# Raw mappings reach the first two as they are; the others take the parsed config.
ENTRIES: dict[str, Callable[[dict[str, Any]], Any]] = {
    "config_only_raw": run_config_only_checks,
    "compile_raw": compiled,
    "config_only": lambda config: run_config_only_checks(parsed(config)),
    "compile": lambda config: compiled(parsed(config)),
    "run": run,
    "run_chunked": lambda config: run(
        config, auto_chunk=True, chunk_size_rows=2, auto_chunk_threshold_rows=1
    ),
}
