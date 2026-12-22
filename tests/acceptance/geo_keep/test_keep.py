"""GEO-KEEP G2 acceptance: delivery of a kept state, the draw's scope and its determinism."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.generation.composite import locality
from decoy_engine.keyprovider import SecretKeyProvider
from tests.acceptance.geo_keep._delivery import (
    TABLE,
    deliver,
    group_columns,
    rows,
    source_table,
    warning_counts,
)

TX = ("Houston", "TX", "77001")


def _houston(n: int = 40, state: str = "TX") -> pa.Table:
    return source_table(["Houston"] * n, [state] * n, ["77001"] * n)


@pytest.mark.parametrize("route", ["whole", "sequential"])
@pytest.mark.parametrize("text", [pa.string(), pa.large_string()])
def test_k1_kept_state_is_delivered_with_its_value_and_type(
    tmp_path: Path, route: str, text: pa.DataType
) -> None:
    states = ["TX", "tx", "Texas ", "Tex", "N/A", "", None]
    n = len(states)
    table = source_table(["Houston"] * n, states, ["77001"] * n, text=text)
    dtype = "large_string" if text == pa.large_string() else "string"
    result = deliver(group_columns(dtype=dtype), table, tmp_path, route=route)
    out = result.outputs[TABLE]
    assert out.schema.field("state").type == text
    assert out.column("state").to_pylist() == states
    # An ordinary passthrough of the same width still narrows to `string`.
    # An unrelated seed may carry a free-form `keep`: it keeps nothing and changes no output.
    plain = [
        {
            "name": "note",
            "dtype": "string",
            "strategy": "passthrough",
            "provider_config": {"keep": ["note"]},
        }
    ]
    noted = table.append_column("note", pa.array(["x"] * n, type=text))
    out = deliver(
        group_columns(dtype=dtype) + plain, noted, tmp_path / "plain", route=route
    ).outputs[TABLE]
    assert out.schema.field("note").type == pa.string()
    assert out.schema.field("state").type == text


def test_k2_known_state_gives_a_row_of_that_state(tmp_path: Path) -> None:
    loc = locality()
    codes = sorted(loc.state_runs)
    assert len(codes) == 51
    table = source_table(["Zzzz"] * 51, codes, ["00000"] * 51)
    out = rows(deliver(group_columns(), table, tmp_path))
    for row in out:
        assert (row["city"], row["state"], row["zip"]) in loc.triple_set


def test_k3_same_tuple_same_output_and_the_kept_spelling_keys_the_draw(tmp_path: Path) -> None:
    a = rows(deliver(group_columns(), _houston(40), tmp_path / "a"))
    shuffled = source_table(["Houston", "Dallas"] * 20, ["TX"] * 40, ["77001", "75201"] * 20)
    b = rows(deliver(group_columns(), shuffled, tmp_path / "b"))
    by_source = {}
    for src, out in zip(
        zip(shuffled.column("city").to_pylist(), shuffled.column("zip").to_pylist(), strict=True),
        b,
        strict=True,
    ):
        by_source.setdefault(src, set()).add((out["city"], out["zip"]))
    assert all(len(v) == 1 for v in by_source.values())
    assert len({(r["city"], r["zip"]) for r in a}) == 1
    tx = rows(deliver(group_columns(), _houston(1, "TX"), tmp_path / "c"))[0]
    texas = rows(deliver(group_columns(), _houston(1, "Texas"), tmp_path / "d"))[0]
    assert (tx["city"], tx["zip"]) != (texas["city"], texas["zip"])
    for r in (tx, texas):
        assert (r["city"], "TX", r["zip"]) in locality().triple_set


def test_k3_sequential_route_matches_whole_frame(tmp_path: Path) -> None:
    table = source_table(
        ["Houston", "Dallas", "Austin"] * 6,
        ["TX", "tx", "Texas"] * 6,
        ["77001", "75201", "78701"] * 6,
    )
    whole = rows(deliver(group_columns(), table, tmp_path / "w"))
    seq = rows(deliver(group_columns(), table, tmp_path / "s", route="sequential"))
    assert [(r["city"], r["zip"]) for r in whole] == [(r["city"], r["zip"]) for r in seq]


def test_k3_rotated_mask_key_changes_the_output(tmp_path: Path) -> None:
    other = SecretKeyProvider(b"another-throwaway-secret-0123456789", key_version="v2")
    table = source_table(["Houston"] * 12, ["TX"] * 12, [f"770{i:02d}" for i in range(12)])
    a = rows(deliver(group_columns(), table, tmp_path / "a"))
    b = rows(deliver(group_columns(), table, tmp_path / "b", key_provider=other))
    assert [(r["city"], r["zip"]) for r in a] != [(r["city"], r["zip"]) for r in b]


def test_k4_output_leaves_the_source_city_and_zip(tmp_path: Path) -> None:
    out = rows(deliver(group_columns(), _houston(200), tmp_path))
    assert all(r["city"] != "Houston" and r["zip"] != "77001" for r in out)
    assert all(r["state"] == "TX" for r in out)


def test_k5_unknown_state_draws_from_the_whole_table_and_is_counted(tmp_path: Path) -> None:
    states = ["Tex", "N/A", "AE", None] * 5
    n = len(states)
    table = source_table(["Houston"] * n, states, ["77001"] * n)
    result = deliver(group_columns(), table, tmp_path)
    for r in rows(result):
        assert (r["city"], r["zip"]) in locality().city_zip_set
        assert r["city"] != "Houston" and r["zip"] != "77001"
    assert warning_counts(result)["locality_keep_unknown_value"] == n
    for w in result.warnings:
        assert all(isinstance(v, (str, int)) for v in w.detail.values())


def test_k6_null_members_stay_null(tmp_path: Path) -> None:
    table = source_table([None, None, "Houston"], ["TX", None, "TX"], ["77001", None, None])
    out = rows(deliver(group_columns(), table, tmp_path))
    assert out[0]["city"] is None
    assert out[0]["zip"] not in (None, "77001")
    assert out[1]["city"] is None and out[1]["zip"] is None
    assert out[2]["zip"] is None and out[2]["city"] is not None


def test_k12_dc_candidates_are_counted(tmp_path: Path) -> None:
    dc = [z for c, s, z in locality().triples if s == "DC"]
    table = source_table(["Washington"] * 7, ["DC"] * 7, dc[:7])
    result = deliver(group_columns(), table, tmp_path)
    assert warning_counts(result)["locality_small_candidate_set"] == 7
    out = rows(deliver(group_columns(), _houston(), tmp_path / "tx"))
    assert out and "locality_small_candidate_set" not in warning_counts(
        deliver(group_columns(), _houston(), tmp_path / "tx2")
    )


def test_t9_full_mask_never_returns_the_source_state(tmp_path: Path) -> None:
    n = 400
    loc = locality()
    tx = [t for t in loc.triples if t[1] == "TX"][:n]
    table = source_table([t[0] for t in tx], [t[1] for t in tx], [t[2] for t in tx])
    out = rows(deliver(group_columns(keep=False), table, tmp_path))
    assert all(r["state"] != "TX" for r in out)
    assert all((r["city"], r["state"], r["zip"]) in loc.triple_set for r in out)


def test_k11_address_street_never_repeats_the_source_street(tmp_path: Path) -> None:
    n = 60
    table = source_table(["Houston"] * n, ["TX"] * n, ["77001"] * n, streets=["1 Main St"] * n)
    result = deliver(group_columns("composite_address"), table, tmp_path)
    out = rows(result)
    assert all(r["street_address"] not in (None, "1 Main St") for r in out)
    assert all(r["city"] != "Houston" and r["state"] == "TX" for r in out)


def _bindings(columns: list[dict[str, object]], tmp: Path, table: str = "t") -> dict[object, str]:
    from decoy_engine.config import PipelineConfig
    from decoy_engine.relationships import composite_bindings
    from tests.acceptance.geo_keep._delivery import raw_config

    raw = raw_config(columns, tmp)  # type: ignore[arg-type]
    raw["tables"][0]["name"] = table
    config = PipelineConfig.model_validate(raw).model_dump()
    bound, _ = composite_bindings(config)
    return {group: ns for (_t, group), ns in bound.items()}


def test_k9_keep_and_full_groups_have_different_namespaces(tmp_path: Path) -> None:
    keep = _bindings(group_columns(), tmp_path)
    full = _bindings(group_columns(keep=False), tmp_path)
    assert set(keep.values()).isdisjoint(full.values())


def test_k5_only_null_and_unknown_states_are_counted(tmp_path: Path) -> None:
    states = ["TX", "Tex", "TX", None, "Texas", "N/A"]
    n = len(states)
    table = source_table(["Houston"] * n, states, ["77001"] * n)
    counts = warning_counts(deliver(group_columns(), table, tmp_path))
    assert counts["locality_keep_unknown_value"] == 3


def test_k1_default_csv_delivers_tx_and_reads_na_as_null(tmp_path: Path) -> None:
    """The engine's CSV reader turns `N/A` into null; the kept state is delivered as it reads."""
    from decoy_engine.profile._readers_csv import CsvFileSource

    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "in.csv"
    path.write_text(
        "rid,city,state,zip\nr0,Houston,TX,77001\nr1,Houston,N/A,77001\n", encoding="utf-8"
    )
    frame = CsvFileSource(path=path).to_frame()
    table = pa.Table.from_pandas(frame, preserve_index=False).cast(
        pa.schema([(n, pa.string()) for n in frame.columns])
    )
    assert table["state"].to_pylist() == ["TX", None]
    assert [r["state"] for r in rows(deliver(group_columns(), table, tmp_path / "run"))] == [
        "TX",
        None,
    ]


