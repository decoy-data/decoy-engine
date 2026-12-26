"""Inputs and single-cell execution for the type round-trip matrix: the source columns, the
strategy entries, how one cell runs and how its error text is searched for source values."""

from __future__ import annotations

import datetime as dt
import decimal
import re
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import RunTuning
from decoy_engine.execution._strategies import strategy_catalog
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from tests._exception_surfaces import rendered_surfaces
from tests.native._chunked_entry_support import key_provider
from tests.parity.support._typed_columns import typed_columns
from tests.unit.execution import _auto_chunk_support as support

CANARIES = ("9007199254740993", "9223372036854775813")  # 2**53 + 1 and 2**63 + 5
NAN_OR_NULL = ("None", "nan")
STRING_OUT = {
    "hash",
    "truncate",
    "text_redact",
    "text_mask",
    "redact",
    "formula",
    "email_mask",
    "ip_prefix",
}
REDACT_TYPE = {"redact['X']": "string", "redact[0]": "int64", "redact[1.5]": "double"}

# A source value this long is matched as a substring on every surface; a shorter one is matched
# as a whole token on the message surfaces only (a traceback holds line numbers).
LONG_CANARY = 6
SHORT_CANARY_SURFACES = ("exc.str", "exc.repr", "exc.args", "exc.chain", "exc.attrs", "exc.records")
# The source cells, 3 distinct non-null values per type. Two leaves are exempt from the canary
# rule: bool (two values, no source data) and NaN (not a value).
# Matrix-owned: `support/_typed_columns.py` has other users. A value of 6+ characters is a substring
# canary; the few types too narrow for that (int8, the int16 struct field) use 3 to 5 characters
# that no type name or row count contains.
_NAN = float("nan")
_D = decimal.Decimal
CANARY_CELLS: dict[str, list[Any]] = {
    "c_dec12": [_D("734911.25"), _D("734912.50"), _D("-734913.75")],
    "c_dec256": [_D("734921.5000"), _D("734922.2500"), _D("-734923.7500")],
    "c_i8": [-117, 113, 109],
    "c_i64_null": [2**53 + 1, 734911, 734912],
    "c_u64": [2**64 - 1, 734913, 734914],
    "c_f32": [734915.5, _NAN, 734917.5],
    "c_f64": [734918.5, _NAN, 734919.5],
    "c_date32": [dt.date(2021, 3, 4), dt.date(1999, 12, 31), dt.date(2011, 6, 7)],
    "c_date64": [dt.date(2021, 3, 5), dt.date(1998, 11, 30), dt.date(2012, 7, 8)],
    "c_ts_ms_utc": [
        dt.datetime(2021, 3, 6, 3, 4, 5, tzinfo=dt.timezone.utc),
        dt.datetime(1997, 10, 29, 6, 7, 8, tzinfo=dt.timezone.utc),
        dt.datetime(2013, 8, 9, 9, 10, 11, tzinfo=dt.timezone.utc),
    ],
    "c_ts_ns": [
        pd.Timestamp("2021-03-07 03:04:05.123456789"),
        pd.Timestamp("1996-09-28 06:07:08.123456789"),
        pd.Timestamp("2014-09-10 09:10:11.123456789"),
    ],
    "c_large_string": [f"zq-large-{i}-xx" for i in range(3)],
    "c_binary": [f"zq-binary-{i}-xx".encode() for i in range(3)],
    "c_list": [[734921, 734922], [734923, 734924], []],
    "c_struct": [{"a": 31573}, {"a": 31574}, {"a": 31575}],
    "c_i32": [734926, 734927, 734928],
    "c_u64_big": [2**63 + 5, 2**64 - 1, 734915],
    "c_dict": [f"zq-dict-{i}-xx" for i in range(3)],
    "c_list_null": [[2**53 + 1, None], [734929], []],
    "c_bool": [True, False, True],
    "c_str": [f"zq-str-{i}-xx" for i in range(3)],
}
SIBLING_CELLS: dict[str, list[Any]] = {
    "k": [f"zq-key-{i}-kk" for i in range(4)],
    "o": [734931, 734932, 734933, 734934],
    "d": [dt.date(2020, 1, d) for d in (1, 2, 3, 4)],
}
# The options a strategy needs to run at all: the sibling columns it reads (`o` (int64) orders
# or feeds, `d` (date) anchors) and the formula, whose empty default is a silent no-op.
EXTRA_OPTIONS: dict[str, dict[str, Any]] = {
    "group_key": {"group_by": "k"},
    "grouped_series": {"group_by": "k", "order_by": "o"},
    "windowed_date": {"anchor": "d", "max_days": 30},
    "derived": {"expression": "o + 1"},
    "derived_aggregate": {"op": "max", "column": "o"},
    "formula": {"formula": 'str(value) + "-f"'},
}

