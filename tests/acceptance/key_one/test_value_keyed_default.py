"""KEY-ONE E3 (AT-E1 to E5, E7c to E7f, E10, E14): a default `faker` rule is keyed by its source value.

The shapes that must keep their bytes (AT-E6, E7a, E7b, E9, E11) are pinned by digest in
`test_position_digests.py` and `test_unaffected_configs.py`, recorded before the flip.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pytest

from decoy_engine import KeyedStrategyRequiresSecret, run_config_only_checks
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution import run_pipeline
from decoy_engine.plan import compile_plan
from decoy_engine.profile import profile_source
from decoy_engine.secret_providers import secret_requirements_for_config
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_one._digests import PEOPLE
from tests.acceptance.key_one._helpers import (
    FIRST,
    k_columns,
    one_table_config,
    rows_by_id,
    write_people,
    written_out_k,
)

NAMES = [f"name{i:02d}" for i in range(50)]
# The kind scope of `person_first_name` with no locale, pool size or build config written.
KIND_FIRST_NAME = "kind/person_first_name/default/10000/default"
KIND_CITY = "kind/address_city/default/10000/default"


def _dump(columns: list[dict[str, Any]], tmp_path: Path, **kw: Any) -> dict[str, Any]:
    return PipelineConfig.model_validate(one_table_config(columns, tmp_path, **kw)).model_dump()


def _column(dump: dict[str, Any], name: str) -> dict[str, Any]:
    return next(c for c in dump["tables"][0]["columns"] if c["name"] == name)


def test_default_faker_is_value_keyed(tmp_path: Path) -> None:
    """AT-E1: equal sources agree, a null stays null, and the default equals its written form."""
    rows = rows_by_id(k_columns(), tmp_path)
    assert rows["1"]["first_name"] == rows["3"]["first_name"]
    assert rows["1"]["city"] == rows["3"]["city"]
    assert rows["4"]["city"] is None
    assert rows == rows_by_id(written_out_k(), tmp_path)


@pytest.mark.no_default_secret
def test_refuses_without_secret_before_any_read(tmp_path: Path) -> None:
    """AT-E2: no secret refuses first. The declared source file does not exist, so a read would
    raise a different error; nothing is written."""
    dump = _dump(k_columns(), tmp_path)
    with pytest.raises(KeyedStrategyRequiresSecret) as info:
        run_pipeline(dump, engine_version="key-one-e3")
    assert info.value.code == "keyed_strategy_requires_secret"
    assert not (tmp_path / "out.csv").exists()


def test_secret_walk_on_the_raw_config_names_the_mask_root(tmp_path: Path) -> None:
    """AT-E2, raw half: the walk reads the config before validation and gets the same answer."""
    raw = one_table_config(k_columns(), tmp_path)
    validated = PipelineConfig.model_validate(raw).model_dump()
    assert secret_requirements_for_config(raw) == secret_requirements_for_config(validated)
    assert secret_requirements_for_config(raw) != ()


def test_row_order_does_not_change_values(tmp_path: Path) -> None:
    """AT-E3: rows 5, 3, 1, 4, 2 give each id the values it has in order."""
    order = [4, 2, 0, 3, 1]
    shuffled = {name: [col[i] for i in order] for name, col in PEOPLE.items()}
    assert rows_by_id(k_columns(), tmp_path, data=shuffled) == rows_by_id(k_columns(), tmp_path)


def test_delta_keeps_values_whole_frame_and_chunked(tmp_path: Path) -> None:
    """AT-E4: rows 2 and 3 alone keep their full-run values, and chunks of 2 equal the whole run."""
    full = rows_by_id(k_columns(), tmp_path)
    delta = {name: [col[1], col[2]] for name, col in PEOPLE.items()}
    got = rows_by_id(k_columns(), tmp_path, data=delta)
    assert got == {i: full[i] for i in ("2", "3")}
    chunked = rows_by_id(k_columns(), tmp_path, auto_chunk_threshold_rows=1, chunk_size_rows=2)
    assert chunked == full


def _two_table_config(tmp_path: Path, first: dict[str, Any], second: dict[str, Any]) -> Any:
    return {
        "version": 2,
        "global_settings": {},
        "sources": {
            name: {
                "type": "file",
                "format": "csv",
                "has_header": True,
                "path": str(tmp_path / f"{name}.csv"),
            }
            for name in ("people", "staff")
        },
        "tables": [
            {"name": "people", "columns": [{"name": "id", "strategy": "passthrough"}, first]},
            {"name": "staff", "columns": [{"name": "id", "strategy": "passthrough"}, second]},
        ],
        "targets": {
            name: {"type": "file", "format": "csv", "path": str(tmp_path / f"{name}_out.csv")}
            for name in ("people", "staff")
        },
    }


def _run_two(tmp_path: Path, config: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    tables = {
        name: pa.table({"id": [str(i) for i in range(50)], "first_name": NAMES})
        for name in ("people", "staff")
    }
    for name, table in tables.items():
        pacsv.write_csv(table, tmp_path / f"{name}.csv")
    dump = PipelineConfig.model_validate(config).model_dump()
    result = run_pipeline(
        dump, sources=tables, engine_version="key-one-e3", key_provider=THROWAWAY_KEY_PROVIDER
    )

    def mapping(name: str) -> dict[str, str]:
        rows = result.outputs[name].to_pylist()
        return dict(zip(NAMES, (r["first_name"] for r in rows), strict=True))

    return mapping("people"), mapping("staff")


_FIRST_RULE = {"name": "first_name", "strategy": "faker", "provider": "person_first_name"}


def test_namespace_controls_agreement(tmp_path: Path) -> None:
    """AT-E5: columns of one kind share a scope until each writes its own `namespace`."""
    linked = _two_table_config(tmp_path, dict(_FIRST_RULE), dict(_FIRST_RULE))
    dump = PipelineConfig.model_validate(linked).model_dump()
    namespaces = [t["columns"][1]["namespace"] for t in dump["tables"]]
    assert namespaces == [KIND_FIRST_NAME, KIND_FIRST_NAME]
    people, staff = _run_two(tmp_path, linked)
    assert people == staff

    apart = _two_table_config(
        tmp_path,
        {**_FIRST_RULE, "namespace": "people_names"},
        {**_FIRST_RULE, "namespace": "staff_names"},
    )
    people, staff = _run_two(tmp_path, apart)
    assert any(people[n] != staff[n] for n in NAMES)

    joined = {**_FIRST_RULE, "namespace": "person_name"}
    people, staff = _run_two(tmp_path, _two_table_config(tmp_path, dict(joined), dict(joined)))
    assert people == staff


def test_explicit_reuse_is_value_keyed(tmp_path: Path) -> None:
    """AT-E7d: `cardinality_mode: reuse` with no flag equals the default."""
    reuse = k_columns(first_name={"cardinality_mode": "reuse"}, city={"cardinality_mode": "reuse"})
    assert rows_by_id(reuse, tmp_path) == rows_by_id(k_columns(), tmp_path)


def _refusal_code(columns: list[dict[str, Any]], tmp_path: Path, data: Any = None) -> Any:
    with pytest.raises(Exception) as info:
        rows_by_id(columns, tmp_path, data=data)
    return getattr(info.value, "code", None)


def test_unique_with_no_flag_is_value_keyed_and_one_to_one(tmp_path: Path) -> None:
    """MASK-VALUE-KEYED S2: `unique` takes the keyed default, so equal sources agree and the
    delivered values are one per distinct source."""
    columns = [
        {"name": "id", "strategy": "passthrough"},
        {**FIRST, "cardinality_mode": "unique"},
        {"name": "city", "strategy": "passthrough"},
    ]
    assert _column(_dump(columns, tmp_path, seed=42), "first_name")["deterministic"] is True
    rows = rows_by_id(columns, tmp_path, seed=42)
    assert rows["1"]["first_name"] == rows["3"]["first_name"]
    assert len({r["first_name"] for r in rows.values()}) == 4


def test_explicit_true_with_unique_is_accepted(tmp_path: Path) -> None:
    """MASK-VALUE-KEYED S2: `deterministic: true` with `unique` no longer refuses."""
    columns = [
        {"name": "id", "strategy": "passthrough"},
        {**FIRST, "cardinality_mode": "unique", "deterministic": True, "namespace": "n"},
        {"name": "city", "strategy": "passthrough"},
    ]
    rows = rows_by_id(columns, tmp_path)
    assert len({r["first_name"] for r in rows.values()}) == 4


def _uuid_rows(tmp_path: Path, seed: int) -> list[dict[str, Any]]:
    columns = [
        {"name": "id", "strategy": "passthrough"},
        {"name": "id2", "strategy": "faker", "provider": "uuid"},
    ]
    table = write_people(tmp_path, {"id": ["1", "2", "3"], "id2": ["x", "y", "x"]})
    result = run_pipeline(
        _dump(columns, tmp_path, seed=seed),
        sources={"people": table},
        engine_version="key-one-e3",
        key_provider=THROWAWAY_KEY_PROVIDER,
    )
    return result.outputs["people"].to_pylist()


def test_computed_provider_default(tmp_path: Path) -> None:
    """AT-E7e: a `uuid` rule is value-keyed with no pool, so the seed does not change it."""
    one, two = _uuid_rows(tmp_path, 1), _uuid_rows(tmp_path, 2)
    assert one[0]["id2"] == one[2]["id2"] != one[1]["id2"]
    assert one == two


def test_computed_provider_other_mode_still_refuses(tmp_path: Path) -> None:
    """AT-E7f: a computed provider with `unique` keeps `computed_draw_mode_unsupported`."""
    columns = [
        {"name": "id", "strategy": "passthrough"},
        {"name": "id2", "strategy": "faker", "provider": "uuid", "cardinality_mode": "unique"},
    ]
    data = {"id": ["1", "2"], "id2": ["x", "y"]}
    assert _refusal_code(columns, tmp_path, data) == "computed_draw_mode_unsupported"


def test_explicit_true_without_namespace_on_faker(tmp_path: Path) -> None:
    """AT-E10a: `deterministic: true` with no namespace takes `<table>.<column>`."""
    columns = k_columns(first_name={"deterministic": True})
    assert _column(_dump(columns, tmp_path), "first_name")["namespace"] == KIND_FIRST_NAME
    assert rows_by_id(columns, tmp_path) == rows_by_id(k_columns(), tmp_path)


def test_allow_collisions_without_namespace_on_faker(tmp_path: Path) -> None:
    """AT-E10a: the `allow_collisions` alias takes the same default namespace."""
    columns = k_columns(first_name={"allow_collisions": True})
    assert _column(_dump(columns, tmp_path), "first_name")["namespace"] == KIND_FIRST_NAME


def test_categorical_takes_the_default_mask_namespace(tmp_path: Path) -> None:
    """MASK-VALUE-KEYED S2: a categorical with no namespace takes `mask.categorical`."""
    columns = [
        {"name": "id", "strategy": "passthrough"},
        {
            "name": "city",
            "strategy": "categorical",
            "provider_config": {"categories": ["a", "b"]},
        },
    ]
    assert _column(_dump(columns, tmp_path), "city")["namespace"] == "mask.categorical"


def test_bound_namespace_wins_from_the_namespaces_block(tmp_path: Path) -> None:
    """AT-E10c: a `namespaces:` binding is taken, so there is no `namespace_ambiguity`. The dump
    keeps the kind-scope default; the plan seed carries the bound name."""
    config = one_table_config(k_columns(), tmp_path)
    config["namespaces"] = {"person_name": {"declared_by": ["people.first_name"]}}
    dump = PipelineConfig.model_validate(config).model_dump()
    assert _column(dump, "first_name")["namespace"] == KIND_FIRST_NAME
    assert _column(dump, "city")["namespace"] == KIND_CITY
    write_people(tmp_path)
    plan = compile_plan(
        dump, profile_source(dump, seed=1), decoy_engine_version="test", sources=NO_SOURCES
    )
    [(_, table_seed)] = plan.seed_envelope.per_table
    seeds = dict(table_seed.per_column)
    assert seeds["first_name"].namespace == "person_name"
    assert seeds["city"].namespace == KIND_CITY
    run_pipeline(
        dump,
        sources={"people": write_people(tmp_path)},
        engine_version="key-one-e3",
        key_provider=THROWAWAY_KEY_PROVIDER,
    )


def test_bound_namespace_wins_from_a_relationship(tmp_path: Path) -> None:
    """AT-E10c: a relationship namespace binds parent and child, and both rules take it."""
    config = _two_table_config(tmp_path, dict(_FIRST_RULE), dict(_FIRST_RULE))
    config["relationships"] = [
        {
            "parent": {"table": "people", "columns": ["first_name"]},
            "children": [{"table": "staff", "columns": ["first_name"]}],
            "orphan_policy": "preserve",
            "namespace": "person_name",
        }
    ]
    dump = PipelineConfig.model_validate(config).model_dump()
    assert [t["columns"][1]["namespace"] for t in dump["tables"]] == [
        KIND_FIRST_NAME,
        KIND_FIRST_NAME,
    ]
    for name in ("people", "staff"):
        pacsv.write_csv(pa.table({"id": ["1"], "first_name": ["a"]}), tmp_path / f"{name}.csv")
    plan = compile_plan(
        dump, profile_source(dump, seed=1), decoy_engine_version="test", sources=NO_SOURCES
    )
    for _, table_seed in plan.seed_envelope.per_table:
        assert dict(table_seed.per_column)["first_name"].namespace == "person_name"


def test_dump_revalidates_to_itself(tmp_path: Path) -> None:
    """AT-E10d: the stamp is idempotent."""
    first = _dump(k_columns(), tmp_path)
    assert PipelineConfig.model_validate(first).model_dump() == first


@pytest.mark.parametrize("explicit", [False, True], ids=["default", "explicit-true"])
def test_config_only_checks_accept_the_dump(tmp_path: Path, explicit: bool) -> None:
    """AT-E10e: the config checks and the compiler pass on the validated dump."""
    columns = k_columns(first_name={"deterministic": True} if explicit else {})
    write_people(tmp_path)
    dump = _dump(columns, tmp_path)
    run_config_only_checks(dump)
    plan = compile_plan(
        dump, profile_source(dump, seed=1), decoy_engine_version="test", sources=NO_SOURCES
    )
    [(_, table_seed)] = plan.seed_envelope.per_table
    seeds = dict(table_seed.per_column)
    assert seeds["first_name"].deterministic is True
    assert seeds["first_name"].namespace == KIND_FIRST_NAME


def test_namespaces_share_one_pool_build_and_still_differ(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Value-keyed rules of one provider share a single pool build, whatever their namespaces.

    The namespace picks the entry, so one source value still maps to different fakes in two
    namespaces."""
    from decoy_engine.generation.pool import _builder

    real = _builder.PoolBuilder.build
    builds: list[str] = []

    def counting(self: Any, provider: str, **kw: Any) -> Any:
        builds.append(provider)
        return real(self, provider, **kw)

    monkeypatch.setattr(_builder.PoolBuilder, "build", counting)
    apart = _two_table_config(
        tmp_path,
        {**_FIRST_RULE, "namespace": "people_names"},
        {**_FIRST_RULE, "namespace": "staff_names"},
    )
    people, staff = _run_two(tmp_path, apart)
    assert builds == ["person_first_name"]
    assert any(people[n] != staff[n] for n in NAMES)
