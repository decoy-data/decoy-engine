"""NO-OWN-VALUE S2-cover: the two leak checks still bite, and the unkeyed draw is unchanged.

AT-N13 and AT-N18 guard the checks the rule relies on (the post-validation scan and the
`leak_check` validator): they must pass a correct run and fail a run that writes nothing or that
restores source values later. AT-N16 guards `PoolSampler.sample(deterministic=False)`, which the
rule does not touch.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.determinism import seed_bytes_to_int
from decoy_engine.errors import ValidatorFailedError
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies._faker import FakerStrategyHandler
from decoy_engine.generation.pool import CardinalityMode, PoolSampler, computed_selection_namespace
from tests import _route_ledger
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.no_own_value._cases import (
    CANDIDATE_KEYS,
    COLUMN,
    TABLE,
    own_cells,
    real_pool,
    scalar_first,
)
from tests.native._b8_support import run_one
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    NEEDS_COMPANION,
    key_provider,
    make_config,
    split,
    vault_key,
)

ELEMENTS = ["alpha", "bravo", "charlie", "delta", "echo"]
ROWS = 200


def _source() -> pa.Table:
    return pa.table({COLUMN: pa.array([ELEMENTS[i % 5] for i in range(ROWS)], pa.string())})


def _run(tmp_path: Path, *, post_validation: bool, validators: bool) -> Any:
    table = _source()
    pq.write_table(table, tmp_path / "t.parquet")
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 3, "post_validation": post_validation},
        "sources": {
            TABLE: {"type": "file", "format": "parquet", "path": str(tmp_path / "t.parquet")}
        },
        "targets": {
            TABLE: {"type": "file", "format": "parquet", "path": str(tmp_path / "o.parquet")}
        },
        "tables": [
            {
                "name": TABLE,
                "columns": [
                    {
                        "name": COLUMN,
                        "strategy": "faker",
                        "provider": "random_choice",
                        "deterministic": True,
                        "namespace": "ns",
                        "provider_config": {"elements": ELEMENTS},
                    }
                ],
            }
        ],
    }
    if validators:
        raw["validators"] = [{"name": "leak_check"}]
    return run_pipeline(
        PipelineConfig.model_validate(raw).model_dump(),
        {TABLE: table},
        engine_version="no-own-value-leak-guard",
        key_provider=THROWAWAY_KEY_PROVIDER,
        post_validation=post_validation,
        execution_mode="full_frame",
    )


def _failed_checks(result: Any) -> list[str]:
    return [
        c["code"] if isinstance(c, dict) else c for c in result.quality_metrics["failed_checks"]
    ]


def _writes_nothing(_self: object, df: pd.DataFrame, column: str, _plan: Any, _ctx: Any):
    return df, []


def _restores_five_percent(
    real: Callable[..., Any],
) -> Callable[..., tuple[pd.DataFrame, list[Any]]]:
    def run(self: object, df: pd.DataFrame, column: str, plan: Any, ctx: Any):
        out, warnings = real(self, df.copy(), column, plan, ctx)
        out = out.copy()
        every_twentieth = out.index[::20]
        out.loc[every_twentieth, column] = df.loc[every_twentieth, column]
        return out, warnings

    return run


def test_at_n13_a_correct_run_passes_both_checks(tmp_path: Path) -> None:
    result = _run(tmp_path, post_validation=True, validators=True)
    assert "leakage" not in _failed_checks(result)
    delivered = result.outputs[TABLE].column(COLUMN).to_pylist()
    assert all(
        d in ELEMENTS and d != s
        for d, s in zip(delivered, _source().column(COLUMN).to_pylist(), strict=True)
    )


@pytest.mark.parametrize("fault", ["writes_nothing", "restores_five_percent"])
def test_at_n13_a_faulty_writer_fails_the_scan(
    fault: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = FakerStrategyHandler.run
    patched = _writes_nothing if fault == "writes_nothing" else _restores_five_percent(real)
    monkeypatch.setattr(FakerStrategyHandler, "run", patched)
    result = _run(tmp_path, post_validation=True, validators=False)
    assert "leakage" in _failed_checks(result)


@pytest.mark.parametrize("fault", ["writes_nothing", "restores_five_percent"])
def test_at_n13_a_faulty_writer_fails_the_validator(
    fault: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = FakerStrategyHandler.run
    patched = _writes_nothing if fault == "writes_nothing" else _restores_five_percent(real)
    monkeypatch.setattr(FakerStrategyHandler, "run", patched)
    with pytest.raises(ValidatorFailedError):
        _run(tmp_path, post_validation=False, validators=True)


def test_at_n16_the_unkeyed_pool_draw_is_the_seeded_generator_pick() -> None:
    values = [f"v{i}" for i in range(9)]
    pool = real_pool(values)
    seed = bytes(range(8))
    n = 40
    got = PoolSampler().sample(pool, n, mode=CardinalityMode.REUSE, seed=seed, deterministic=False)
    expected = np.random.default_rng(seed_bytes_to_int(seed)).integers(0, len(values), size=n)
    assert got.tolist() == [values[i] for i in expected]
    again = PoolSampler().sample(
        pool, n, mode=CardinalityMode.REUSE, seed=seed, deterministic=False
    )
    assert again.tolist() == got.tolist()


def test_at_n16_the_unkeyed_draw_ignores_the_source_values() -> None:
    values = [f"v{i}" for i in range(9)]
    pool = real_pool(values)
    seed = bytes(range(8))
    plain = PoolSampler().sample(pool, 12, mode=CardinalityMode.REUSE, seed=seed)
    own = pd.Series(values + values[:3])
    with_source = PoolSampler().sample(
        pool, 12, mode=CardinalityMode.REUSE, seed=seed, source=own.iloc[:12]
    )
    assert with_source.tolist() == plain.tolist()


# -- AT-N18 ----------------------------------------------------------------------------------
# The rule clears cells on the slots it picks. Delivery converts those slots to a column, so each
# cell below asks the product's own comparison about the REAL typed output, with an overlapping
# source pinned so a self-pick would be delivered without the rule.

ZIP_SCOPES = range(6)


def _own_rows(source: pd.Series, delivered: list[Any]) -> int:
    return own_cells(source, pd.Series(delivered, dtype=object))


def _job(
    column: dict[str, Any], table: pa.Table, tmp_path: Path, **run_kwargs: Any
) -> tuple[pa.Table, list[dict[str, Any]]]:
    """One pipeline run on `table`, with its routing records."""
    cfg = make_config([column])
    src, dst = str(tmp_path / "in.parquet"), str(tmp_path / "out.parquet")
    pq.write_table(table, src)
    cfg["sources"][TABLE] = {"type": "file", "format": "parquet", "path": src}
    cfg["targets"][TABLE] = {"type": "file", "format": "parquet", "path": dst}
    with _route_ledger.capture(tmp_path / "ledger") as records:
        run = run_pipeline(
            cfg,
            {TABLE: table},
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
            **run_kwargs,
        )
    out = run.outputs[TABLE]
    assert isinstance(out, pa.Table)
    return out, records


def _has_record(records: list[dict[str, Any]], **want: Any) -> bool:
    return any(all(r.get(k) == v for k, v in want.items()) for r in records)


def _choice_column(namespace: str) -> dict[str, Any]:
    return {
        "name": COLUMN,
        "strategy": "faker",
        "provider": "random_choice",
        "deterministic": True,
        "namespace": namespace,
        "provider_config": {"elements": ELEMENTS},
    }


def _self_picking_namespace() -> str:
    for i in range(500):
        name = f"n18_{i}"
        scope = computed_selection_namespace(name, "random_choice")
        picks = [ELEMENTS[scalar_first(vault_key(), scope, e, len(ELEMENTS))] for e in ELEMENTS]
        if sum(p == e for p, e in zip(picks, ELEMENTS, strict=True)) >= 3:
            return name
    raise AssertionError("no candidate namespace gives three self-picks")


@pytest.mark.parametrize(
    ("route", "record"),
    [
        ({"execution_mode": "full_frame"}, {"route": "full_frame"}),
        ({"auto_chunk_threshold_rows": 1, "chunk_size_rows": 5}, {"chunked": True}),
    ],
    ids=["whole", "chunked"],
)
def test_at_n18_a_string_choice_delivers_no_own_cell_on_the_python_routes(
    route: dict[str, Any], record: dict[str, Any], tmp_path: Path
) -> None:
    cells = [None if i % 7 == 3 else ELEMENTS[i % 5] for i in range(60)]
    table = pa.table({COLUMN: pa.array(cells, pa.string())})
    out, records = _job(_choice_column(_self_picking_namespace()), table, tmp_path, **route)
    assert _has_record(records, **record), records
    delivered = out.column(COLUMN).to_pylist()
    assert pa.types.is_string(out.schema.field(COLUMN).type)
    assert [d is None for d in delivered] == [c is None for c in cells]
    assert _own_rows(pd.Series(cells, dtype=object), delivered) == 0


def _zip_column(scope: int) -> dict[str, Any]:
    return {
        "name": COLUMN,
        "strategy": "faker",
        "provider": "address_zip",
        "deterministic": True,
        "namespace": f"zip{scope}",
        "pool_size": 6,
    }


def _zip_pool(scope: int, tmp_path: Path) -> list[str]:
    """The ZIP pool of one scope: every value a run delivers over sources that are not in it."""
    table = pa.table({COLUMN: pa.array([f"src_{j}" for j in range(80)], pa.string())})
    out, _ = _job(_zip_column(scope), table, tmp_path / "learn", execution_mode="full_frame")
    return sorted(set(out.column(COLUMN).to_pylist()))


@pytest.mark.parametrize("scope", ZIP_SCOPES)
@pytest.mark.parametrize("nulls", [False, True], ids=["int64", "int64_with_nulls"])
def test_at_n18_a_zip_pool_over_integer_sources_delivers_no_own_cell(
    scope: int, nulls: bool, tmp_path: Path
) -> None:
    (tmp_path / "learn").mkdir()
    pool = _zip_pool(scope, tmp_path)
    ints = [int(z) for z in pool]
    cells: list[int | None] = [
        None if nulls and j % 5 == 2 else ints[j % len(ints)] for j in range(len(ints) * 5)
    ]
    table = pa.table({COLUMN: pa.array(cells, pa.int64())})
    out, records = _job(_zip_column(scope), table, tmp_path, execution_mode="full_frame")
    assert _has_record(records, route="full_frame"), records
    delivered = out.column(COLUMN).to_pylist()
    assert [d is None for d in delivered] == [c is None for c in cells]
    typed = pd.Series(cells, dtype="Int64" if nulls else "int64")
    assert _own_rows(typed, delivered) == 0


def _python_sampler_cell(values: list[Any], source: pd.Series, dtype: Any = object) -> None:
    """The Python pool route, over 40 mask keys: no delivered cell is its source cell, and a null
    source cell stays null."""
    pool = real_pool(values, dtype=dtype)
    for key in CANDIDATE_KEYS[:40]:
        got = PoolSampler().sample(
            pool,
            len(source),
            mode=CardinalityMode.REUSE,
            seed=key,
            source=source,
            namespace="ns",
            deterministic=True,
        )
        assert [pd.isna(g) for g in got] == [pd.isna(s) for s in source]
        assert _own_rows(source, got.tolist()) == 0


def test_at_n18_a_python_timestamp_pool_delivers_no_own_cell() -> None:
    stamps = [pd.Timestamp("2020-01-01") + pd.Timedelta(days=i) for i in range(8)]
    source = pd.Series([stamps[i % 8] if i % 6 != 4 else pd.NaT for i in range(32)])
    _python_sampler_cell(stamps, source)


def test_at_n18_an_exact_integer_pool_delivers_no_own_cell() -> None:
    values = list(range(2015, 2023))
    _python_sampler_cell(
        values, pd.Series([values[i % 8] for i in range(32)], dtype="int64"), np.int64
    )


def test_at_n18_a_nullable_integer_source_over_an_integer_pool_delivers_no_own_cell() -> None:
    values = list(range(2015, 2023))
    source = pd.Series([None if i % 6 == 4 else values[i % 8] for i in range(32)], dtype="Int64")
    _python_sampler_cell(values, source, np.int64)


def _native(column: dict[str, Any], table: pa.Table) -> pa.Table:
    run = run_one(make_config([column]), split(table, 7))
    assert run.ev[0].native_admitted, run.ev[0].reroute_reason
    assert {n.route for n in run.ev[0].node_routes} == {"native_pool"}
    return pa.concat_tables(run.out)


@NEEDS_COMPANION
def test_at_n18_the_native_chunked_string_choice_delivers_no_own_cell() -> None:
    cells = [None if i % 7 == 3 else ELEMENTS[i % 5] for i in range(60)]
    table = pa.table({COLUMN: pa.array(cells, pa.string())})
    out = _native(_choice_column(_self_picking_namespace()), table).column(COLUMN).to_pylist()
    assert [d is None for d in out] == [c is None for c in cells]
    assert _own_rows(pd.Series(cells, dtype=object), out) == 0


@NEEDS_COMPANION
@pytest.mark.parametrize("scope", ZIP_SCOPES)
def test_at_n18_the_native_chunked_zip_pool_over_string_sources_delivers_no_own_cell(
    scope: int, tmp_path: Path
) -> None:
    # The native route declines an integer ZIP source (faker_conversion_schema_not_guaranteed), so
    # its ZIP cell is the string spelling; the integer delivery conversion is the full-frame cell.
    (tmp_path / "learn").mkdir()
    pool = _zip_pool(scope, tmp_path)
    cells: list[str | None] = [None if j % 5 == 2 else pool[j % len(pool)] for j in range(30)]
    out = _native(_zip_column(scope), pa.table({COLUMN: pa.array(cells, pa.string())}))
    delivered = out.column(COLUMN).to_pylist()
    assert [d is None for d in delivered] == [c is None for c in cells]
    assert _own_rows(pd.Series(cells, dtype=object), delivered) == 0
