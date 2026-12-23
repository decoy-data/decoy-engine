"""NO-OWN-VALUE S2-cover: the two leak checks still bite, and the unkeyed draw is unchanged.

AT-N13 guards the checks the rule relies on (the post-validation scan and the `leak_check`
validator): they must pass a correct run and fail a run that writes nothing or that restores
source values later. AT-N18 reads the delivered column on every route and pool kind and finds no
row holding its own source value. AT-N16 guards `PoolSampler.sample(deterministic=False)`, which the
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
from decoy_engine.execution._chunked_input import fixed_schema_chunks_from_resident
from decoy_engine.execution._strategies._faker import FakerStrategyHandler
from decoy_engine.generation.pool import (
    CardinalityMode,
    PoolBuilder,
    PoolSampler,
    computed_selection_namespace,
)
from tests import _route_ledger
from tests._declared_schema import UNDECLARED_ON_PURPOSE_SETTINGS
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.no_own_value._cases import (
    COLUMN,
    TABLE,
    native_pool_output,
    real_pool,
    scalar_first,
    self_picking_namespace,
)
from tests.acceptance.no_own_value._delivery import (
    assert_delivered_clean,
    integer_spelling,
    text_spelling,
    timestamp_spelling,
    zip_spelling,
)
from tests.native._b8_support import run_one, run_producer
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
# Every cell reads the delivered column through the delivery oracle (`_delivery.py`), so a
# conversion after the draw that brought a source value back fails it. Each fixture is pinned so
# at least one row's first pick is its own value. The route, and on the native route the chunk
# producer, is named at each call site.

WHOLE = {"execution_mode": "full_frame"}
CHUNKED = {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 5}
GS = dict(UNDECLARED_ON_PURPOSE_SETTINGS)
# Under this namespace the pool's leading-zero ZIP 09212 is the first pick of the integer 9212.
ZIP_NAMESPACE = "zip_14"
ZIP_POOL_SIZE = 40


def _job(
    column: dict[str, Any], table: pa.Table, tmp_path: Path, **run_kwargs: Any
) -> tuple[pa.Table, list[dict[str, Any]]]:
    """One pipeline run on `table`, with its routing records."""
    out, records, _ = _job_run(column, table, tmp_path, **run_kwargs)
    return out, records


def _job_run(
    column: dict[str, Any], table: pa.Table, tmp_path: Path, **run_kwargs: Any
) -> tuple[pa.Table, list[dict[str, Any]], Any]:
    """`_job` plus the pipeline result. The assertions read the returned Arrow table
    `run.outputs[TABLE]`; the configured parquet target is not read back."""
    cfg = make_config([column])
    tmp_path.mkdir(parents=True, exist_ok=True)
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
    return out, records, run


def _has_record(records: list[dict[str, Any]], **want: Any) -> bool:
    return any(all(r.get(k) == v for k, v in want.items()) for r in records)


def _choice_scope(name: str) -> str:
    return computed_selection_namespace(name, "random_choice")


CHOICE_NAMESPACE, CHOICE_SELF_PICKS = self_picking_namespace(
    "n18", ELEMENTS, ELEMENTS, key=vault_key(), at_least=3, scope=_choice_scope
)


def _choice_column() -> dict[str, Any]:
    return {
        "name": COLUMN,
        "strategy": "faker",
        "provider": "random_choice",
        "deterministic": True,
        "namespace": CHOICE_NAMESPACE,
        "provider_config": {"elements": ELEMENTS},
    }


def _choice_cells() -> list[str | None]:
    cells = [None if i % 7 == 3 else ELEMENTS[i % 5] for i in range(60)]
    assert set(CHOICE_SELF_PICKS) <= set(cells)
    return cells


@pytest.mark.parametrize(
    ("route", "record"),
    [
        (WHOLE, {"route": "full_frame"}),
        # The dispatcher is off so a companion host cannot take the native lane here.
        ({**CHUNKED, "chunked_dispatcher_enabled": False}, {"chunked": True}),
    ],
    ids=["whole", "chunked"],
)
def test_at_n18_a_string_choice_delivers_no_own_cell_on_the_python_routes(
    route: dict[str, Any], record: dict[str, Any], tmp_path: Path
) -> None:
    cells = _choice_cells()
    table = pa.table({COLUMN: pa.array(cells, pa.string())})
    out, records, run = _job_run(_choice_column(), table, tmp_path, **route)
    assert _has_record(records, **record), records
    if record.get("chunked"):
        # Chunked alone does not name the backend; the lane stamp shows the oracle ran.
        assert run.quality_metrics["auto_chunk"]["lane"] == "legacy_oracle"
    assert pa.types.is_string(out.schema.field(COLUMN).type)
    assert_delivered_clean(cells, out, COLUMN, text_spelling)


@NEEDS_COMPANION
def test_at_n18_the_native_chunked_string_choice_delivers_no_own_cell() -> None:
    cells = _choice_cells()
    table = pa.table({COLUMN: pa.array(cells, pa.string())})
    # An ordinary list producer: a string source needs no schema guarantee to stay native.
    out = native_pool_output(run_one(make_config([_choice_column()]), split(table, 7)))
    assert_delivered_clean(cells, out, COLUMN, text_spelling)


def _zip_column() -> dict[str, Any]:
    return {
        "name": COLUMN,
        "strategy": "faker",
        "provider": "address_zip",
        "deterministic": True,
        "namespace": ZIP_NAMESPACE,
        "pool_size": ZIP_POOL_SIZE,
    }


def _ordered_zip_pool(tmp_path: Path) -> list[str]:
    """The ZIP pool in slot order, read off a delivery: a source in no pool keeps its plain first
    pick, so each delivered value sits at that pick's slot."""
    sources = [f"src_{j}" for j in range(400)]
    table = pa.table({COLUMN: pa.array(sources, pa.string())})
    out, _ = _job(_zip_column(), table, tmp_path / "learn", **WHOLE)
    slots: dict[int, str] = {}
    for source, delivered in zip(sources, out.column(COLUMN).to_pylist(), strict=True):
        at = scalar_first(vault_key(), ZIP_NAMESPACE, source, ZIP_POOL_SIZE)
        assert slots.setdefault(at, delivered) == delivered, (at, slots[at], delivered)
    assert sorted(slots) == list(range(ZIP_POOL_SIZE))
    return [slots[i] for i in range(ZIP_POOL_SIZE)]


