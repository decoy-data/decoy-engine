"""MASK-VALUE-KEYED: the route table. Per route, what a cell must prove about which backend ran.

A parity cell that only compares values cannot tell the keyed operator from a quiet fallback to
whole-frame Python, so each route names

- the run arguments that force it,
- the routing records the route ledger must hold for a supported job (admission),
- where the per-column operator evidence lives in `quality_metrics`, and the backend that must
  have run the column, with the companion installed and without it.

`DECLINES` is the other half: a (route, case) the route is documented to refuse, with the code.
A refusal that is not listed fails the cell, and a listed refusal that no longer happens fails it
too, so a supported case that is newly declined never turns into a skip.

Native physical coverage is out of scope here (logged V2).
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from decoy_engine.errors import ConfigError

if TYPE_CHECKING:
    from tests.acceptance.mask_value_keyed._delivery import Delivered

COMPANION = importlib.util.find_spec("decoy_engine_native") is not None

POOL_SELECT = "rust_pool_select"
COMPANION_KERNEL = "rust_companion"
PANDAS_ORACLE = "pandas_oracle"
PYTHON_SCALAR = "python_scalar"


@dataclass(frozen=True)
class RouteSpec:
    run_kwargs: dict[str, Any]
    admission: tuple[dict[str, Any], ...]  # each dict must match one ledger record
    evidence: str | None  # quality_metrics key of the per-column operator evidence, None = none
    # strategy family -> executed backend of the masked column (companion, no companion)
    operator: dict[str, tuple[str, str]]


ROUTE_TABLE: dict[str, RouteSpec] = {
    "whole": RouteSpec(
        {"execution_mode": "full_frame"},
        ({"route": "full_frame"}, {"chunked": False}),
        None,
        {},
    ),
    "chunked": RouteSpec(
        {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 3},
        ({"chunked": True},),
        "chunked_route",
        {"R": (POOL_SELECT, PANDAS_ORACLE), "CAT": (COMPANION_KERNEL, PANDAS_ORACLE)},
    ),
    "sequential": RouteSpec(
        {"execution_mode": "sequential"},
        ({"route": "sequential"},),
        "sequential_{strategy}",
        {"R": (POOL_SELECT, PYTHON_SCALAR), "CAT": (COMPANION_KERNEL, PYTHON_SCALAR)},
    ),
    "out_of_core": RouteSpec(
        {"execution_mode": "out_of_core"},
        ({"route": "out_of_core"},),
        "out_of_core_faker",
        {"R": (POOL_SELECT, PYTHON_SCALAR)},
    ),
}

_OOC_FAKER_POOL = "out_of_core_faker_pool_unsupported"
# (route, case id) -> the decline code of a forced route. Observed on the base branch.
DECLINES: dict[tuple[str, str], str] = {
    ("out_of_core", "CAT-uniform-omitted"): "out_of_core_categorical_nondeterministic_unsupported",
    ("out_of_core", "U"): _OOC_FAKER_POOL,
    ("out_of_core", "CP"): "out_of_core_non_scalar_work_unsupported",
    ("out_of_core", "FD"): "out_of_core_dynamic_output_type_unsupported",
    ("out_of_core", "M"): _OOC_FAKER_POOL,
    ("out_of_core", "CAT-uniform-false"): "out_of_core_categorical_nondeterministic_unsupported",
    ("out_of_core", "CG"): "out_of_core_code_set_shape_unsupported",
    ("out_of_core", "CG-preserve"): "out_of_core_code_set_shape_unsupported",
    **{
        ("out_of_core", f"NC-{child}"): "out_of_core_child_dispatch_unsupported"
        for child in ("faker", "categorical", "code_set", "formula")
    },
}


def decline_code(exc: ConfigError) -> str:
    """The code in `... not out-of-core-compatible (<code>); use ...`."""
    return str(exc).split("(")[-1].split(")")[0]


def expect_decline(route: str, case_id: str, exc: ConfigError | None) -> None:
    expected = DECLINES.get((route, case_id))
    if expected is None:
        assert exc is None, f"{route} newly declines {case_id}: {decline_code(exc)}"  # type: ignore[arg-type]
    else:
        assert exc is not None, f"{route} no longer declines {case_id} ({expected})"
        assert decline_code(exc) == expected, decline_code(exc)


def _entries(metrics: dict[str, Any], key: str, column: str) -> list[dict[str, Any]]:
    value = metrics.get(key)
    if value is None:
        return []
    rows = value["columns"] if isinstance(value, dict) else value
    return [e for e in rows if e.get("column") == column]


def assert_route(delivered: Delivered, route: str) -> None:
    """The job took the route it was forced onto, and the column ran on the expected operator."""
    spec = ROUTE_TABLE[route]
    records = delivered.records
    for want in spec.admission:
        assert any(all(r.get(k) == v for k, v in want.items()) for r in records), (
            f"{route}: no routing record matches {want}",
            records,
        )
    case = delivered.case
    metrics = delivered.result.quality_metrics
    if spec.evidence is None:
        assert not any(
            k.startswith(("chunked_route", "sequential_", "out_of_core_")) for k in metrics
        )
        return
    family = case.family
    if family not in spec.operator:
        return
    strategy = "categorical" if family == "CAT" else "faker"
    column = case.targets[0].column
    entries = _entries(metrics, spec.evidence.format(strategy=strategy), column)
    assert entries, f"{route}: no operator evidence for {case.id} column {column!r}"
    native, fallback = spec.operator[family]
    want_backend = native if COMPANION else fallback
    got = {e["executed_backend"] for e in entries}
    assert got == {want_backend}, f"{route} {case.id}: ran {sorted(got)}, expected {want_backend}"
