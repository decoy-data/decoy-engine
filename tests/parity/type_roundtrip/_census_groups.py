"""The census's groups. A row is `<group>|<label>|<source>|<route>` and has one token per shape of
its group."""

from __future__ import annotations

import datetime as dt
import tempfile
from collections.abc import Callable
from pathlib import Path

import pyarrow as pa

from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from tests.native._chunked_entry_support import key_provider
from tests.parity.type_roundtrip import _census as census
from tests.parity.type_roundtrip._cells import (
    CANARIES,
    SIBLING_CELLS,
    _leaf_texts,
    _leaked,
    _source_types,
    _strategies,
    _variant,
)
from tests.unit.execution import _auto_chunk_support as support

# --- one-table jobs with several masked columns ---------------------------------------------

# The masked columns `c1`, `c2`, ... of a label, as matrix labels; `@when` gates on the sibling `o`.
_SEVERAL = (
    "hash+redact[0]",
    "hash+truncate+redact['X']",
    "redact[0]+redact[1.5]+redact[True]",
    "categorical+faker",
    "text_redact+passthrough+hash",
    "hash+hash",
    "top_code+hash",
    "fpe+hash",
    "date_shift+redact[0]",
    "hash@when+redact[0]",
)


def _several() -> census.Group:
    matrix = _strategies()

    def entry(part: str) -> census.Entry:
        name, gated, _ = part.partition("@when")
        return {**matrix[name], "when": "o > 734015"} if gated else matrix[name]

    labels = {label: [entry(p) for p in label.split("+")] for label in _SEVERAL}

    def columns(label: str) -> list[census.Entry]:
        masked = [{"name": f"c{i}", **e} for i, e in enumerate(labels[label], 1)]
        return [*masked, *census._passthrough("o")]

    def run(label: str, source: str, route: str, shape: str) -> census.Outcome:
        names = tuple(c["name"] for c in columns(label)[:-1])
        col = census._shaped(*census._values(source), shape)
        rows = pa.array(census._values("int64")[0][: len(col)], pa.int64())
        table = pa.table({n: col for n in names} | {"o": rows})

        def token(outs: list[pa.Table]) -> str:
            return census._types(outs, "/".join(census._type_of(outs, n) for n in names), names)

        # `o` is the column a gate reads, not source data.
        return census._outcome(
            lambda: census._run_table(columns(label), table, route, token),
            table.drop_columns(["o"]),
        )

    return census.Group(
        labels, ("string", "int64", "date32"), ("full", "lane", "entry"), run, columns
    )


# --- a chunk with no values or no rows, on the directly called chunked entry ------------------

# Where the odd chunk sits among the two chunks of the matrix column.
POSITIONS = ("first", "middle", "last")
# The siblings of the matrix's two chunks, then those of an all-null chunk between or around them.
_SIBLINGS: dict[str, tuple[list, pa.DataType]] = {
    "k": ([*SIBLING_CELLS["k"], *SIBLING_CELLS["k"][:2]], pa.string()),
    "o": ([*SIBLING_CELLS["o"], 734935, 734936], pa.int64()),
    "d": ([*SIBLING_CELLS["d"], dt.date(2020, 1, 5), dt.date(2020, 1, 6)], pa.date32()),
}


def _chunk(col: pa.Array, rows: slice) -> pa.Table:
    siblings = {n: pa.array(cells[rows], t) for n, (cells, t) in _SIBLINGS.items()}
    return pa.table({"c": col} | siblings)


def _layout(arr: pa.Array, odd: str, position: str) -> list[pa.Table]:
    valued = _variant(arr, False)
    chunks = [_chunk(valued.slice(i, 2), slice(i, i + 2)) for i in (0, 2)]
    if odd == "norows":
        extra = _chunk(valued.slice(0, 0), slice(0, 0))
    else:
        nulls = (
            pa.array([None] * 2, pa.string()).dictionary_encode()
            if pa.types.is_dictionary(arr.type)
            else pa.nulls(2, arr.type)
        )
        extra = _chunk(nulls, slice(4, 6))
    chunks.insert(POSITIONS.index(position), extra)
    return chunks


def _layouts(odd: str) -> census.Group:
    """One row per matrix label and source type; a cell is the position of the `odd` chunk."""
    matrix = _strategies()
    arrays = _source_types()

    def columns(label: str) -> list[census.Entry]:
        return [{"name": "c", **matrix[label]}, *census._passthrough("k", "o", "d")]

    def run(label: str, source: str, route: str, position: str) -> census.Outcome:
        chunks = _layout(arrays[source], odd, position)
        table = pa.concat_tables(chunks)

        def token() -> str:
            with tempfile.TemporaryDirectory() as tmp:
                path = support.write_source(table, Path(tmp) / "t.parquet")
                outs = list(
                    run_mask_chunked(
                        support.make_cfg(columns(label), path=path),
                        chunks,
                        table=support.TABLE,
                        engine_version=support.ENGINE_VERSION,
                        key_provider=key_provider(),
                    )
                )
            head = census._type_of(outs, "c")
            if len(outs) != len(chunks):
                head += f" yielded={len(outs)}"
            return census._types(outs, head, ("c",))

        return census._outcome(token, table)

    return census.Group(matrix, tuple(arrays), ("entry",), run, columns, POSITIONS)


# Their jobs are the matrix group's, cut into different chunks.
LAYOUT_GROUPS = ("allnull-chunk", "norows-chunk")

_BUILDERS: dict[str, Callable[[], census.Group]] = {
    "matrix": lambda: census._single(_strategies(), tuple(_source_types())),
    "variant": lambda: census._single(
        census._variant_labels(_strategies()), tuple(_source_types())
    ),
    "gated": lambda: census._single(census._gated_labels(_strategies()), tuple(_source_types())),
    "provider": lambda: census._single(
        census._provider_labels(_strategies()), ("c_str", "c_i64_null")
    ),
    "declared": census._declared,
    "linked": census._linked,
    "joint_mask": census._joint_mask,
    "transform": census._transform,
    "several": _several,
    "allnull-chunk": lambda: _layouts("allnull"),
    "norows-chunk": lambda: _layouts("norows"),
}
GROUPS = tuple(_BUILDERS)


def groups() -> dict[str, census.Group]:
    return {name: build() for name, build in _BUILDERS.items()}


def row_keys(name: str, group: census.Group) -> list[str]:
    return [
        f"{name}|{label}|{source}|{route}"
        for label in group.labels
        for source in group.sources
        for route in group.routes
    ]


def run_group(name: str) -> tuple[dict[str, dict[str, str]], list[str]]:
    """(token by shape for every row of the group, leaks as `row shape surface`)."""
    group = _BUILDERS[name]()
    rows: dict[str, dict[str, str]] = {}
    leaks: list[str] = []
    for key in row_keys(name, group):
        _, label, source, route = key.split("|")
        rows[key] = {}
        for shape in group.shapes:
            token, surfaces, secret = group.run(label, source, route, shape)
            rows[key][shape] = token
            if surfaces:
                canaries = sorted({*_leaf_texts(secret), *CANARIES})
                leaks += [
                    f"{key} {shape} {surface}"
                    for surface, text in surfaces.items()
                    if _leaked(text, canaries, surface)
                ]
    return rows, leaks
