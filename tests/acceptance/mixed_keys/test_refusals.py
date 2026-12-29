"""A relationship between a number and a text is refused before anything is masked.

The files are a user's files. A refused job writes nothing, and the edit that the error asks for
makes the same job join.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from decoy_engine import PlanCompileError, run_config_only_checks, run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES, build_source_facts
from decoy_engine.plan import compile_plan, namespace_type_splits
from decoy_engine.profile import build_lazy_source, profile_source
from decoy_engine.providers import register_faker_provider, unregister_faker_provider
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance._f06_support import INT64
from tests.acceptance.read_as_text._job import ROUTES
from tests.acceptance.when_types._job import Sink

CODE = "relationship_key_types_differ"
IDS = [7000001, 7000014, 7000020]
MODES = {**ROUTES, "stream": {"execution_mode": "stream"}}
POLICIES = ["preserve", "warn", "remap", "fail"]
HASH = {"strategy": "hash", "namespace": "ids"}


def _write(folder: Path, name: str, fmt: str, table: pa.Table) -> dict[str, Any]:
    path = folder / f"{name}.{fmt}"
    source: dict[str, Any] = {"type": "file", "format": fmt, "path": str(path)}
    if fmt == "csv":
        pacsv.write_csv(table, path)
        return {**source, "has_header": True}
    pq.write_table(table, path)
    return source


def _job(
    folder: Path,
    parent: str = "parquet",
    child: str = "csv",
    *,
    policy: str = "warn",
    keys: tuple[str, ...] = ("cust_id",),
    tables: tuple[pa.Table, pa.Table] | None = None,
) -> dict[str, Any]:
    ids = pa.array(IDS)
    if tables is None:
        tables = (
            pa.table({"cust_id": ids, "who": list("abc")}),
            pa.table({"cust_id": ids, "item": list("xyz")}),
        )
    sources = {
        "customers": _write(folder, "customers", parent, tables[0]),
        "orders": _write(folder, "orders", child, tables[1]),
    }
    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "targets": {
            n: {"type": "file", "format": "csv", "path": str(folder / f"{n}.out.csv")}
            for n in sources
        },
        "tables": [
            {
                "name": name,
                "columns": [
                    {"name": c, **(HASH if c in keys else {"strategy": "passthrough"})}
                    for c in table.column_names
                ],
            }
            for name, table in zip(sources, tables, strict=True)
        ],
        "relationships": [
            {
                "parent": {"table": "customers", "columns": list(keys)},
                "children": [{"table": "orders", "columns": list(keys)}],
                "orphan_policy": policy,
                "namespace": "ids",
            }
        ],
    }
    return PipelineConfig.model_validate(config).model_dump()


def _run(config: dict[str, Any], route: str = "default", **kwargs: Any) -> Any:
    kwargs.setdefault(
        "sources", {n: build_lazy_source(n, spec) for n, spec in config["sources"].items()}
    )
    return run_pipeline(
        config,
        engine_version="mixed-keys",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **{**MODES[route], **kwargs},
    )


def _refused(call: Any, table: str, *, column: str = "cust_id", edit: str = "") -> None:
    with pytest.raises(PlanCompileError) as caught:
        call()
    error = caught.value
    assert error.code == CODE
    assert error.path == f"tables.{table}.columns.{column}"
    assert error.reference == column  # type: ignore[attr-defined]
    assert edit in str(error)
    assert not any(str(i) in str(error) for i in IDS)
    assert error.__cause__ is None and error.__context__ is None


def _keys_join(result: Any) -> None:
    """Each child key is a key of its parent, compared as the value it is."""
    parents, children = (result.outputs[t]["cust_id"].to_pylist() for t in ("customers", "orders"))
    assert len(children) == 3 and set(children) <= set(parents)


def _joined(result: Any) -> None:
    parents, children = (result.outputs[t]["cust_id"].to_pylist() for t in ("customers", "orders"))
    assert children == parents
    assert not set(children) & {str(i) for i in IDS}


@pytest.mark.parametrize("route", MODES)
@pytest.mark.parametrize("policy", POLICIES)
@pytest.mark.parametrize("formats", [("parquet", "csv"), ("csv", "parquet")])
def test_a_number_key_against_a_text_key_is_refused_with_no_output(
    formats: tuple[str, str], policy: str, route: str, tmp_path: Path
) -> None:
    config = _job(tmp_path, *formats, policy=policy)
    number_end = "customers" if formats[0] == "parquet" else "orders"
    sink = Sink()
    _refused(lambda: _run(config, route, sink=sink), number_end, edit="read_as_text")
    assert sink.written == []


@pytest.mark.parametrize("route", ROUTES)
def test_the_edit_of_the_error_makes_the_job_join(route: str, tmp_path: Path) -> None:
    config = _job(tmp_path)
    config["sources"]["customers"]["read_as_text"] = ["cust_id"]
    _joined(_run(config, route))


def _facts(config: dict[str, Any]) -> Any:
    return build_source_facts(
        caller={
            n: build_lazy_source(n, spec).schema
            for n, spec in config["sources"].items()
            if spec["format"] == "parquet"
        }
    )


def test_validation_refuses_the_pair_when_it_sees_both_types(tmp_path: Path) -> None:
    config = _job(tmp_path)
    _refused(lambda: run_config_only_checks(config, sources=_facts(config)), "customers")
    config["sources"]["customers"]["read_as_text"] = ["cust_id"]
    run_config_only_checks(config, sources=_facts(config))


def test_validation_passes_a_type_it_cannot_see(tmp_path: Path) -> None:
    run_config_only_checks(_job(tmp_path))


def test_a_compile_from_the_profile_alone_refuses_the_pair(tmp_path: Path) -> None:
    config = _job(tmp_path)
    _refused(
        lambda: compile_plan(
            config, profile_source(config), decoy_engine_version="e", sources=NO_SOURCES
        ),
        "customers",
    )


def test_each_column_of_a_composite_key_is_judged(tmp_path: Path) -> None:
    tenant = pa.array(["t1", "t1", "t2"])
    tables = (
        pa.table({"tenant": tenant, "cust_id": pa.array(IDS)}),
        pa.table({"tenant": tenant, "cust_id": pa.array([str(i) for i in IDS])}),
    )
    config = _job(tmp_path, "parquet", "parquet", keys=("tenant", "cust_id"), tables=tables)
    checks = (lambda: run_config_only_checks(config, sources=_facts(config)), lambda: _run(config))
    for check in checks:
        _refused(check, "customers", edit="read_as_text")
    config["sources"]["customers"]["read_as_text"] = ["cust_id"]
    _joined(_run(config))


@pytest.mark.parametrize("empty", ["parent", "child"])
def test_a_column_with_no_type_is_not_refused(empty: str, tmp_path: Path) -> None:
    held = [pa.table({"cust_id": pa.nulls(3)}), pa.table({"cust_id": [str(i) for i in IDS]})]
    if empty == "child":
        held.reverse()
    config = _job(tmp_path, "parquet", "parquet", policy="warn", tables=(held[0], held[1]))
    assert _run(config).outputs["orders"].num_rows == 3


def _declare(config: dict[str, Any], table: int) -> None:
    extra = {"logical_type": "integer", "parse_format": INT64, "error_policy": "fail"}
    config["tables"][table]["columns"][0].update(extra)


@pytest.mark.parametrize("route", ["default", "sequential", "full_frame"])
def test_the_same_logical_type_on_both_ends_joins(route: str, tmp_path: Path) -> None:
    """The plan refuses the declaration on one end by a rule of its own."""
    config = _job(tmp_path, "csv", "csv")
    _declare(config, 0)
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(config, sources=_facts(config))
    assert caught.value.code == "declared_type_strategy_incompatible"
    _declare(config, 1)
    run_config_only_checks(config, sources=_facts(config))
    _joined(_run(config, route))


def test_a_fixed_width_number_names_the_layout(tmp_path: Path) -> None:
    config = _job(tmp_path, "csv", "csv")
    path = tmp_path / "customers.txt"
    path.write_text("".join(f"{i}{w}\n" for i, w in zip(IDS, "abc", strict=True)))
    columns = [
        {"name": "cust_id", "start": 0, "width": 7, "type": "int"},
        {"name": "who", "start": 7, "width": 1},
    ]
    config["sources"]["customers"] = {
        "type": "file",
        "format": "fixed_width",
        "path": str(path),
        "layout": {"columns": columns},
    }
    config = PipelineConfig.model_validate(config).model_dump()
    _refused(lambda: _run(config), "customers", edit="in the layout")
    config["sources"]["customers"]["layout"]["columns"][0]["type"] = "str"
    _joined(_run(config))


def test_a_supplied_table_names_the_table(tmp_path: Path) -> None:
    config = _job(tmp_path, "csv", "csv")
    sources = {n: build_lazy_source(n, spec) for n, spec in config["sources"].items()}
    sources["customers"] = pa.table({"cust_id": pa.array(IDS), "who": list("abc")})
    _refused(lambda: _run(config, sources=sources), "customers", edit="Hand the column over")


def test_a_table_supplied_in_place_of_a_parquet_file_names_the_table(tmp_path: Path) -> None:
    """`read_as_text` would not help here: it reads a file, and the run reads the table."""
    config = _job(tmp_path, "parquet", "csv")
    sources = {n: build_lazy_source(n, spec) for n, spec in config["sources"].items()}
    sources["customers"] = pq.read_table(tmp_path / "customers.parquet")
    _refused(lambda: _run(config, sources=sources), "customers", edit="Hand the column over")
    config["sources"]["customers"]["read_as_text"] = ["cust_id"]
    sources["customers"] = pa.table({"cust_id": [str(i) for i in IDS], "who": list("abc")})
    _joined(_run(config, sources=sources))


def test_a_subset_gives_the_refusal_of_validation(tmp_path: Path) -> None:
    config = _job(tmp_path, "parquet", "csv")
    seed = {"table": "customers", "mode": "keys", "key_columns": ["cust_id"], "keys": [[IDS[0]]]}
    config["subset"] = {"seeds": [seed]}
    config = PipelineConfig.model_validate(config).model_dump()
    _refused(lambda: _run(config), "customers", edit="read_as_text")


def test_two_types_that_never_match_are_refused_too(tmp_path: Path) -> None:
    tables = (
        pa.table({"cust_id": pa.array([str(i).encode() for i in IDS])}),
        pa.table({"cust_id": pa.array(IDS)}),
    )
    config = _job(tmp_path, "parquet", "parquet", tables=tables)
    _refused(lambda: _run(config), "orders", edit="same type")


def test_a_number_that_cannot_be_read_as_text_gets_no_such_advice(tmp_path: Path) -> None:
    tables = (
        pa.table({"cust_id": [float(i) for i in IDS]}),
        pa.table({"cust_id": [str(i) for i in IDS]}),
    )
    config = _job(tmp_path, "parquet", "parquet", tables=tables)
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(config, sources=_facts(config))
    assert caught.value.code == CODE and "read_as_text" not in str(caught.value)


def _with_generated_parent(folder: Path, kind: dict[str, Any], child: str) -> dict[str, Any]:
    config = copy.deepcopy(_job(folder, "csv", child, policy="warn"))
    del config["sources"]["customers"]
    config["tables"][0] = {
        "name": "customers",
        "row_count": 3,
        "generate_columns": [{"name": "cust_id", "type": "sequence", **kind}],
    }
    config["tables"][1]["columns"][0] = {"name": "cust_id", "strategy": "from_parent"}
    return PipelineConfig.model_validate(config).model_dump()


@pytest.mark.parametrize("route", ["default", "full_frame"])
def test_a_generated_number_parent_is_refused_right_after_it_is_generated(
    route: str, tmp_path: Path
) -> None:
    """The config does not fix the type of a derived column, so only the run knows it."""
    config = _with_computed_parent(tmp_path, "csv")
    run_config_only_checks(config, sources=_facts(config))
    sink = Sink()
    _refused(lambda: _run(config, route, sink=sink), "customers", edit="Generate the key as text")
    assert sink.written == []


@pytest.mark.parametrize("route", ["default", "full_frame"])
def test_a_generated_parent_of_the_child_type_joins(route: str, tmp_path: Path) -> None:
    number = _with_generated_parent(tmp_path, {"start": IDS[0], "output_type": "int"}, "parquet")
    assert _run(number, route).outputs["orders"].num_rows == 3
    _refused(
        lambda: _run(_with_generated_parent(tmp_path, {"start": IDS[0]}, "parquet"), route),
        "orders",
        edit="read_as_text: [column]",
    )
    fixed = _with_generated_parent(tmp_path, {"start": IDS[0]}, "parquet")
    fixed["sources"]["orders"]["read_as_text"] = ["cust_id"]
    drawn = pa.table({"cust_id": [IDS[0] + 2, IDS[0], IDS[0] + 1], "item": list("xyz")})
    pq.write_table(drawn, tmp_path / "orders.parquet")
    _keys_join(_run(fixed, route))
    text = _with_generated_parent(tmp_path, {"start": IDS[0]}, "csv")
    assert _run(text, route).outputs["orders"].num_rows == 3


def test_validation_judges_a_generated_key_whose_type_the_config_fixes(tmp_path: Path) -> None:
    number = _with_generated_parent(tmp_path, {"start": IDS[0], "output_type": "int"}, "csv")
    _refused(
        lambda: run_config_only_checks(number, sources=_facts(number)),
        "customers",
        edit="Generate the key as text",
    )
    plain = _with_generated_parent(tmp_path, {"start": IDS[0]}, "csv")
    run_config_only_checks(plain, sources=_facts(plain))


def _with_computed_parent(folder: Path, child: str) -> dict[str, Any]:
    """A parent key that is a formula of another generated column; one row proves it unique."""
    config = _with_generated_parent(folder, {"start": IDS[0]}, child)
    config["tables"][0]["row_count"] = 1
    config["tables"][0]["generate_columns"] = [
        {"name": "n", "type": "sequence", "start": IDS[0]},
        {"name": "cust_id", "type": "derived", "expression": "n + 0"},
    ]
    return PipelineConfig.model_validate(config).model_dump()


def _generated_only(folder: Path, parent: dict[str, Any], child: dict[str, Any]) -> dict[str, Any]:
    """Two generated tables, no mask table: each has a key column of its own."""
    tables = [
        {"name": name, "row_count": 1, "generate_columns": columns}
        for name, columns in (
            ("customers", [{"name": "n", "type": "sequence", "start": 1}, parent]),
            ("orders", [child]),
        )
    ]
    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "targets": {
            t["name"]: {"type": "file", "format": "csv", "path": str(folder / f"{t['name']}.csv")}
            for t in tables
        },
        "tables": tables,
        "relationships": [
            {
                "parent": {"table": "customers", "columns": ["cust_id"]},
                "children": [{"table": "orders", "columns": ["cust_id"]}],
                "orphan_policy": "warn",
            }
        ],
    }
    return PipelineConfig.model_validate(config).model_dump()


TEXT_KEY = {"name": "cust_id", "type": "categorical", "categories": ["7"]}


def test_two_generated_tables_are_judged_without_a_mask_table(tmp_path: Path) -> None:
    fixed = {"name": "cust_id", "type": "sequence", "start": 7, "output_type": "int"}
    config = _generated_only(tmp_path, fixed, TEXT_KEY)
    _refused(lambda: run_config_only_checks(config), "customers", edit="Generate the key as text")
    computed = {"name": "cust_id", "type": "derived", "expression": "n + 0"}
    config = _generated_only(tmp_path, computed, TEXT_KEY)
    run_config_only_checks(config)
    sink = Sink()
    _refused(lambda: _run(config, sources={}, sink=sink), "customers", edit="Generate the key")
    assert sink.written == []


@pytest.mark.parametrize("sink_kind", ["callable", "transactional"])
def test_the_table_by_table_route_refuses_a_derived_key_at_the_child_table(
    sink_kind: str, tmp_path: Path
) -> None:
    """Only the data shows the type of a derived key. The parent is masked by then: a plain
    callable keeps what it was given, and a transactional sink publishes nothing."""
    config = _with_derived_key(tmp_path)
    given: list[str] = []
    sink = Sink()
    target = sink if sink_kind == "transactional" else lambda table, _data: given.append(table)
    _refused(lambda: _run(config, "sequential", sink=target), "customers", edit="expression")
    assert given == ([] if sink_kind == "transactional" else ["customers"])
    assert sink.commits == 0 and "orders" not in sink.written


@pytest.mark.parametrize("route", ["full_frame"])
def test_a_resident_route_refuses_a_derived_key_before_any_output(
    route: str, tmp_path: Path
) -> None:
    config = _with_derived_key(tmp_path)
    run_config_only_checks(config, sources=_facts(config))
    sink = Sink()
    _refused(lambda: _run(config, route, sink=sink), "customers", edit="expression")
    assert sink.written == []


@pytest.mark.parametrize("route", ["sequential", "full_frame"])
def test_a_file_number_against_a_derived_text_names_the_edit_of_a_file(
    route: str, tmp_path: Path
) -> None:
    """The run holds tables, so the text says what to do for a file and for a supplied table."""
    config = _job(tmp_path, "parquet", "csv")
    pacsv.write_csv(
        pa.table({"raw": [str(i) for i in IDS], "item": list("xyz")}), tmp_path / "orders.csv"
    )
    config["tables"][1]["columns"].append({"name": "raw", "strategy": "passthrough"})
    config["tables"][1]["transforms"] = [
        {"op": "derive", "column": "cust_id", "expression": "raw + ''"}
    ]
    config = PipelineConfig.model_validate(config).model_dump()
    _refused(lambda: _run(config, route), "customers", edit="read_as_text: [column]. If you hand")
    config["sources"]["customers"]["read_as_text"] = ["cust_id"]
    _joined(_run(config, route))


def test_a_custom_provider_leaves_the_type_to_the_data(tmp_path: Path) -> None:
    """A registered provider can return numbers: nothing is refused before they are drawn."""
    register_faker_provider("mixed_keys_id", lambda _fake: IDS[0])
    try:
        key = {"type": "faker", "faker_type": "mixed_keys_id"}
        numbers = _with_generated_parent(tmp_path, key, "parquet")
        numbers["tables"][0]["row_count"] = 1
        run_config_only_checks(numbers, sources=_facts(numbers))
        assert _run(numbers).outputs["orders"]["cust_id"].to_pylist()[0] == IDS[0]
        text = _with_generated_parent(tmp_path, key, "csv")
        text["tables"][0]["row_count"] = 1
        run_config_only_checks(text, sources=_facts(text))
        _refused(lambda: _run(text), "customers", edit="Generate the key as text")
    finally:
        unregister_faker_provider("mixed_keys_id")


def test_the_edit_of_a_derived_key_makes_the_job_join(tmp_path: Path) -> None:
    config = _with_derived_key(tmp_path)
    config["sources"]["customers"]["read_as_text"] = ["num"]
    config["tables"][0]["transforms"] = [
        {"op": "derive", "column": "cust_id", "expression": "num + ''"}
    ]
    _joined(_run(PipelineConfig.model_validate(config).model_dump()))


def _with_derived_key(tmp_path: Path) -> dict[str, Any]:
    config = _job(tmp_path, "parquet", "csv")
    pq.write_table(pa.table({"num": IDS, "who": list("abc")}), tmp_path / "customers.parquet")
    config["tables"][0]["columns"].append({"name": "num", "strategy": "passthrough"})
    config["tables"][0]["transforms"] = [
        {"op": "derive", "column": "cust_id", "expression": "num + 0"}
    ]
    return PipelineConfig.model_validate(config).model_dump()


def test_a_generated_parent_is_judged_on_the_route_that_masks_its_child_in_chunks(
    tmp_path: Path,
) -> None:
    config = _with_computed_parent(tmp_path, "parquet")
    text = pa.table({"cust_id": [str(i) for i in IDS], "item": list("xyz")})
    pq.write_table(text, tmp_path / "orders.parquet")
    sink = Sink()
    _refused(lambda: _run(config, "chunked", sink=sink), "customers", edit="Generate the key")
    assert sink.written == []


def test_a_supplied_child_table_is_judged_on_that_route_too(tmp_path: Path) -> None:
    config = _with_computed_parent(tmp_path, "parquet")
    text = pa.table({"cust_id": [str(i) for i in IDS], "item": list("xyz")})
    sink = Sink()
    _refused(
        lambda: _run(config, "chunked", sources={"orders": text}, sink=sink),
        "customers",
        edit="Generate the key",
    )
    assert sink.written == []


def test_a_generated_child_with_keys_of_its_own_is_judged_too(tmp_path: Path) -> None:
    config = _with_generated_parent(tmp_path, {"start": IDS[0], "output_type": "int"}, "parquet")
    own = {"name": "cust_id", "type": "sequence", "start": 1}
    visits = {"name": "visits", "row_count": 4, "generate_columns": [own]}
    config["tables"].append(visits)
    config["targets"]["visits"] = {**config["targets"]["orders"], "path": str(tmp_path / "v.csv")}
    config["relationships"][0]["children"].append({"table": "visits", "columns": ["cust_id"]})
    config = PipelineConfig.model_validate(config).model_dump()
    _refused(lambda: _run(config, "full_frame"), "customers", edit="Generate the key as text")


def test_a_raw_config_with_a_list_of_sources_is_no_crash(tmp_path: Path) -> None:
    config = _job(tmp_path, "csv", "csv")
    config["sources"] = [{"name": n, **source} for n, source in config["sources"].items()]
    run_config_only_checks(config)


def _with_shared_namespace(folder: Path, child: str) -> tuple[str, ...]:
    config = _job(folder, "parquet", child)
    del config["relationships"]
    config = PipelineConfig.model_validate(config).model_dump()
    plan = compile_plan(
        config, profile_source(config), decoy_engine_version="e", sources=NO_SOURCES
    )
    return tuple(w for w in plan.plan_compile.warnings if "namespace_key_types_differ" in w)


def test_a_shared_namespace_without_a_relationship_warns(tmp_path: Path) -> None:
    (warning,) = _with_shared_namespace(tmp_path, "csv")
    assert "'customers'" in warning and "'orders'" in warning and "read_as_text" in warning
    assert _with_shared_namespace(tmp_path, "parquet") == ()


def test_the_split_of_a_namespace_names_both_columns(tmp_path: Path) -> None:
    """The typed form of the warning, for a caller that writes its own text."""
    config = _job(tmp_path, "parquet", "csv")
    del config["relationships"]
    config = PipelineConfig.model_validate(config).model_dump()
    facts = build_source_facts(caller={"customers": pa.schema([("cust_id", pa.int64())])})
    (split,) = namespace_type_splits(config, sources=facts)
    assert split.number == ("customers", "cust_id") and split.text == ("orders", "cust_id")
    text_first = {**config, "tables": config["tables"][::-1]}
    assert namespace_type_splits(text_first, sources=facts) == (split,)
    config["sources"]["customers"]["read_as_text"] = ["cust_id"]
    assert namespace_type_splits(config, sources=facts) == ()


def test_the_warning_finds_the_pair_in_any_column_order(tmp_path: Path) -> None:
    """One table holds both kinds, so neither kind is new when the second table comes."""
    both = pa.table({"cust_id": IDS, "code": [str(i) for i in IDS]})
    text = pa.table({"cust_id": [str(i) for i in IDS], "code": [str(i) for i in IDS]})
    config = _job(tmp_path, "parquet", "parquet", keys=("cust_id", "code"), tables=(both, text))
    del config["relationships"]
    config = PipelineConfig.model_validate(config).model_dump()
    plan = compile_plan(
        config, profile_source(config), decoy_engine_version="e", sources=NO_SOURCES
    )
    (warning,) = [w for w in plan.plan_compile.warnings if "namespace_key_types_differ" in w]
    assert "'cust_id' in table 'customers'" in warning and "in table 'orders'" in warning
