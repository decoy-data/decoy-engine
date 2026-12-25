"""The census of published column types: groups of inputs, how each cell runs, and the token a
cell records (`refused:<code>`, `error:<class>`, or the published Arrow type of every column; a
column whose chunks differ reads `chunks:<types>`). The masked columns come first, then
` + <column>=<type> & ...` for the others. A row is `<group>|<label>|<source>|<route>` and has one
token per shape."""

from __future__ import annotations

import copy
import datetime as dt
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from decoy_engine.providers_v2 import get_default_registry
from tests._exception_surfaces import rendered_surfaces
from tests.native._chunked_entry_support import key_provider
from tests.parity.type_roundtrip._cells import (
    CANARIES,
    SIBLING_CELLS,
    Cell,
    _leaf_texts,
    _leaked,
    _run,
    _source_types,
    _strategies,
    _variant,
)
from tests.unit.execution import _auto_chunk_support as support

SHAPES = ("nonull", "null", "allnull", "empty")
# A lane run that did not take the chunked lane says so; the suffix is not part of the type.
FULL_FRAME_MARK = "@full-frame"

Entry = dict[str, Any]
Outcome = tuple[str, dict[str, str], pa.Table]
"""(token, error surfaces, the source values no surface may show)."""

_HASH: Entry = {"strategy": "hash", "namespace": "ns"}
_COPY: Entry = {"strategy": "passthrough"}
_ZERO: Entry = {"strategy": "redact", "provider_config": {"redact_with": 0}}
_TEXT: Entry = {"strategy": "redact", "provider_config": {"redact_with": "X"}}
_CUT: Entry = {"strategy": "truncate", "provider_config": {"length": 3}}


@dataclass(frozen=True)
class Group:
    labels: dict[str, Any]
    sources: tuple[str, ...]
    routes: tuple[str, ...]
    run: Callable[[str, str, str, str], Outcome]
    # One list of column entries per label, as written before validation.
    columns: Callable[[str], list[Entry]]


def row_keys(name: str, group: Group) -> list[str]:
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
        for shape in SHAPES:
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


def _outcome(run: Callable[[], str], secret: pa.Table) -> Outcome:
    try:
        return run(), {}, secret
    except Exception as exc:
        code = getattr(exc, "code", None)
        token = f"refused:{code}" if isinstance(code, str) else f"error:{type(exc).__name__}"
        return token, rendered_surfaces(exc), secret


def _type_of(outs: list[pa.Table], column: str) -> str:
    types = [str(o.schema.field(column).type) for o in outs]
    return types[0] if len(set(types)) == 1 else "chunks:" + "|".join(types)


def _with_others(head: str, others: list[tuple[str, str]]) -> str:
    """`head` (the masked columns' types) followed by every other column's type."""
    return " + ".join([head, " & ".join(f"{n}={t}" for n, t in others)]) if others else head


def _types(outs: list[pa.Table], head: str, shown: tuple[str, ...]) -> str:
    names = [n for n in outs[0].schema.names if n not in shown]
    return _with_others(head, [(n, _type_of(outs, n)) for n in names])


def _passthrough(*names: str) -> list[Entry]:
    return [{"name": n, "strategy": "passthrough"} for n in names]


# --- one masked column over the matrix's source types ---------------------------------------


def _shaped_array(arr: pa.Array, shape: str) -> pa.Array:
    if shape == "empty":
        return arr.slice(0, 0)
    if shape != "allnull":
        return _variant(arr, shape == "null")
    if pa.types.is_dictionary(arr.type):
        return pa.array([None] * 4, pa.string()).dictionary_encode()
    return pa.nulls(4, arr.type)


def _single(labels: dict[str, Entry], sources: tuple[str, ...]) -> Group:
    arrays = _source_types()

    def columns(label: str) -> list[Entry]:
        return [{"name": "c", **labels[label]}, *_passthrough("k", "o", "d")]

    def run(label: str, source: str, route: str, shape: str) -> Outcome:
        col = _shaped_array(arrays[source], shape)
        siblings = {"k": pa.string(), "o": pa.int64(), "d": pa.date32()}
        table = pa.table(
            {"c": col} | {n: pa.array(SIBLING_CELLS[n][: len(col)], t) for n, t in siblings.items()}
        )
        cell = Cell(label, source, shape == "null", route)

        def token() -> str:
            outs = _run(cell, labels[label], table)
            return _types(outs, _type_of(outs, "c"), ("c",))

        return _outcome(token, table)

    return Group(labels, sources, ("full", "chunked"), run, columns)


