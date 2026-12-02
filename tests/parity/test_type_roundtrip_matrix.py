"""TYPE-ROUNDTRIP S0: the round-trip matrix. One cell per (strategy, source type, null, route)
records what the pandas route does to a column's type and values today.

A cell's expected outcome comes from its strategy (`_expected`), never from a typed table. A cell
that misses it is listed in `tests/sentry/baselines/type-roundtrip-drift.json` with the exact
observed output. An unlisted drift fails, and a listed cell that now meets its expectation fails
as stale, so the list only shrinks. Plan: TYPE-ROUNDTRIP rev 6, section 6.1 (AT-1).
"""

from __future__ import annotations

import json
import tempfile
import traceback
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pytest

from decoy_engine.execution._strategies import SCALAR_HANDLERS, strategy_catalog
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from decoy_engine.execution.pipeline import _resident_fit
from tests.native._chunked_entry_support import key_provider
from tests.parity._typed_columns import typed_columns
from tests.unit.execution import _auto_chunk_support as support

BASELINE = Path(__file__).resolve().parents[1] / "sentry/baselines/type-roundtrip-drift.json"
V2_ITEM = "V2 item TYPE-ROUNDTRIP-DRIFT"
CANARIES = ("9007199254740993", "9223372036854775813")  # 2**53 + 1 and 2**63 + 5
NAN_OR_NULL = ("None", "nan")
STRING_OUT = {"hash", "truncate", "text_redact", "text_mask", "redact"}
REDACT_TYPE = {"redact['X']": "string", "redact[0]": "int64", "redact[1.5]": "double"}

Matrix = tuple[dict[str, str], dict[str, str], list[str]]


def _source_types() -> dict[str, pa.Array]:
    """The shared catalogue plus the types the outside review added, 6 rows each."""
    cols = dict(typed_columns(6))
    cols["c_i32"] = pa.array([1, 2, 3, 4, 5, 6], pa.int32())
    cols["c_u64_big"] = pa.array([2**63 + 5, 1, 2**64 - 1, 7, 8, 9], pa.uint64())
    cols["c_dict"] = pa.array(["a", "b", "a", "c", "b", "a"]).dictionary_encode()
    cols["c_list_null"] = pa.array(
        [[2**53 + 1, None], [1], [], [5], [6], [7]], pa.list_(pa.int64())
    )
    cols["c_bool"] = pa.array([True, False, True, True, False, True], pa.bool_())
    cols["c_str"] = pa.array(["aa", "bb", "cc", "dd", "ee", "ff"], pa.string())
    return cols


def _variant(arr: pa.Array, with_null: bool) -> pa.Array:
    """Four rows of `arr`'s valid cells; with a null, row 2 (in the second chunk) is a null."""
    valid = [i for i, ok in enumerate(pc.is_valid(arr).to_pylist()) if ok]
    idx: list[int | None] = [valid[j % len(valid)] for j in range(4)]
    if with_null:
        idx[2] = None
    return arr.take(pa.array(idx, pa.int64()))


def _strategies() -> dict[str, dict[str, Any]]:
    """Every catalog strategy with its own example options, plus the four `redact_with` kinds."""
    out: dict[str, dict[str, Any]] = {}
    for info in strategy_catalog():
        entry: dict[str, Any] = {"strategy": info.name}
        provider_config: dict[str, Any] = {}
        for opt in info.options:
            value = info.example_options[opt.name]
            if opt.location == "column":
                entry[opt.name] = value
            elif opt.location == "provider_config":
                provider_config[opt.name] = value
        if provider_config:
            entry["provider_config"] = provider_config
        if info.namespace_required:
            entry["namespace"] = "c"
        out[info.name] = entry
    for literal in ("X", 0, 1.5, True):
        cfg = {"redact_with": literal}
        out[f"redact[{literal!r}]"] = {"strategy": "redact", "provider_config": cfg}
    return out


def _holds_dictionary(t: pa.DataType) -> bool:
    return pa.types.is_dictionary(t) or any(
        _holds_dictionary(t.field(i).type) for i in range(t.num_fields)
    )


def _expected(label: str, source: pa.DataType) -> str:
    """`exact`, `typed:<type>` or `computed`, from the strategy alone."""
    if label == "passthrough":
        return "exact"
    if label == "shuffle":
        return "typed:string" if _holds_dictionary(source) else "exact"
    if label in STRING_OUT:
        return "typed:string"
    if label == "redact[True]":
        return "typed:bool"
    if label in REDACT_TYPE:
        return f"typed:{REDACT_TYPE[label]}"
    return "computed"


@dataclass(frozen=True)
class Cell:
    strategy: str
    source: str
    null: bool
    route: str

    @property
    def key(self) -> str:
        return f"{self.strategy}|{self.source}|{'null' if self.null else 'nonull'}|{self.route}"


def _run(cell: Cell, entry: dict[str, Any], table: pa.Table) -> list[pa.Table]:
    columns = [{"name": "c", **entry}, {"name": "k", "strategy": "passthrough"}]
    with tempfile.TemporaryDirectory() as tmp:
        path = support.write_source(table, Path(tmp) / "t.parquet")
        cfg = support.make_cfg(columns, path=path)
        return _execute(cell, cfg, table)


