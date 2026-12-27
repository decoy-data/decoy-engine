"""MASK-VALUE-KEYED: the route table. Per route, what a cell must prove about which backend ran.

A parity cell that only compares values cannot tell the keyed operator from a quiet fallback to
whole-frame Python, so each route names

- the run arguments that force it,
- the routing records the route ledger must hold for a supported job (admission),
- per strategy family, where the per-column operator evidence lives in `quality_metrics` and the
  backend that must have run the column, with the companion installed and without it. An admitted
  route cell with no evidence row for its family fails `assert_route`.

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
class Evidence:
    key: str  # quality_metrics key that holds the column entries
    native: str  # executed_backend with the companion
    fallback: str  # executed_backend without it


@dataclass(frozen=True)
class RouteSpec:
    run_kwargs: dict[str, Any]
    admission: tuple[dict[str, Any], ...]  # each dict must match one ledger record
    operator: dict[str, Evidence]  # family -> evidence; empty only for "whole"


ROUTE_TABLE: dict[str, RouteSpec] = {
    "whole": RouteSpec(
        {"execution_mode": "full_frame"},
        ({"route": "full_frame"}, {"chunked": False}),
        {},
    ),
    "chunked": RouteSpec(
        {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 3},
        ({"chunked": True},),
        {
            "R": Evidence("chunked_route", POOL_SELECT, PANDAS_ORACLE),
            "CAT": Evidence("chunked_route", COMPANION_KERNEL, PANDAS_ORACLE),
        },
    ),
    "sequential": RouteSpec(
        {"execution_mode": "sequential"},
        ({"route": "sequential"},),
        {
            "R": Evidence("sequential_faker", COMPANION_KERNEL, PYTHON_SCALAR),
            "CAT": Evidence("sequential_categorical", COMPANION_KERNEL, PYTHON_SCALAR),
        },
    ),
    "out_of_core": RouteSpec(
        {"execution_mode": "out_of_core"},
        ({"route": "out_of_core"},),
        {
            "R": Evidence("out_of_core_faker", POOL_SELECT, PYTHON_SCALAR),
            "CAT": Evidence("out_of_core_categorical", COMPANION_KERNEL, PYTHON_SCALAR),
        },
    ),
}

_OOC_FAKER_POOL = "out_of_core_faker_pool_unsupported"
# (route, case id) -> the decline code of a forced route. Observed on the base branch.
DECLINES: dict[tuple[str, str], str] = {
    ("out_of_core", "U"): _OOC_FAKER_POOL,
    ("out_of_core", "CP"): "out_of_core_non_scalar_work_unsupported",
    ("out_of_core", "FD"): "out_of_core_dynamic_output_type_unsupported",
    ("out_of_core", "M"): _OOC_FAKER_POOL,
    ("out_of_core", "CG"): "out_of_core_code_set_shape_unsupported",
    ("out_of_core", "CG-preserve"): "out_of_core_code_set_shape_unsupported",
    **{
        ("out_of_core", f"NC-{child}"): "out_of_core_child_dispatch_unsupported"
        for child in (
            "faker",
            "categorical",
            "code_set",
            "formula",
            "faker-default",
            "formula-default",
        )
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


# A (route, family) whose job is documented to run as one whole frame although the route was asked
# for: the routing record then says `chunked: False`. The formula handler is not chunk-admitted.
WHOLE_FRAME_FALLBACK: dict[tuple[str, str], tuple[dict[str, Any], ...]] = {
    ("chunked", "FD"): ({"chunked": False},),
}

# Families whose columns write no per-column operator evidence: the formula handler reports no
# operator row, so only the routing records prove the route.
NO_OPERATOR_EVIDENCE = frozenset({"FD"})


def assert_route(delivered: Delivered, route: str) -> None:
    """The job took the route it was forced onto, and the column ran on the expected operator."""
    spec = ROUTE_TABLE[route]
    records = delivered.records
    admission = WHOLE_FRAME_FALLBACK.get((route, delivered.case.family), spec.admission)
    for want in admission:
        assert any(all(r.get(k) == v for k, v in want.items()) for r in records), (
            f"{route}: no routing record matches {want}",
            records,
        )
    case = delivered.case
    metrics = delivered.result.quality_metrics
    if not spec.operator:  # the whole frame is declared to carry no route evidence
        assert not any(
            k.startswith(("chunked_route", "sequential_", "out_of_core_")) for k in metrics
        )
        return
    if case.family in NO_OPERATOR_EVIDENCE:
        return
    assert case.family in spec.operator, (
        f"{route}: admitted {case.family} cell declares no evidence"
    )
    evidence = spec.operator[case.family]
    column = case.targets[0].column
    entries = _entries(metrics, evidence.key, column)
    assert entries, f"{route}: no operator evidence for {case.id} column {column!r}"
    want_backend = evidence.native if COMPANION else evidence.fallback
    got = {e["executed_backend"] for e in entries}
    assert got == {want_backend}, f"{route} {case.id}: ran {sorted(got)}, expected {want_backend}"