def test_k3_a_changed_global_seed_gives_the_same_tuples(tmp_path: Path) -> None:
    table = _houston(30)
    a = rows(deliver(group_columns(), table, tmp_path / "a"))
    b = rows(
        deliver(group_columns(), table, tmp_path / "b", extras={"global_settings": {"seed": 4242}})
    )
    assert a == b


def test_k3_two_tables_give_the_same_output_for_the_same_tuple(tmp_path: Path) -> None:
    from decoy_engine.config import PipelineConfig
    from decoy_engine.execution import run_pipeline
    from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
    from tests.acceptance.geo_keep._delivery import raw_config

    table = _houston(30)
    tmp_path.mkdir(parents=True, exist_ok=True)
    raw = raw_config(group_columns(), tmp_path)
    second = {**raw["tables"][0], "name": "u"}
    raw["tables"].append(second)
    raw["sources"]["u"] = {"type": "file", "format": "parquet", "path": str(tmp_path / "u.parquet")}
    raw["targets"]["u"] = {
        "type": "file",
        "format": "parquet",
        "path": str(tmp_path / "u.out.parquet"),
    }
    pq.write_table(table, tmp_path / "t.parquet")
    pq.write_table(table, tmp_path / "u.parquet")
    result = run_pipeline(
        PipelineConfig.model_validate(raw).model_dump(),
        sources={"t": table, "u": table},
        engine_version="geo-keep",
        key_provider=THROWAWAY_KEY_PROVIDER,
        execution_mode="full_frame",
    )
    assert result.outputs["t"].to_pylist() == result.outputs["u"].to_pylist()


