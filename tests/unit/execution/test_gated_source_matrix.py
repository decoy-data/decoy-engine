"""GATED-TYPE-LEAK: the source zoo by gated strategy, resident route, one exact outcome per cell.

Every cell runs a partial gate (`g == 1` selects the first of two rows) over a two-row source of
one Arrow type. The expected table is written from the plan's rule, not read off the code: a
produced kind that differs from the retained kind is refused with K, a matching kind keeps the
retained value and the source type. Collection fails when a (source, strategy) pair has no row.
"""

from __future__ import annotations

import datetime
import decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution import PandasExecutionAdapter
from decoy_engine.relationships._namespace import NamespaceRegistry
from tests.unit.execution import _c8_iii_c_support as sup
from tests.unit.execution import _multi_table_support as mt

K = "gated_string_output_on_numeric_unsupported"
_D = decimal.Decimal
_T0 = datetime.datetime(2020, 1, 1, 12, 0, 0)
_T1 = datetime.datetime(2021, 6, 1, 8, 30, 0)

# name -> (arrow type, two source values)
SOURCES: dict[str, tuple[pa.DataType, list[Any]]] = {
    "string": (pa.string(), ["abc", "keep"]),
    "large_string": (pa.large_string(), ["abc", "keep"]),
    "int64": (pa.int64(), [5, 9]),
    "float64": (pa.float64(), [1.5, 2.5]),
    "decimal128": (pa.decimal128(10, 2), [_D("1.25"), _D("2.50")]),
    "bool": (pa.bool_(), [True, False]),
    "date32": (pa.date32(), [datetime.date(2020, 1, 15), datetime.date(2021, 5, 20)]),
    "timestamp": (pa.timestamp("us"), [_T0, _T1]),
    "binary": (pa.binary(), [b"abc", b"keep"]),
}

_GATE = "g == 1"
# A one-value range is refused as having no alternative, so the draw has two values and a cell
# that writes the drawn row expects any of them there.
_DRAWN = frozenset({7, 8})
STRATEGIES: dict[str, dict[str, Any]] = {
    "draw_int": {
        "strategy": "faker",
        "provider": "random_int_range",
        "deterministic": True,
        "namespace": "ns",
        "provider_config": {"min": min(_DRAWN), "max": max(_DRAWN)},
    },
    "formula_int": {"strategy": "formula", "provider_config": {"formula": "1"}},
    "redact_x": {"strategy": "redact", "provider_config": {"redact_with": "X"}},
    "truncate_1": {"strategy": "truncate", "provider_config": {"length": 1}},
}


def ok(values: list[Any], typ: pa.DataType) -> tuple[Any, ...]:
    return ("ok", values, typ)


def refused(code: str = K) -> tuple[Any, ...]:
    return ("refused", code)


def refused_at_compile() -> tuple[Any, ...]:
    return ("refused", "when_string_output_on_numeric_unsupported")


# (source, strategy) -> the one outcome. Integer output writes beside integers and floats (exact
# in float64) and is refused beside every other kind; string output is accepted only beside text.
EXPECTED: dict[tuple[str, str], tuple[Any, ...]] = {}


def _fill() -> None:
    for src, (typ, _values) in SOURCES.items():
        texts = src in ("string", "large_string")
        EXPECTED[(src, "draw_int")] = EXPECTED[(src, "formula_int")] = refused()
        if src == "int64":
            EXPECTED[(src, "draw_int")] = ok([_DRAWN, 9], typ)
            EXPECTED[(src, "formula_int")] = ok([1, 9], typ)
        if src == "float64":
            EXPECTED[(src, "draw_int")] = ok([_DRAWN, 2.5], typ)
            EXPECTED[(src, "formula_int")] = ok([1.0, 2.5], typ)
        # Text handlers return plain string, so a large_string source comes back as string.
        # A numeric source is refused earlier, at compile, because redact and truncate declare
        # a string output.
        numeric = src in ("int64", "float64")
        fail = refused_at_compile() if numeric else refused()
        EXPECTED[(src, "redact_x")] = ok(["X", "keep"], pa.string()) if texts else fail
        EXPECTED[(src, "truncate_1")] = ok(["a", "keep"], pa.string()) if texts else fail
    EXPECTED[("string", "draw_int")] = refused()
    EXPECTED[("large_string", "draw_int")] = refused()


_fill()
CELLS = [(s, g) for s in SOURCES for g in STRATEGIES]


def test_every_source_and_strategy_pair_has_an_expectation() -> None:
    assert set(EXPECTED) == set(CELLS)


def _outcome(tmp_path: Path, source: str, strategy: str) -> tuple[Any, ...]:
    from decoy_engine.execution._errors import ExecutionError
    from decoy_engine.plan import PlanCompileError

    typ, values = SOURCES[source]
    table = pa.table({"c": pa.array(values, typ), "g": pa.array([1, 2], pa.int64())})
    col = {"name": "c", **STRATEGIES[strategy], "when": _GATE}
    try:
        cfg, sources = mt.build_job(
            tmp_path, {"t": ([col, {"name": "g", "strategy": "passthrough"}], table)}
        )
        plan, graph, _ns, registry = sup.compile_job(cfg)
        out = (
            PandasExecutionAdapter()
            .run(
                plan,
                sources,
                registry=registry,
                relationship_graph=graph,
                namespace_registry=NamespaceRegistry(bindings=()),
            )
            .outputs["t"]
        )
    except (ExecutionError, PlanCompileError) as exc:
        assert exc.__cause__ is None
        return ("refused", exc.code)
    return ok(out.column("c").to_pylist(), out.schema.field("c").type)


@pytest.mark.parametrize(("source", "strategy"), CELLS, ids=[f"{s}-{g}" for s, g in CELLS])
def test_cell(tmp_path: Path, source: str, strategy: str) -> None:
    got, want = _outcome(tmp_path, source, strategy), EXPECTED[(source, strategy)]
    if want[0] != "ok" or not any(v is _DRAWN for v in want[1]):
        assert got == want
        return
    assert got[0] == "ok" and got[2] == want[2], got
    assert len(got[1]) == len(want[1])
    for cell, expected in zip(got[1], want[1], strict=True):
        assert cell in _DRAWN if expected is _DRAWN else cell == expected
