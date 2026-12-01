"""GEN-STREAM-ALL S2b: a `provider` column streams, and its bytes equal the whole-table draw.

The oracle is the whole-table generator (`_generate_tables_from_config`), which still draws a
provider column through `provider_table_values`. Each case also asserts the core took the streamed
path, so a column that fell back to the whole-table route cannot pass by comparing it to itself.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.generation import _plan_entry
from decoy_engine.generation._admission import ADMISSION_MATRIX, classify_plan
from decoy_engine.generation._streamed import (
    GenerationResult,
    GenerationUnboundedError,
    run_generation,
)
from decoy_engine.generation.pool import GenerationError
from decoy_engine.generation.synthesize import _generate_tables_from_config
from decoy_engine.providers_v2 import ProviderError, get_default_registry
from tests.parity import _f0_fixtures as fx
from tests.parity._fr0_support import plan_of
from tests.unit.generation.stream._support import ipc_bytes

ROWS = 300
_BATCHES = (1, 7, 4096)
# One provider per streamed draw path: a pooled Faker or Mimesis provider and a keyed identifier.
POOL_PROVIDERS = ("person_first_name", "person_email", "address_city", "lorem_text")
KEYED_PROVIDERS = ("synthetic_npi", "synthetic_ssn")
STREAMED = (*POOL_PROVIDERS, *KEYED_PROVIDERS)


def _plan_parts(
    cols: list[dict[str, Any]], rows: int = ROWS
) -> tuple[dict[str, Any], dict[str, Any]]:
    config = fx.config([fx.table("t", rows, cols)])
    prepared = _plan_entry._prepare(plan_of(config), "test")
    return prepared.config, prepared.run_kwargs()


def _col(provider: str, name: str = "x", **extra: Any) -> dict[str, Any]:
    return {"name": name, "type": "provider", "provider": provider, **extra}


def _streamed(
    config: dict[str, Any], kwargs: dict[str, Any], batch: int, **run: Any
) -> GenerationResult:
    return run_generation(config, batch_rows=batch, legacy_kwargs=kwargs, **run)


@pytest.mark.parametrize("null_probability", [None, 0.3])
@pytest.mark.parametrize("provider", STREAMED)
def test_streamed_values_equal_the_whole_table_draw(
    provider: str, null_probability: float | None
) -> None:
    extra: dict[str, Any] = (
        {} if null_probability is None else {"null_probability": null_probability}
    )
    config, kwargs = _plan_parts([_col(provider, **extra)])
    legacy = _generate_tables_from_config(config, **kwargs)["t"]
    assert len(set(legacy.column("x").to_pylist())) > 1
    for batch in _BATCHES:
        result = _streamed(config, kwargs, batch)
        assert result.reason == "no_sink"
        assert result.tables is not None
        got = result.tables["t"]
        assert got.column("x").to_pylist() == legacy.column("x").to_pylist()
        assert ipc_bytes(got) == ipc_bytes(legacy)
        assert got.schema.field("x").type == pa.string()


def test_an_uneven_partition_gives_the_same_values() -> None:
    config, kwargs = _plan_parts([_col("person_email", null_probability=0.3)])
    whole = _streamed(config, kwargs, ROWS).tables
    parts = run_generation(
        config, legacy_kwargs=kwargs, partition=lambda _t, n: [1, 6, n - 7]
    ).tables
    assert whole is not None and parts is not None
    assert parts["t"].column("x").to_pylist() == whole["t"].column("x").to_pylist()


def test_the_keyed_draw_uses_the_global_row_number() -> None:
    config, kwargs = _plan_parts([_col("synthetic_npi")], rows=50)
    legacy = _generate_tables_from_config(config, **kwargs)["t"].column("x").to_pylist()
    parts = run_generation(
        config, legacy_kwargs=kwargs, partition=lambda _t, n: [20, 5, n - 25]
    ).tables
    assert parts is not None and parts["t"].column("x").to_pylist() == legacy
    assert len(set(legacy)) == 50


def test_a_provider_column_beside_other_streamed_columns_stays_streamed() -> None:
    cols: list[dict[str, Any]] = [
        {"name": "id", "type": "sequence", "start": 1},
        _col("person_first_name"),
        {"name": "c", "type": "categorical", "categories": ["a", "b"]},
    ]
    config, kwargs = _plan_parts(cols)
    result = _streamed(config, kwargs, 50)
    assert result.reason == "no_sink" and result.declines == ()


@pytest.mark.parametrize(
    ("provider", "extra", "reason"),
    [
        ("address_full", {}, "provider_draw_path_declined:batch"),
        ("random_choice", {}, "provider_draw_path_declined:batch"),
        ("uuid", {}, "provider_draw_path_declined:batch"),
        ("person_first_name", {"field": "first_name", "group": "g"}, "provider_composite_group"),
        ("no_such_provider", {}, "provider_unresolved"),
    ],
)
def test_a_shape_with_no_stream_is_declined_with_its_reason(
    provider: str, extra: dict[str, Any], reason: str
) -> None:
    config = fx.config([fx.table("t", 40, [_col(provider, **extra)])])
    column = classify_plan(config).columns[0]
    assert (column.eligible, column.reason) == (False, reason)


def test_a_seeded_batch_provider_cannot_continue_across_calls() -> None:
    """The probe behind the `batch` decline: two calls restart the seeded Faker."""
    from decoy_engine.providers_v2 import ProviderSpec

    registry = get_default_registry()
    adapter = registry.get_adapter("address_full")
    spec = ProviderSpec(
        locale="en_US", deterministic=False, namespace="probe", seed=b"\x00" * 7 + b"\x05"
    )
    first = list(adapter.generate_batch("address_full", spec=spec, count=3))
    again = list(adapter.generate_batch("address_full", spec=spec, count=3))
    assert first == again


def test_the_matrix_row_is_admitted() -> None:
    assert ADMISSION_MATRIX["provider"][0] is True


def test_a_declined_provider_shape_runs_the_resident_route_with_equal_bytes() -> None:
    config, kwargs = _plan_parts([_col("address_full")], rows=40)
    result = _streamed(config, kwargs, 7)
    assert result.reason == "legacy:t.x:provider_draw_path_declined:batch"
    legacy = _generate_tables_from_config(config, **kwargs)["t"]
    assert result.tables is not None
    assert result.tables["t"].column("x").to_pylist() == legacy.column("x").to_pylist()


# A6 (provider half)


def _combined() -> tuple[dict[str, Any], dict[str, Any]]:
    cols: list[dict[str, Any]] = [
        {"name": "id", "type": "sequence", "start": 1},
        {"name": "l", "type": "lookup", "codeset": "hcpcs"},
        _col("person_first_name", "p"),
        _col("synthetic_npi", "k"),
    ]
    return _plan_parts(cols, rows=200)


def test_sequence_lookup_and_provider_stream_together_to_a_bounded_sink(tmp_path: Path) -> None:
    config, kwargs = _combined()
    result = _streamed(config, kwargs, 64, sink=ParquetTransactionalSink(tmp_path / "out"))
    assert result.mode == "streamed" and result.reason == "eligible"
    assert result.declines == ()
    written = pq.read_table(tmp_path / "out" / "t.parquet")
    legacy = _generate_tables_from_config(config, **kwargs)["t"]
    for name in ("id", "l", "p", "k"):
        assert written.column(name).to_pylist() == legacy.column(name).to_pylist()


def test_a_byte_ceiling_refuses_before_any_provider_draw(monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy_engine.generation.pool import PoolBuilder

    calls: list[str] = []
    real = PoolBuilder.build

    def counting(self: Any, *a: Any, **k: Any) -> Any:
        calls.append("build")
        return real(self, *a, **k)

    monkeypatch.setattr(PoolBuilder, "build", counting)
    config, kwargs = _combined()
    with pytest.raises(GenerationUnboundedError) as exc:
        _streamed(config, kwargs, 64, budget_bytes=256 * 1024 * 1024)
    assert exc.value.code == reasons.runtime.GENERATION_COLUMN_UNBOUNDED
    assert calls == []


def test_a_computed_provider_has_a_registered_decline() -> None:
    config = fx.config([fx.table("t", 40, [_col("random_choice")])])
    column = classify_plan(config).columns[0]
    assert not column.eligible and column.reason == "provider_draw_path_declined:batch"


# A5 error cell

SENTINEL = "SENTINEL-4c91e7"


@pytest.mark.parametrize("provider", ["person_first_name", "synthetic_npi"])
def test_a_provider_failure_on_the_streamed_route_has_the_fixed_text(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.generation.pool import PoolBuilder

    def boom(*a: Any, **k: Any) -> Any:
        raise ProviderError(code="x", message=SENTINEL)

    registry = get_default_registry()
    monkeypatch.setattr(PoolBuilder, "build", boom)
    monkeypatch.setattr(type(registry.get_adapter("synthetic_npi")), "generate", boom)
    config, kwargs = _plan_parts([_col(provider)], rows=40)
    assert classify_plan(config).columns[0].eligible, "the cell must run on the streamed route"
    with pytest.raises(GenerationError) as exc:
        _streamed(config, kwargs, 7)
    err = exc.value
    assert err.code == reasons.runtime.GENERATION_PROVIDER_FAILED
    assert SENTINEL not in str(err)
    assert err.__cause__ is None and err.__context__ is None


# A custom callback can return a datetime or None; both routes must convert the picks alike.


def test_a_custom_callback_provider_keeps_the_resident_route_and_bytes() -> None:
    from datetime import datetime

    from decoy_engine.providers_v2 import register_faker_provider_v2
    from decoy_engine.providers_v2._faker_adapter import _unregister_faker_provider_v2

    register_faker_provider_v2(
        "person_dob", lambda f: datetime(2000, 1, 1) if f.random.getrandbits(1) else None
    )
    try:
        config, kwargs = _plan_parts([_col("person_dob")], rows=30)
        resident = _generate_tables_from_config(config, **kwargs)["t"]
        assert "NaT" in resident.column("x").to_pylist()
        assert classify_plan(config).columns[0].reason == "provider_custom_callback"
        for batch in (1, 7, 30):
            result = _streamed(config, kwargs, batch)
            assert result.reason == "legacy:t.x:provider_custom_callback"
            got = result.tables
            assert got is not None
            assert ipc_bytes(got["t"]) == ipc_bytes(resident), batch
    finally:
        _unregister_faker_provider_v2("person_dob")
