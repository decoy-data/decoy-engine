"""Phase D / D1b-ii: frozen categorical fixture shared by the baseline, routing and native suites.

`EXPECTED` and `EXPECTED_NON_STRING` are hardcoded literals captured from the pre-D1b-ii
pure-Python `categorical_array` at base c75d6f70, over input every Unicode version agrees on.
They are never derived from the output under test. The native route must reproduce them byte
for byte (the index kernel is KAT-pinned), so the same literals pin the Python baseline and
the native result. The post-Python-version normalization case is deliberately NOT here: it is
the one accepted divergence and lives in its own characterization test.

The literals (except `c_secret`) were re-pinned under F13 because job_seed keying was removed:
captured from the pandas oracle keyed on `THROWAWAY_KEY_PROVIDER`, the key `run_chain` passes.

Re-pinned 2026-12-26: a route draws `categorical` under its strategy root of that key; the values come
from the Python route, and the native and out-of-core routes are compared with them.
"""

from __future__ import annotations

import datetime as dt
import decimal
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.determinism import derive_index
from decoy_engine.execution.out_of_core import _hash_run
from decoy_engine.generation.pool._canonicalize import _canonicalize_source
from tests.parity._d1a_hash_data import column_seed

NS = "ns_c"
CATEGORIES = ("red", "green", "blue", "amber", "violet")
# Includes a weight below one in ten so the CDF/searchsorted bands are not all equal width.
WEIGHTS = (5, 1, 2, 0.5, 8)

# Composed and decomposed e-acute are both present: NFC makes them one source value.
SOURCE_TEXT = [
    "alice",
    "Bob",
    "",
    "héllo",
    "é",
    "é",
    None,
    "日本語",
    "\U0001f600",
    "a" * 300,
    *[f"v{i}" for i in range(30)],
]


def source_column() -> pa.Array:
    return pa.array(SOURCE_TEXT, pa.string())


def categorical_seed(
    *,
    namespace: str | None = NS,
    categories: tuple[Any, ...] = CATEGORIES,
    weights: tuple[Any, ...] | None = None,
) -> Any:
    config: tuple[tuple[str, Any], ...] = (("categories", categories),)
    if weights is not None:
        config = (*config, ("weights", weights))
    return column_seed("categorical", namespace=namespace, provider_config=config)


def non_string_sources() -> dict[str, pa.Array]:
    """Sources the compiled index kernel does not admit, with a value-per-row mix of nulls.

    `n_tz_nat` holds the lowest tick pandas can hold (INT64_MIN + 1, one above the NaT tick,
    which the source check refuses). Stage B declines every non-string source instead of trying
    to admit the safe ones, so this column keeps its Python selection."""
    utc = dt.timezone.utc
    return {
        "n_date": pa.array(
            [dt.date(2020, 1, 1), None, dt.date(2021, 5, 5), dt.date(1999, 12, 31)], pa.date32()
        ),
        "n_decimal": pa.array(
            [
                decimal.Decimal("1.50"),
                None,
                decimal.Decimal("2.25"),
                decimal.Decimal("-3.00"),
            ],
            pa.decimal128(10, 2),
        ),
        "n_tz": pa.array(
            [
                dt.datetime(2020, 1, 1, tzinfo=utc),
                None,
                dt.datetime(2022, 2, 2, tzinfo=utc),
                dt.datetime(2023, 3, 3, tzinfo=utc),
            ],
            pa.timestamp("us", tz="UTC"),
        ),
        "n_tz_nat": pa.array([-(2**63) + 1, 5, None, 7], pa.int64()).cast(
            pa.timestamp("ns", tz="UTC")
        ),
    }


