"""A registered Faker function stays in its process, so an isolated run that needs one is refused."""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine._config_text import config_root_position
from decoy_engine.config import PipelineConfig
from decoy_engine.determinism import fresh_seed
from decoy_engine.execution import run_pipeline_isolated
from decoy_engine.execution._probe import probe_peak_bytes
from decoy_engine.execution.isolated._functions import registered_functions_of
from decoy_engine.execution.pipeline._native_notice import child_lacks_function
from decoy_engine.generation.composite import COMPOSITES, OPTIONAL_FIELDS_KEY
from decoy_engine.generation.pool._builder import PoolBuilder
from decoy_engine.plan import PlanCompileError
from decoy_engine.providers import register_faker_provider, unregister_faker_provider
from decoy_engine.providers_v2 import register_faker_provider_v2
from decoy_engine.providers_v2._adapter import ProviderSpec
from decoy_engine.providers_v2._faker_adapter import _unregister_faker_provider_v2

SOURCE = pa.table({"c": ["a", "b"], "d": ["x", "y"], "j": ['{"v": "a"}', '{"v": "b"}']})


def _on_disk(config: dict[str, Any], table: pa.Table, folder: Path) -> dict[str, pa.Table]:
    """Write the source that `config` names: a run checks its columns first."""
    path = folder / "t.parquet"
    pq.write_table(table, path)
    config["sources"]["t"]["path"] = str(path)
    return {"t": table}


@pytest.fixture
def register() -> Iterator[Callable[..., None]]:
    undo: list[Callable[[], None]] = []

    def add(name: str, *, generate: bool = False) -> None:
        if generate:
            register_faker_provider(name, lambda fake: "mine")
            undo.append(lambda: unregister_faker_provider(name))
        else:
            register_faker_provider_v2(name, lambda fake: "mine")
            undo.append(lambda: _unregister_faker_provider_v2(name))

    yield add
    for step in undo:
        step()


def _mask(*columns: dict[str, Any]) -> dict[str, Any]:
    named = {column["name"] for column in columns}
    kept = [{"name": n, "strategy": "passthrough"} for n in SOURCE.column_names if n not in named]
    return _job(
        {"name": "t", "columns": [*columns, *kept]}, {"t": {**_FILE, "path": "/x/t.parquet"}}
    )


def _generate(**column: Any) -> dict[str, Any]:
    return _job({"name": "t", "row_count": 2, "generate_columns": [{"name": "c", **column}]}, {})


_FILE = {"type": "file", "format": "parquet"}


def _job(table: dict[str, Any], sources: dict[str, Any]) -> dict[str, Any]:
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "targets": {"t": {**_FILE, "path": "/x/out.parquet"}},
        "tables": [table],
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _faker(provider: str, **extra: Any) -> dict[str, Any]:
    return {"name": "c", "strategy": "faker", "provider": provider, "namespace": "n", **extra}


def _group(provider: str, options: dict[str, Any], *names: str) -> dict[str, Any]:
    entry = {
        "strategy": "faker",
        "provider": provider,
        "namespace": "n",
        "provider_config": options,
    }
    columns = [{"name": n, **entry, "coherent_with": [m for m in names if m != n]} for n in names]
    return _job({"name": "t", "columns": columns}, {"t": {**_FILE, "path": "/x/t.parquet"}})


_ITEMS = [{"column": "c", "provider": "address_city"}, {"column": "d", "provider": "address_state"}]
_RULE = {"target": "$.v", "strategy": "faker", "strategy_config": {"provider": "address_city"}}
_OWN = {**_RULE, "strategy_config": {"provider": "address_state"}}
_NESTED = {
    "name": "j",
    "strategy": "nested",
    "namespace": "n",
    "provider_config": {"rules": [_RULE]},
}


