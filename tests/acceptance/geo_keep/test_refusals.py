"""GEO-KEEP G2: rules K1 to K6 refuse before any source is read, and a runtime type mismatch
is refused before any draw.

Each config-invalid cell runs through `run_config_only_checks` and through `run_pipeline` with a
source mapping that counts every access. The refusal must carry the code, the exact path and the
registry summary, and no cell value.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.plan import PlanCompileError, run_config_only_checks
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.geo_keep._delivery import (
    deliver,
    group_columns,
    raw_config,
    source_table,
)

CODE = "composite_keep_invalid"
CITY = "tables.t.columns.city"
STATE = "tables.t.columns.state"
ZIP = "tables.t.columns.zip"
EXACT = {"id": "string/exact/v1"}


class Tripwire(Mapping[str, pa.Table]):
    """A source mapping that records every read of its tables."""

    def __init__(self, tables: Mapping[str, pa.Table]) -> None:
        self._tables = dict(tables)
        self.reads = 0

    def __getitem__(self, key: str) -> pa.Table:
        self.reads += 1
        return self._tables[key]

    def __iter__(self) -> Iterator[str]:
        self.reads += 1
        return iter(self._tables)

    def __len__(self) -> int:
        return len(self._tables)


def _config(tmp: Path, columns: list[dict[str, Any]], **extras: Any) -> dict[str, Any]:
    return PipelineConfig.model_validate(
        raw_config(columns, tmp, extras=extras or None)
    ).model_dump()


def _col(columns: list[dict[str, Any]], name: str) -> dict[str, Any]:
    return next(c for c in columns if c["name"] == name)


def _provider(columns: list[dict[str, Any]]) -> None:
    for c in columns:
        if c.get("provider"):
            c["provider"] = "composite_person"


def _bad_list(value: Any) -> Callable[[list[dict[str, Any]]], None]:
    def edit(columns: list[dict[str, Any]]) -> None:
        for name in ("city", "zip"):
            _col(columns, name)["provider_config"]["keep"] = value

    return edit


def _on(name: str, **fields: Any) -> Callable[[list[dict[str, Any]]], None]:
    def edit(columns: list[dict[str, Any]]) -> None:
        _col(columns, name).update(fields)

    return edit


def _no_keep_on_zip(columns: list[dict[str, Any]]) -> None:
    del _col(columns, "zip")["provider_config"]


def _kept_in_group(columns: list[dict[str, Any]]) -> None:
    _col(columns, "city")["coherent_with"] = ["zip", "state"]


def _drop_dtype(columns: list[dict[str, Any]]) -> None:
    del _col(columns, "city")["dtype"]


def _zip_first(columns: list[dict[str, Any]]) -> None:
    columns.sort(key=lambda c: c["name"] != "zip")


def _zip_only_duplicate(columns: list[dict[str, Any]]) -> None:
    _col(columns, "zip")["provider_config"]["keep"] = ["state", "state"]


def _both(*edits: Callable[[list[dict[str, Any]]], None]) -> Callable[[list[dict[str, Any]]], None]:
    def edit(columns: list[dict[str, Any]]) -> None:
        for each in edits:
            each(columns)

    return edit


def _drop(name: str) -> Callable[[list[dict[str, Any]]], None]:
    def edit(columns: list[dict[str, Any]]) -> None:
        columns[:] = [c for c in columns if c["name"] != name]

    return edit


CASES: dict[str, tuple[Callable[[list[dict[str, Any]]], None], str]] = {
    "k1_provider_without_keep_roles": (_provider, f"{CITY}.provider_config.keep"),
    "k2_not_a_list": (_bad_list("state"), f"{CITY}.provider_config.keep"),
    "k2_duplicate": (_bad_list(["state", "state"]), f"{CITY}.provider_config.keep"),
    "k2_role_not_keepable": (_bad_list(["zip"]), f"{CITY}.provider_config.keep"),
    "k3_state_not_passthrough": (
        _on("state", strategy="hash", namespace="n"),
        f"{STATE}.strategy",
    ),
    "k3_state_with_when": (_on("state", when="rid != 'x'"), f"{STATE}.when"),
    "k3_state_sentinel": (
        _on(
            "state",
            logical_type="string",
            parse_format=EXACT,
            sentinel_to_null={"id": "sentinel/exact/v1", "values": ["N/A"]},
        ),
        f"{STATE}.sentinel_to_null",
    ),
    "k3_city_binary": (_on("city", dtype="binary"), f"{CITY}.dtype"),
    "k3_city_unknown_spelling": (_on("city", dtype="large_utf8"), f"{CITY}.dtype"),
    "k3_city_no_dtype": (_drop_dtype, f"{CITY}.dtype"),
    "k3_zip_output_format": (
        _on(
            "zip",
            logical_type="string",
            parse_format=EXACT,
            output_format={"id": "string/exact/v1", "width": 6, "width_unit": "code_points"},
        ),
        f"{ZIP}.output_format",
    ),
    "k2_zip_only_duplicate": (_zip_only_duplicate, f"{ZIP}.provider_config.keep"),
    "k2_zip_only_duplicate_zip_first": (
        _both(_zip_only_duplicate, _zip_first),
        f"{ZIP}.provider_config.keep",
    ),
    "k4_member_is_not_a_column": (_drop("zip"), f"{CITY}.coherent_with"),
    "k3_kept_column_missing": (_drop("state"), f"{CITY}.strategy"),
    "k4_kept_name_in_coherent_with": (_kept_in_group, f"{CITY}.coherent_with"),
    "k5_member_without_keep": (_no_keep_on_zip, f"{ZIP}.provider_config.keep"),
    "k6_unique": (_on("city", cardinality_mode="unique"), f"{CITY}.cardinality_mode"),
    "k6_match": (
        _on("zip", cardinality_mode="match_source_cardinality"),
        f"{ZIP}.cardinality_mode",
    ),
}


@pytest.mark.parametrize("case", CASES)
def test_k8_config_refusals_come_before_any_source_read(tmp_path: Path, case: str) -> None:
    edit, path = CASES[case]
    columns = group_columns()
    edit(columns)
    config = _config(tmp_path, columns)
    table = source_table(["Houston"] * 3, ["TX"] * 3, ["77001"] * 3)
    sources = Tripwire({"t": table})
    with pytest.raises(PlanCompileError) as only:
        run_config_only_checks(copy.deepcopy(config))
    with pytest.raises(PlanCompileError) as run:
        run_pipeline(
            config,
            sources=sources,
            engine_version="geo-keep",
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    for err in (only.value, run.value):
        assert err.code == CODE
        assert err.path == path
        assert "Houston" not in str(err) and "77001" not in str(err)
    assert sources.reads == 0


def test_k8_competing_writers_are_refused(tmp_path: Path) -> None:
    columns = group_columns()
    # A derive that writes the kept state: drop it first, since a derive may not reuse a name.
    transforms = {
        "transforms": [
            {"op": "drop_column", "columns": ["state"]},
            {"op": "derive", "column": "state", "expression": "city"},
        ]
    }
    config = _config(tmp_path, columns)
    config["tables"][0].update(transforms)
    with pytest.raises(PlanCompileError) as err:
        run_config_only_checks(config)
    assert (err.value.code, err.value.path) == (CODE, f"{STATE}.strategy")


def test_k8_kept_child_and_masked_child_of_a_relationship_are_refused(tmp_path: Path) -> None:
    def fk(child: str) -> dict[str, Any]:
        config = _config(tmp_path, group_columns())
        config["tables"].append(
            {"name": "p", "columns": [{"name": "k", "strategy": "hash", "namespace": "n"}]}
        )
        config["sources"]["p"] = config["sources"]["t"]
        config["targets"]["p"] = config["targets"]["t"]
        config["relationships"] = [
            {
                "parent": {"table": "p", "columns": ["k"]},
                "children": [{"table": "t", "columns": [child]}],
                "orphan_policy": "preserve",
                "namespace": "n",
            }
        ]
        return config

    with pytest.raises(PlanCompileError) as err:
        run_config_only_checks(fk("state"))
    assert (err.value.code, err.value.path) == (CODE, f"{STATE}.strategy")
    with pytest.raises(PlanCompileError) as err:
        run_config_only_checks(fk("city"))
    assert (err.value.code, err.value.path) == (CODE, f"{CITY}.relationships")


def test_k8_address_group_needs_a_street_declaration(tmp_path: Path) -> None:
    columns = group_columns("composite_address")
    del _col(columns, "street_address")["dtype"]
    with pytest.raises(PlanCompileError) as err:
        run_config_only_checks(_config(tmp_path, columns))
    assert (err.value.code, err.value.path) == (CODE, "tables.t.columns.street_address.dtype")


def test_k8_a_group_without_keep_is_not_read_by_the_keep_rules(tmp_path: Path) -> None:
    columns = group_columns(keep=False)
    for c in columns:
        c.pop("dtype")  # undeclared types are fine for a full mask
    run_config_only_checks(_config(tmp_path, columns))


@pytest.mark.parametrize("kind", ["binary", "integer", "mixed_width"])
def test_k8_runtime_type_mismatch_is_refused_before_a_draw(tmp_path: Path, kind: str) -> None:
    columns = group_columns()
    n = 4
    table = source_table(["Washington"] * n, ["DC"] * n, ["20001"] * n)
    if kind == "binary":
        table = table.set_column(1, "city", pa.array([b"Washington"] * n, type=pa.binary()))
    elif kind == "integer":
        table = table.set_column(1, "city", pa.array([1, 2, 3, 4], type=pa.int64()))
    else:
        table = table.set_column(1, "city", pa.array(["Washington"] * n, type=pa.large_string()))
    pq.write_table(table, tmp_path / "t.parquet")
    cfg = _config(tmp_path, columns)
    with pytest.raises(Exception) as err:
        run_pipeline(
            cfg,
            sources={"t": table},
            engine_version="geo-keep",
            key_provider=THROWAWAY_KEY_PROVIDER,
            execution_mode="full_frame",
        )
    assert getattr(err.value, "code", None) == "source_file.declared_column_missing", repr(
        err.value
    )
    assert "Washington" not in str(err.value)


def test_k8_matching_text_reaches_the_draw(tmp_path: Path) -> None:
    n = 6
    table = source_table(["Washington"] * n, ["DC"] * n, ["20001"] * n)
    out = deliver(group_columns(), table, tmp_path).outputs["t"].to_pylist()
    assert all(r["city"] != "Washington" for r in out)


def test_k8_a_binary_city_from_a_loader_is_refused_before_a_draw(tmp_path: Path) -> None:
    """The loader declares text, then serves a binary city: the draw is refused, value-free."""
    n = 4
    text = source_table(["Washington"] * n, ["DC"] * n, ["20001"] * n)
    served = text.set_column(1, "city", pa.array([b"Washington"] * n, type=pa.binary()))
    served = served.append_column("fk", pa.array(["1"] * n))
    declared = text.append_column("fk", pa.array(["1"] * n))
    dim = pa.table({"k": pa.array(["1"])})
    for name, table in (("t", served), ("dim", dim)):
        pq.write_table(table, tmp_path / f"{name}.parquet")
    cfg = PipelineConfig.model_validate(
        raw_config(group_columns(), tmp_path, route="sequential")
    ).model_dump()

    def loader(name: str) -> pa.Table:
        return {"t": served, "dim": dim}[name]

    with pytest.raises(Exception) as err:
        run_pipeline(
            cfg,
            source_loader=loader,
            source_loader_schemas={"t": declared.schema, "dim": dim.schema},
            engine_version="geo-keep",
            key_provider=THROWAWAY_KEY_PROVIDER,
            execution_mode="sequential",
        )
    assert "Washington" not in str(err.value)
    assert getattr(err.value, "code", None) == "source_file.declared_column_missing", repr(
        err.value
    )


def _derived_city_job(tmp_path: Path, n: int) -> tuple[dict[str, Any], pa.Table]:
    """A resident job whose source has no `city`: a transform derives it as an integer.

    The raw schema and the config both pass, since the raw table never held the name. Only the
    column the transform bound reaches the node, so only the node can judge it. (A transform
    cannot drop a configured column, and a derive evaluates numbers, so an integer is the
    replacement a config can express.)"""
    table = pa.table(
        {
            "rid": pa.array([f"r{i:04d}" for i in range(n)]),
            "state": pa.array(["TX"] * n),
            "zip": pa.array(["77001"] * n),
            "qty": pa.array(range(n), type=pa.int64()),
        }
    )
    columns = [*group_columns(), {"name": "qty", "strategy": "passthrough"}]
    config = _config(tmp_path, columns)
    config["tables"][0]["transforms"] = [
        {"op": "derive", "column": "city", "expression": "qty * 100"}
    ]
    pq.write_table(table, tmp_path / "t.parquet")
    return config, table


def test_k3_a_derived_city_of_the_wrong_type_is_refused_before_a_draw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.generation.composite import _city_state_zip

    config, table = _derived_city_job(tmp_path, 6)
    draws: list[int] = []
    real = _city_state_zip.CompositeCityStateZip._sample_framed

    def counted(self: Any, *args: Any, **kw: Any) -> Any:
        draws.append(1)
        return real(self, *args, **kw)

    monkeypatch.setattr(_city_state_zip.CompositeCityStateZip, "_sample_framed", counted)
    with pytest.raises(Exception) as err:
        run_pipeline(
            config,
            sources={"t": table},
            engine_version="geo-keep",
            key_provider=THROWAWAY_KEY_PROVIDER,
            execution_mode="full_frame",
            post_validation=False,
        )
    assert getattr(err.value, "code", None) == "source_file.declared_column_missing", repr(
        err.value
    )
    assert draws == []
    assert not (tmp_path / "t.out.parquet").exists()