def test_k3_forced_chunking_is_refused(tmp_path: Path) -> None:
    from decoy_engine.config import PipelineConfig
    from decoy_engine.execution._chunked import check_chunked_compatibility
    from decoy_engine.plan import PlanCompileError
    from decoy_engine.providers_v2 import get_default_registry
    from tests.acceptance.geo_keep._delivery import raw_config

    config = PipelineConfig.model_validate(raw_config(group_columns(), tmp_path)).model_dump()
    with pytest.raises(PlanCompileError) as err:
        check_chunked_compatibility(config, table=TABLE, registry=get_default_registry())
    assert err.value.code == "strategy_not_chunk_safe"


def test_k3_each_role_is_judged_by_its_own_declaration(tmp_path: Path) -> None:
    """`string` city and zip beside a `large_string` kept state is valid and keeps its widths."""
    table = source_table(["Houston"] * 6, ["TX"] * 6, ["77001"] * 6)
    table = table.set_column(2, "state", pa.array(["TX"] * 6, type=pa.large_string()))
    columns = group_columns()
    for column in columns:
        if column["name"] == "state":
            column["dtype"] = "large_string"
    out = deliver(columns, table, tmp_path).outputs[TABLE]
    assert out.schema.field("state").type == pa.large_string()
    assert out.schema.field("city").type == pa.string()
    assert out.column("state").to_pylist() == ["TX"] * 6