def _execute(cell: Cell, cfg: dict[str, Any], table: pa.Table) -> list[pa.Table]:
    if cell.route == "full":
        out = support.run_full_frame(
            cfg, table, key_provider=key_provider(), use_probe_routing=False
        )
        return [out.outputs[support.TABLE]]
    chunks = [table.slice(0, 2), table.slice(2, 2)]
    return list(
        run_mask_chunked(
            cfg,
            chunks,
            table=support.TABLE,
            engine_version=support.ENGINE_VERSION,
            key_provider=key_provider(),
        )
    )


def _cells_match(source: pa.Array, out: pa.ChunkedArray, in_place: bool) -> bool:
    """Same cells by `repr`; for a shuffle the same multiset, with null and NaN rows in place."""
    src, got = [repr(v) for v in source.to_pylist()], [repr(v) for v in out.to_pylist()]
    if not in_place:
        return src == got
    fixed = [i for i, v in enumerate(src) if v in NAN_OR_NULL]
    return sorted(src) == sorted(got) and all(src[i] == got[i] for i in fixed)


def _observe(cell: Cell, entry: dict[str, Any], table: pa.Table) -> tuple[str, str]:
    """(token, trace). The token is the output type (`!values` when the cells moved, `chunks:`
    when the chunks disagree), `refused:<code>` or `error:<class>`. The trace feeds only the
    value-free check."""
    try:
        outs = _run(cell, entry, table)
    except Exception as exc:
        code = getattr(exc, "code", None)
        token = f"refused:{code}" if isinstance(code, str) else f"error:{type(exc).__name__}"
        return token, "".join(traceback.format_exception(exc))
    types = [str(o.schema.field("c").type) for o in outs]
    if len(set(types)) > 1:
        return "chunks:" + "|".join(types), ""
    source = table.column("c").combine_chunks()
    column = pa.chunked_array(
        [ch for o in outs for ch in o.column("c").chunks], type=outs[0].schema.field("c").type
    )
    if _expected(cell.strategy, source.type) == "exact":
        if not _cells_match(source, column, cell.strategy == "shuffle"):
            return f"{types[0]}!values", ""
    return types[0], ""


def _cells() -> Iterator[tuple[Cell, dict[str, Any], pa.Table]]:
    strategies = _strategies()
    for source, arr in _source_types().items():
        for with_null in (False, True):
            col = _variant(arr, with_null)
            table = pa.table({"c": col, "k": pa.array(["a", "b", "c", "d"], pa.string())})
            for label, entry in strategies.items():
                for route in ("full", "chunked"):
                    yield Cell(label, source, with_null, route), entry, table


def _o3(t: pa.DataType) -> str:
    """The source type as every route writes it: carried text leaves as `string` (O3)."""
    return "string" if pa.types.is_large_string(t) else str(t)


def observe_all() -> Matrix:
    """(drift reason by cell key, observed token by cell key, cells whose trace holds a value)."""
    seen: list[tuple[Cell, str, pa.DataType]] = []
    leaks: list[str] = []
    for cell, entry, table in _cells():
        token, trace = _observe(cell, entry, table)
        seen.append((cell, token, table.schema.field("c").type))
        leaks += [cell.key for canary in CANARIES if canary in trace]
    # A `computed` cell is measured against the no-null full-frame cell of its strategy and type.
    reference = {(c.strategy, c.source): t for c, t, _ in seen if not c.null and c.route == "full"}
    drift: dict[str, str] = {}
    for cell, token, source in seen:
        want = _expected(cell.strategy, source)
        if token.startswith("refused:"):
            continue  # a coded refusal is a legal outcome
        if want == "exact":
            expect = _o3(source)
        elif want == "computed":
            expect = reference[(cell.strategy, cell.source)]
        else:
            expect = want.removeprefix("typed:")
        if token != expect:
            drift[cell.key] = f"observed {token}; expected {expect}; {V2_ITEM}"
    return drift, {c.key: t for c, t, _ in seen}, leaks


@pytest.fixture(scope="module")
def matrix() -> Matrix:
    # No kill ceiling means no resident-fit probe, which would spawn a child process per cell
    # (`use_probe_routing=False` does not reach it). The job then runs the plain full-frame path.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_resident_fit, "kill_ceiling", lambda: None)
        return observe_all()


def test_every_drift_is_listed_with_its_exact_observed_output(matrix: Matrix) -> None:
    drift, _, _ = matrix
    doc = json.loads(BASELINE.read_text(encoding="utf-8"))
    listed = {k: v["reason"] for k, v in doc["entries"].items()}
    assert sorted(set(drift) - set(listed)) == [], "an unlisted drift"
    assert sorted(set(listed) - set(drift)) == [], "a listed cell now meets its expectation"
    assert {k: v for k, v in drift.items() if listed[k] != v} == {}, "an observed output changed"


def test_the_matrix_covers_every_strategy_and_the_whole_type_set(matrix: Matrix) -> None:
    _, observed, _ = matrix
    assert {k.split("|")[0] for k in observed} >= set(SCALAR_HANDLERS)
    assert len({k.split("|")[1] for k in observed}) == len(_source_types()) >= 20


def test_no_source_value_reaches_an_error(matrix: Matrix) -> None:
    _, _, leaks = matrix
    assert leaks == []