Cells = tuple[str, ...] | None


def _source_types() -> dict[str, pa.Array]:
    """The shared catalogue's types plus the ones the outside review added, over `CANARY_CELLS`."""
    types = {name: arr.type for name, arr in typed_columns(1).items()}
    types.update(
        {
            "c_i32": pa.int32(),
            "c_u64_big": pa.uint64(),
            "c_list_null": pa.list_(pa.int64()),
            "c_bool": pa.bool_(),
            "c_str": pa.string(),
            "c_dict": pa.string(),
        }
    )
    assert set(CANARY_CELLS) == set(types), "a source type without canary cells, or the reverse"
    cols = {name: pa.array(CANARY_CELLS[name], t) for name, t in types.items()}
    cols["c_dict"] = cols["c_dict"].dictionary_encode()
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
    for name, options in EXTRA_OPTIONS.items():
        out[name].setdefault("provider_config", {}).update(options)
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
    columns = [
        {"name": "c", **entry},
        *({"name": n, "strategy": "passthrough"} for n in ("k", "o", "d")),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        path = support.write_source(table, Path(tmp) / "t.parquet")
        cfg = support.make_cfg(columns, path=path)
        return _execute(cell, cfg, table)


def _execute(cell: Cell, cfg: dict[str, Any], table: pa.Table) -> list[pa.Table]:
    if cell.route == "full":
        out = support.run_full_frame(
            cfg, table, key_provider=key_provider(), tuning=RunTuning(probe_routing=False)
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


def _observe(
    cell: Cell, entry: dict[str, Any], table: pa.Table
) -> tuple[str, dict[str, str], Cells]:
    """(token, surfaces, cells). The token is the output type (`!values` when the cells moved,
    `chunks:` when the chunks disagree), `refused:<code>` or `error:<class>`. The surfaces are
    every text the exception renders; they feed only the value-free check. The cells are the
    output column's `repr`s, or None on a refusal or an error: they show a handler changed data."""
    try:
        outs = _run(cell, entry, table)
    except Exception as exc:
        code = getattr(exc, "code", None)
        token = f"refused:{code}" if isinstance(code, str) else f"error:{type(exc).__name__}"
        return token, rendered_surfaces(exc), None
    types = [str(o.schema.field("c").type) for o in outs]
    if len(set(types)) > 1:
        return "chunks:" + "|".join(types), {}, None
    source = table.column("c").combine_chunks()
    column = pa.chunked_array(
        [ch for o in outs for ch in o.column("c").chunks], type=outs[0].schema.field("c").type
    )
    cells = tuple(repr(v) for v in column.to_pylist())
    if _expected(cell.strategy, source.type) == "exact":
        if not _cells_match(source, column, cell.strategy == "shuffle"):
            return f"{types[0]}!values", {}, cells
    return types[0], {}, cells


def _cells() -> Iterator[tuple[Cell, dict[str, Any], pa.Table]]:
    strategies = _strategies()
    for source, arr in _source_types().items():
        for with_null in (False, True):
            col = _variant(arr, with_null)
            table = pa.table(
                {
                    "c": col,
                    "k": pa.array(SIBLING_CELLS["k"], pa.string()),
                    "o": pa.array(SIBLING_CELLS["o"], pa.int64()),
                    "d": pa.array(SIBLING_CELLS["d"], pa.date32()),
                }
            )
            for label, entry in strategies.items():
                for route in ("full", "chunked"):
                    yield Cell(label, source, with_null, route), entry, table


def _leaf_texts(table: pa.Table) -> list[str]:
    """Every leaf of every input column as text (a date or timestamp as its `YYYY-MM-DD` part).

    A bool is the one exempt leaf (two values, no source data), and a NaN likewise. Any other leaf
    shorter than 3 characters is a fixture error: it could not be told from engine text."""
    found: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, (list, tuple)):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif value is None or isinstance(value, bool) or value != value:
            return
        else:
            if isinstance(value, bytes):
                text = value.decode()
            elif isinstance(value, dt.date):  # a datetime is a date
                text = value.isoformat()[:10]
            else:
                text = str(value)
            assert len(text) >= 3, "a source value too short to be a canary"
            found.add(text)

    for name in table.column_names:
        for value in table.column(name).to_pylist():
            walk(value)
    return sorted(found)


def _leaked(text: str, canaries: list[str], surface: str) -> bool:
    """A long canary is a substring hit anywhere; a short one a whole-token hit on a message."""
    for canary in canaries:
        if len(canary) >= LONG_CANARY:
            if canary in text:
                return True
        elif surface in SHORT_CANARY_SURFACES and re.search(
            rf"(?<![\w.]){re.escape(canary)}(?![\w.])", text
        ):
            return True
    return False