class PythonReferenceIndexKernel:
    """A stand-in for the compiled index kernel, computed with the Python keyed draw.

    Lets the routing machinery (decision, pinning, abort, disposition) run on a box without
    the companion; the real kernel is exercised by the companion-present suites.
    `fail_on_call` makes the Nth `derive_index_batch` raise, to model a mid-run kernel fault."""

    def __init__(self, fail_on_call: int | None = None) -> None:
        self.calls = 0
        self.fail_on_call = fail_on_call

    def derive_index_batch(
        self,
        values: Any,
        *,
        mask_key: bytes,
        namespace: str,
        pool_size: int,
        native_threads: int | None = None,
    ) -> pa.Array:
        self.calls += 1
        if self.calls == self.fail_on_call:
            raise RuntimeError("injected kernel fault")
        drawn = [
            None
            if v is None
            else derive_index(mask_key, namespace, _canonicalize_source(v), pool_size=pool_size)
            for v in values.to_pylist()
        ]
        return pa.array(drawn, pa.uint64())


def install_index_companion(
    monkeypatch: pytest.MonkeyPatch, kernel: PythonReferenceIndexKernel | None = None
) -> dict[str, Any]:
    """Make the route's one-time index-kernel load return `kernel`; counts the loads."""
    state: dict[str, Any] = {"loads": 0, "kernel": kernel or PythonReferenceIndexKernel()}

    def load() -> PythonReferenceIndexKernel:
        state["loads"] += 1
        return state["kernel"]

    monkeypatch.setattr(_hash_run, "load_compiled_index_kernel", load)
    return state


EXPECTED: dict[str, list[str | None]] = {
    "c_uniform": [
        "green",
        "red",
        "green",
        "red",
        "red",
        "red",
        None,
        "amber",
        "blue",
        "green",
        "violet",
        "red",
        "violet",
        "blue",
        "violet",
        "blue",
        "green",
        "blue",
        "blue",
        "amber",
        "green",
        "red",
        "violet",
        "red",
        "amber",
        "amber",
        "green",
        "green",
        "blue",
        "amber",
        "red",
        "red",
        "violet",
        "green",
        "amber",
        "violet",
        "amber",
        "violet",
        "amber",
        "green",
    ],
    "c_weighted": [
        "violet",
        "red",
        "violet",
        "violet",
        "violet",
        "violet",
        None,
        "violet",
        "violet",
        "violet",
        "red",
        "red",
        "red",
        "violet",
        "violet",
        "green",
        "blue",
        "violet",
        "violet",
        "red",
        "red",
        "red",
        "violet",
        "violet",
        "violet",
        "green",
        "red",
        "red",
        "red",
        "blue",
        "violet",
        "red",
        "violet",
        "violet",
        "violet",
        "green",
        "red",
        "violet",
        "green",
        "green",
    ],
    "c_other_ns": [
        "blue",
        "violet",
        "amber",
        "blue",
        "red",
        "red",
        None,
        "green",
        "amber",
        "violet",
        "blue",
        "green",
        "blue",
        "violet",
        "blue",
        "red",
        "amber",
        "blue",
        "violet",
        "amber",
        "blue",
        "green",
        "blue",
        "blue",
        "red",
        "blue",
        "red",
        "green",
        "amber",
        "green",
        "amber",
        "green",
        "blue",
        "blue",
        "green",
        "amber",
        "green",
        "green",
        "violet",
        "blue",
    ],
    "c_secret": [
        "violet",
        "violet",
        "amber",
        "red",
        "blue",
        "blue",
        None,
        "violet",
        "blue",
        "red",
        "red",
        "red",
        "violet",
        "violet",
        "violet",
        "violet",
        "violet",
        "violet",
        "violet",
        "violet",
        "red",
        "amber",
        "blue",
        "violet",
        "violet",
        "red",
        "green",
        "red",
        "violet",
        "green",
        "red",
        "blue",
        "red",
        "violet",
        "blue",
        "violet",
        "red",
        "violet",
        "red",
        "violet",
    ],
}
EXPECTED_NON_STRING: dict[str, list[str | None]] = {
    "n_date": [
        "green",
        None,
        "green",
        "green",
    ],
    "n_decimal": [
        "blue",
        None,
        "blue",
        "green",
    ],
    "n_tz": [
        "red",
        None,
        "red",
        "red",
    ],
    "n_tz_nat": [
        "green",
        "red",
        None,
        "red",
    ],
}