def _with(base: Entry, **provider_config: Any) -> Entry:
    entry = copy.deepcopy(base)
    entry.setdefault("provider_config", {}).update(provider_config)
    return entry


def _variant_labels(matrix: dict[str, Entry]) -> dict[str, Entry]:
    return {
        "categorical[int]": _with(matrix["categorical"], categories=[1, 2, 3]),
        "categorical[float]": _with(matrix["categorical"], categories=[1.5, 2.5, 3.5]),
        "faker[uuid]": {**matrix["faker"], "provider": "uuid"},
        "redact[default]": {**matrix["redact"], "provider_config": {}},
        "text_redact[default]": {**matrix["text_redact"], "provider_config": {}},
        "bucketize[lower]": _with(matrix["bucketize"], format="lower"),
    }


def _gated_labels(matrix: dict[str, Entry]) -> dict[str, Entry]:
    # `o` passes 734932 in rows 3 and 4 only, so the gate is closed for the first chunk.
    bases = (
        "hash",
        "redact['X']",
        "redact[0]",
        "faker",
        "passthrough",
        "categorical",
        "text_redact",
        "date_shift",
        "truncate",
        "bucket_perturb",
    )
    return {f"{b}@when": {**matrix[b], "when": "o > 734932"} for b in bases}


def _provider_labels(matrix: dict[str, Entry]) -> dict[str, Entry]:
    names = sorted(get_default_registry().known_providers())
    return {f"faker[{p}]": {**matrix["faker"], "provider": p} for p in names}


# --- 40-row tables --------------------------------------------------------------------------

ROWS = support.ROWS


def _values(kind: str) -> tuple[list[Any], pa.DataType]:
    if kind == "int64":
        return [734000 + i for i in range(ROWS)], pa.int64()
    if kind == "date32":
        return [dt.date(2020, 1, 1) + dt.timedelta(days=i) for i in range(ROWS)], pa.date32()
    return [f"zq-{i}-xx a{i}@b.example" for i in range(ROWS)], pa.string()


def _shaped(values: list[Any], type_: pa.DataType, shape: str) -> pa.Array:
    if shape == "null":
        values = [values[0], None, *values[2:]]
    elif shape == "allnull":
        values = [None] * ROWS
    elif shape == "empty":
        values = []
    return pa.array(values, type_)


def _lane_token(out: Any, token: str) -> str:
    return token if "chunked_route" in (out.quality_metrics or {}) else token + FULL_FRAME_MARK


def _run_table(
    columns: list[Entry],
    table: pa.Table,
    route: str,
    token: Callable[[list[pa.Table]], str],
    transforms: list[Entry] | None = None,
) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        path = support.write_source(table, Path(tmp) / "t.parquet")
        cfg = support.make_cfg(columns, path=path)
        if transforms:
            cfg["tables"][0]["transforms"] = transforms
            cfg = PipelineConfig.model_validate(cfg).model_dump()
        if route == "entry":
            # At least one slice, so a zero-row table still reaches the entry.
            starts = range(0, max(len(table), 1), support.CHUNK)
            chunks = [table.slice(i, support.CHUNK) for i in starts]
            return token(
                list(
                    run_mask_chunked(
                        cfg,
                        chunks,
                        table=support.TABLE,
                        engine_version=support.ENGINE_VERSION,
                        key_provider=key_provider(),
                    )
                )
            )
        runner = support.run_full_frame if route == "full" else support.run_default
        out = runner(cfg, table, key_provider=key_provider(), tuning=RunTuning(probe_routing=False))
        found = token([out.outputs[support.TABLE]])
        return _lane_token(out, found) if route == "lane" else found


_INTEGER: Entry = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}
_DATE: Entry = {"logical_type": "date", "parse_format": {"id": "date/iso8601/v1"}}
_ZERO_PAD: Entry = {
    "output_format": {
        "id": "integer/zero-pad/v1",
        "width": 8,
        "width_unit": "code_points",
        "pad": "0",
        "align": "right",
        "signed": True,
        "bit_width": 64,
    }
}