@pytest.mark.parametrize(
    ("config", "name", "path"),
    [
        (_mask(_faker("address_city")), "address_city", "columns.c.provider"),
        (
            _mask(_NESTED),
            "address_city",
            "columns.j.provider_config.rules[0].strategy_config.provider",
        ),
        (
            _group("composite_custom", {"bundle": _ITEMS}, "c", "d"),
            "address_state",
            "columns.c.provider_config.bundle[1].provider",
        ),
        (
            _group("composite_name_email", {}, "first_name", "last_name", "email"),
            "person_last_name",
            "columns.first_name.provider",
        ),
        (
            _generate(type="provider", provider="address_city"),
            "address_city",
            "generate_columns.c.provider",
        ),
        (
            _generate(type="provider", provider="composite_person", field="first_name"),
            "person_dob",
            "generate_columns.c.provider",
        ),
    ],
    ids=["column", "nested", "bundle", "composite", "generate", "generate composite"],
)
def test_a_job_that_draws_from_a_registered_function_is_refused_before_the_child_starts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    register: Callable[..., None],
    config: dict[str, Any],
    name: str,
    path: str,
) -> None:
    def no_child(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a child was started")

    monkeypatch.setattr("decoy_engine.execution._isolated_run.subprocess.Popen", no_child)
    register(name)
    names = [c["name"] for c in config["tables"][0].get("columns") or []]
    config = copy.deepcopy(config)
    table = pa.table({n: ["a", "b"] for n in names})
    sources = _on_disk(config, table, tmp_path) if names else {}
    with pytest.raises(PlanCompileError) as caught:
        run_pipeline_isolated(config, sources, engine_version="0.0.0-test")
    assert caught.value.code == "isolated_function_not_carried"
    assert (caught.value.path, caught.value.reference) == (f"tables.t.{path}", name)
    assert f"registered for {name}" in str(caught.value)


@pytest.mark.parametrize("faker_type", ["city", "custom.fruit", "no_such_type"])
def test_a_generated_faker_column_with_a_registered_function_is_refused(
    register: Callable[..., None], faker_type: str
) -> None:
    name = "word" if faker_type == "no_such_type" else faker_type
    register(name, generate=True)
    config = _generate(type="faker", faker_type="city")
    config["tables"][0]["generate_columns"][0]["faker_type"] = faker_type
    with pytest.raises(PlanCompileError) as caught:
        run_pipeline_isolated(config, {}, engine_version="0.0.0-test")
    assert caught.value.path == "tables.t.generate_columns.c.faker_type"
    assert caught.value.reference == name
    assert "call run_pipeline, or remove the function" in str(caught.value)


def test_a_function_that_the_job_does_not_use_changes_nothing(
    tmp_path: Path, register: Callable[..., None]
) -> None:
    register("person_name")
    register("custom.fruit", generate=True)
    config = _mask({"name": "c", "strategy": "redact"})
    sources = _on_disk(config, SOURCE, tmp_path)
    result = run_pipeline_isolated(config, sources, engine_version="0.0.0-test")
    assert (result.outcome, result.isolated) == ("completed", True)


@pytest.mark.parametrize(
    "column",
    [
        {"name": "c", "strategy": "redact", "provider": "address_city"},
        {**_NESTED, "provider": "address_city", "provider_config": {"rules": [_OWN]}},
    ],
    ids=["another strategy", "each child names its own"],
)
def test_a_provider_that_the_column_never_draws_from_changes_nothing(
    register: Callable[..., None], column: dict[str, Any]
) -> None:
    register("address_city")
    config = _mask(column)
    assert list(registered_functions_of(config)) == []
    assert not child_lacks_function(config)


def test_a_composite_draws_whatever_strategy_its_columns_name(
    register: Callable[..., None],
) -> None:
    register("person_last_name")
    config = _group("composite_name_email", {}, "first_name", "last_name", "email")
    for column in config["tables"][0]["columns"]:
        column["strategy"] = "redact"
    assert {name for _, name in registered_functions_of(config)} == {"person_last_name"}


def test_a_child_without_a_provider_draws_from_the_one_of_its_column(
    register: Callable[..., None],
) -> None:
    register("address_city")
    child = {"target": "$.v", "strategy": "faker", "strategy_config": {}}
    config = _mask({**_NESTED, "provider": "address_city", "provider_config": {"rules": [child]}})
    ((place, name),) = registered_functions_of(config)
    assert (config_root_position(*place).key, name) == (
        "tables.t.columns.j.provider",
        "address_city",
    )


def test_a_run_in_this_process_draws_from_the_function(tmp_path: Path) -> None:
    register_faker_provider_v2("address_city", lambda fake: f"mine-{fake.random_int(1, 10**6)}")
    try:
        config = _mask(_faker("address_city"))
        config["tables"][0]["columns"][0]["deterministic"] = False
        result = run_pipeline_isolated(
            config, _on_disk(config, SOURCE, tmp_path), engine_version="0.0.0-test", isolate=False
        )
    finally:
        _unregister_faker_provider_v2("address_city")
    assert result.outputs is not None
    assert all(cell.startswith("mine-") for cell in result.outputs["t"]["c"].to_pylist())


def test_the_probe_does_not_measure_such_a_job(register: Callable[..., None]) -> None:
    def no_run(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the probe started a child")

    register("address_city")
    table = pa.table({"c": ["a"] * 4000, "d": ["x"] * 4000, "j": ["{}"] * 4000})
    result = probe_peak_bytes(
        _mask(_faker("address_city")),
        {"t": table},
        reference_table="t",
        target_rows=4000,
        floor_rows=10,
        run_isolated=no_run,
        engine_version="0.0.0-test",
    )
    assert (result.conclusive, result.reason) == (False, "probe not run: registered_function")


@pytest.mark.parametrize("name", sorted(COMPOSITES))
def test_a_composite_lists_every_provider_it_draws_from(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    if name == "composite_custom":
        assert COMPOSITES[name].draws == ()  # each item of the bundle is a place of its own
        return
    drawn: set[str] = set()
    build = PoolBuilder.build

    def record(self: Any, **kwargs: Any) -> Any:
        drawn.add(kwargs["provider"])
        return build(self, **kwargs)

    monkeypatch.setattr(PoolBuilder, "build", record)
    descriptor = COMPOSITES[name]
    fields = frozenset(descriptor.optional_columns)
    generator = descriptor.factory("n", None, {OPTIONAL_FIELDS_KEY: fields})
    spec = ProviderSpec(
        locale="en_US", deterministic=True, namespace="n", seed=fresh_seed(), extra={}
    )
    generator.generate_bundle(spec, 2, source=pd.Series(["a", "b"]), deterministic=True)
    assert drawn == set(descriptor.draws)