def test_k3_text_width_is_not_a_refusal(tmp_path: Path) -> None:
    """`string` and `large_string` are one text family: arrays wider than the declaration draw,
    and the kept state keeps the reader's array."""
    table = source_table(["Houston"] * 6, ["TX"] * 6, ["77001"] * 6, text=pa.large_string())
    out = deliver(group_columns(), table, tmp_path).outputs[TABLE]
    assert out.schema.field("state").type == pa.large_string()
    assert out.column("state").to_pylist() == ["TX"] * 6
    assert all(c != "Houston" for c in out.column("city").to_pylist())


def _run_file_job(tmp_path: Path, columns: list[dict[str, Any]], fmt: str) -> pa.Table:
    """A job whose one source is read from disk by the engine's own reader (no resident table)."""
    from decoy_engine.config import PipelineConfig
    from decoy_engine.execution import run_pipeline
    from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
    from tests.acceptance.geo_keep._delivery import raw_config

    raw = raw_config(columns, tmp_path)
    raw["sources"][TABLE] = {"type": "file", "format": fmt, "path": str(tmp_path / f"t.{fmt}")}
    if fmt == "csv":
        raw["sources"][TABLE]["has_header"] = True
    result = run_pipeline(
        PipelineConfig.model_validate(raw).model_dump(),
        engine_version="geo-keep",
        key_provider=THROWAWAY_KEY_PROVIDER,
        execution_mode="full_frame",
    )
    assert result.outputs == {}  # a file target is written, not returned
    return pq.read_table(tmp_path / "t.out.parquet")


def test_k3_a_parquet_large_string_file_under_a_string_declaration_draws(tmp_path: Path) -> None:
    tmp_path.mkdir(parents=True, exist_ok=True)
    table = source_table(["Houston"] * 6, ["TX"] * 6, ["77001"] * 6, text=pa.large_string())
    pq.write_table(table, tmp_path / "t.parquet")
    out = _run_file_job(tmp_path, group_columns(dtype="string"), "parquet")
    assert out.column("state").to_pylist() == ["TX"] * 6
    assert all(c is not None and c != "Houston" for c in out.column("city").to_pylist())


def test_k3_a_csv_file_under_a_large_string_declaration_draws(tmp_path: Path) -> None:
    tmp_path.mkdir(parents=True, exist_ok=True)
    lines = ["rid,city,state,zip"] + [f"r{i},Houston,TX,77001" for i in range(6)]
    (tmp_path / "t.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = _run_file_job(tmp_path, group_columns(dtype="large_string"), "csv")
    assert out.column("state").to_pylist() == ["TX"] * 6
    assert all(c is not None and c != "Houston" for c in out.column("city").to_pylist())


def test_k3_the_public_adapter_runs_a_keep_plan_and_is_reusable(tmp_path: Path) -> None:
    """`select_execution_adapter().run(plan, source)` holds no job state: a matching keep plan
    draws, and the same adapter runs a second plan."""
    from decoy_engine.config import PipelineConfig
    from decoy_engine.contracts.column_shape import NO_SOURCES
    from decoy_engine.execution._chunked_profile import first_chunk_profile
    from decoy_engine.execution._substrate import select_execution_adapter
    from decoy_engine.plan import compile_plan
    from decoy_engine.providers_v2 import get_default_registry
    from decoy_engine.relationships import RelationshipGraph, build_namespace_registry
    from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
    from tests.acceptance.geo_keep._delivery import raw_config

    adapter = select_execution_adapter()
    for n, text in ((6, pa.string()), (9, pa.large_string())):
        table = source_table(["Houston"] * n, ["TX"] * n, ["77001"] * n, text=text)
        config = PipelineConfig.model_validate(
            raw_config(group_columns(), tmp_path / str(n))
        ).model_dump()
        profile = first_chunk_profile(table, table=TABLE, engine_version="geo-keep")
        plan = compile_plan(
            config, profile, decoy_engine_version="geo-keep", no_profile=True, sources=NO_SOURCES
        )
        result = adapter.run(
            plan,
            {TABLE: table},
            registry=get_default_registry(),
            relationship_graph=RelationshipGraph(edges=(), ordering=()),
            namespace_registry=build_namespace_registry(config, profile),
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
        out = result.outputs[TABLE]
        assert out.column("state").to_pylist() == ["TX"] * n
        assert all(c != "Houston" for c in out.column("city").to_pylist())