def _declared() -> Group:
    hashed: Entry = {**_HASH, "namespace": "c"}
    top: Entry = {"strategy": "top_code", "provider_config": {"cap": 20, "over_label": "20+"}}
    lower: Entry = {"strategy": "bucketize", "provider_config": {"width": 10, "format": "lower"}}
    labels = {
        "passthrough+integer": {**_COPY, **_INTEGER},
        "hash+integer": {**hashed, **_INTEGER},
        "top_code+integer": {**top, **_INTEGER},
        "bucketize[lower]+integer": {**lower, **_INTEGER},
        "passthrough+date": {**_COPY, **_DATE},
        "hash+date": {**hashed, **_DATE},
        "passthrough+integer+zero-pad": {**_COPY, **_INTEGER, **_ZERO_PAD},
        "bucketize[lower]+integer+zero-pad": {**lower, **_INTEGER, **_ZERO_PAD},
    }

    def columns(label: str) -> list[Entry]:
        return [{"name": "c", **labels[label]}, *_passthrough("o")]

    def run(label: str, source: str, route: str, shape: str) -> Outcome:
        dated = labels[label]["logical_type"] == "date"
        text = [f"2024-01-{i % 28 + 1:02d}" if dated else str(i + 1) for i in range(ROWS)]
        col = _shaped(text, pa.string(), shape)
        sibling = pa.array(_values("int64")[0][: len(col)], pa.int64())
        table = pa.table({"c": col, "o": sibling})
        # "1" to "40" cannot be told from a count in engine text, so only dates are searched for.
        secret = table if dated else table.drop_columns(["c"])
        return _outcome(
            lambda: _run_table(
                columns(label), table, route, lambda o: _types(o, _type_of(o, "c"), ("c",))
            ),
            secret,
        )

    return Group(labels, ("text40",), ("full", "lane"), run, columns)


# label: (parent key entry, child FK entry)
_LINKS: dict[str, tuple[Entry, Entry]] = {
    "hash>passthrough": (_HASH, _COPY),
    "passthrough>hash": (_COPY, _HASH),
    "hash>redact[0]": (_HASH, _ZERO),
    "hash>redact['X']": (_HASH, _TEXT),
    "hash>hash": (_HASH, _HASH),
    "hash>truncate": (_HASH, _CUT),
    "passthrough>passthrough": (_COPY, _COPY),
    "passthrough>redact[0]": (_COPY, _ZERO),
    "redact[0]>passthrough": (_ZERO, _COPY),
}
_MODES: dict[str, dict[str, Any]] = {
    "full_frame": {"execution_mode": "full_frame", "auto_chunk": False},
    "sequential": {"execution_mode": "sequential", "auto_chunk": False},
    "out_of_core": {"execution_mode": "out_of_core"},
    "auto": {},
}
_LINKED_TABLES = ("parent", "child")


def linked_config(label: str, root: Path) -> dict[str, Any]:
    parent_key, child_key = copy.deepcopy(_LINKS[label])

    def files(suffix: str) -> dict[str, Any]:
        return {
            t: {"type": "file", "format": "parquet", "path": str(root / f"{t}{suffix}.parquet")}
            for t in _LINKED_TABLES
        }

    return {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": files(""),
        "targets": files(".out"),
        "tables": [
            {"name": "parent", "columns": [{"name": "id", **parent_key}, *_passthrough("k")]},
            {
                "name": "child",
                "columns": [*_passthrough("cid"), {"name": "parent_id", **child_key}],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["parent_id"]}],
                "orphan_policy": "preserve",
                "namespace": "ns",
            }
        ],
    }


def _linked() -> Group:
    def columns(label: str) -> list[Entry]:
        tables = linked_config(label, Path())["tables"]
        return [column for t in tables for column in t["columns"]]

    def run(label: str, source: str, route: str, shape: str) -> Outcome:
        kind = _values(source)
        if source == "string":
            kind = [f"zq-{i}-xx" for i in range(ROWS)], pa.string()
        ids = _shaped(*kind, shape)
        names = pa.array([f"zq-row-{i}" for i in range(len(ids))], pa.string())
        sources = {
            "parent": pa.table({"id": ids, "k": names}),
            "child": pa.table({"cid": names, "parent_id": ids}),
        }

        def token() -> str:
            with tempfile.TemporaryDirectory() as tmp:
                config = linked_config(label, Path(tmp))
                for name, table in sources.items():
                    support.write_source(table, Path(config["sources"][name]["path"]))
                out = run_pipeline(
                    config,
                    sources,
                    engine_version=support.ENGINE_VERSION,
                    key_provider=key_provider(),
                    **_MODES[route],
                )
            keys = {"parent": "id", "child": "parent_id"}
            head = ">".join(str(out.outputs[t].schema.field(keys[t]).type) for t in keys)
            others = [
                (f"{t}.{f.name}", str(f.type))
                for t in keys
                for f in out.outputs[t].schema
                if f.name != keys[t]
            ]
            return _with_others(head, others)

        return _outcome(token, sources["parent"])

    return Group(_LINKS, ("int64", "string", "date32"), tuple(_MODES), run, columns)