def _zip_int_cells(pool: list[str], nulls: bool) -> list[int | None]:
    """Every pool ZIP as an integer source, three times over. At least one row holds a
    leading-zero ZIP whose integer first-picks that same ZIP."""
    ints = [int(z) for z in pool]
    cells: list[int | None] = [
        None if nulls and j % 5 == 2 else ints[j % len(ints)] for j in range(len(ints) * 3)
    ]
    leading = [
        c
        for c in cells
        if c is not None
        and (first := pool[scalar_first(vault_key(), ZIP_NAMESPACE, c, len(pool))]).startswith("0")
        and zip_spelling(first) == c
    ]
    assert leading, "the pinned namespace no longer gives a leading-zero self-pick"
    return cells


@pytest.mark.parametrize("nulls", [False, True], ids=["int64", "int64_with_nulls"])
def test_at_n18_a_zip_pool_over_integer_sources_delivers_no_own_cell(
    nulls: bool, tmp_path: Path
) -> None:
    cells = _zip_int_cells(_ordered_zip_pool(tmp_path), nulls)
    table = pa.table({COLUMN: pa.array(cells, pa.int64())})
    out, records = _job(_zip_column(), table, tmp_path / "run", **WHOLE)
    assert _has_record(records, route="full_frame"), records
    assert_delivered_clean(cells, out, COLUMN, zip_spelling)


@NEEDS_COMPANION
@pytest.mark.parametrize("nulls", [False, True], ids=["int64", "int64_with_nulls"])
def test_at_n18_the_native_route_admits_an_integer_zip_and_delivers_no_own_cell(
    nulls: bool, tmp_path: Path
) -> None:
    cells = _zip_int_cells(_ordered_zip_pool(tmp_path), nulls)
    table = pa.table({COLUMN: pa.array(cells, pa.int64())})
    config = make_config([_zip_column()], global_settings=GS)
    # A trusted resident-slice producer: it guarantees the stream schema, so native admits.
    trusted = run_producer(config, fixed_schema_chunks_from_resident(table, 7))
    admitted = native_pool_output(trusted)
    delivered = assert_delivered_clean(cells, admitted, COLUMN, zip_spelling)
    # The same data from an ordinary list carries no guarantee and declines to the oracle.
    listed = run_producer(config, split(table, 7))
    assert listed.ev[0].native_admitted is False
    assert "faker_conversion_schema_not_guaranteed" in (listed.ev[0].reroute_reason or "")
    whole, _ = _job(_zip_column(), table, tmp_path / "whole", **WHOLE)
    assert pa.concat_tables(listed.out).column(COLUMN).to_pylist() == delivered
    assert whole.column(COLUMN).to_pylist() == delivered


STAMPS = [pd.Timestamp("2020-01-01") + pd.Timedelta(days=i) for i in range(8)]
YEARS = list(range(2015, 2023))
TYPED_POOLS = {
    "timestamp": (
        STAMPS,
        object,
        pa.array([None if i % 6 == 4 else STAMPS[i % 8] for i in range(32)], pa.timestamp("us")),
        timestamp_spelling,
    ),
    "exact_int": (YEARS, np.int64, pa.array([YEARS[i % 8] for i in range(32)]), integer_spelling),
    "nullable_int": (
        YEARS,
        np.int64,
        pa.array([None if i % 6 == 4 else YEARS[i % 8] for i in range(32)], pa.int64()),
        integer_spelling,
    ),
}


@pytest.mark.parametrize("kind", list(TYPED_POOLS))
def test_at_n18_a_typed_python_pool_delivers_no_own_cell(
    kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    values, dtype, source, spelling = TYPED_POOLS[kind]
    pool = real_pool(values, dtype=dtype)
    monkeypatch.setattr(PoolBuilder, "build", lambda *_a, **_k: pool)
    cells = source.to_pylist()
    namespace, _ = self_picking_namespace(
        f"n18_{kind}",
        values,
        [c for c in cells if c is not None],
        key=vault_key(),
        at_least=1,
        spelling=spelling,
    )
    column = {
        "name": COLUMN,
        "strategy": "faker",
        "provider": "address_zip",
        "deterministic": True,
        "namespace": namespace,
        "pool_size": len(values),
    }
    out, records = _job(column, pa.table({COLUMN: source}), tmp_path, **WHOLE)
    assert _has_record(records, route="full_frame"), records
    delivered_type = out.schema.field(COLUMN).type
    if kind == "timestamp":
        assert pa.types.is_timestamp(delivered_type) and delivered_type.tz is None
    else:
        assert delivered_type == pa.int64()
    assert_delivered_clean(cells, out, COLUMN, spelling)