_TARGETS = ("zip", "city", "state")


def _joint_mask() -> Group:
    labels = {"joint_mask": _COPY, "joint_mask+hash(c)": {**_HASH, "namespace": "c"}}
    options = {"columns": list(_TARGETS), "reference": "us_zip5_city_state", "key_by": "c"}

    def columns(label: str) -> list[Entry]:
        targets = [
            {"name": n, "strategy": "joint_mask", "provider_config": options} for n in _TARGETS
        ]
        return [{"name": "c", **labels[label]}, *targets]

    def run(label: str, source: str, route: str, shape: str) -> Outcome:
        table = pa.table(
            {"c": _shaped(*_values("string"), shape)}
            | {n: _shaped(*_values(source), shape) for n in _TARGETS}
        )

        def token(outs: list[pa.Table]) -> str:
            return "/".join(_type_of(outs, n) for n in _TARGETS) + f" c={_type_of(outs, 'c')}"

        return _outcome(lambda: _run_table(columns(label), table, route, token), table)

    return Group(labels, ("string", "int64"), ("full", "lane", "entry"), run, columns)


TRANSFORMS: dict[str, Entry] = {
    "derive": {"op": "derive", "column": "m", "expression": "o * 2"},
    "filter": {"op": "filter", "expression": "o >= 5"},
    "filter-none": {"op": "filter", "expression": "o < 0"},
    "sort": {"op": "sort", "by": ["o"], "ascending": False},
    "limit": {"op": "limit", "n": 20},
    "limit0": {"op": "limit", "n": 0},
    "dedupe": {"op": "dedupe", "columns": ["k"]},
}


def _transform() -> Group:
    strategies = {"hash": {**_HASH, "namespace": "c"}, "passthrough": _COPY, "redact[0]": _ZERO}
    labels = {f"{op}+{s}": (op, s) for op in TRANSFORMS for s in strategies}

    def columns(label: str) -> list[Entry]:
        op, strategy = labels[label]
        derived = [TRANSFORMS[op]["column"]] if op == "derive" else []
        return [{"name": "c", **strategies[strategy]}, *_passthrough("k", "o", *derived)]

    def run(label: str, source: str, route: str, shape: str) -> Outcome:
        op, _ = labels[label]
        col = _shaped(*_values(source), shape)
        keys = pa.array([f"zq-key-{i % 5}-kk" for i in range(len(col))], pa.string())
        table = pa.table({"c": col, "k": keys, "o": pa.array(range(len(col)), pa.int64())})

        def token(outs: list[pa.Table]) -> str:
            masked = _type_of(outs, "c")
            if op != "derive":
                return _types(outs, masked, ("c",))
            return _types(outs, f"{masked} m={_type_of(outs, 'm')}", ("c", "m"))

        # `o` is the row index the ops read, not source data.
        return _outcome(
            lambda: _run_table(columns(label), table, route, token, [TRANSFORMS[op]]),
            table.drop_columns(["o"]),
        )

    return Group(labels, ("string", "int64"), ("full", "lane", "entry"), run, columns)


_BUILDERS: dict[str, Callable[[], Group]] = {
    "matrix": lambda: _single(_strategies(), tuple(_source_types())),
    "variant": lambda: _single(_variant_labels(_strategies()), tuple(_source_types())),
    "gated": lambda: _single(_gated_labels(_strategies()), tuple(_source_types())),
    "provider": lambda: _single(_provider_labels(_strategies()), ("c_str", "c_i64_null")),
    "declared": _declared,
    "linked": _linked,
    "joint_mask": _joint_mask,
    "transform": _transform,
}
GROUPS = tuple(_BUILDERS)


def groups() -> dict[str, Group]:
    return {name: build() for name, build in _BUILDERS.items()}
