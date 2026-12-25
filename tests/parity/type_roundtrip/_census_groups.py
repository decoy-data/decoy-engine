"""The census's groups. A row is `<group>|<label>|<source>|<route>` and has one token per shape."""

from __future__ import annotations

from collections.abc import Callable

import pyarrow as pa

from tests.parity.type_roundtrip import _census as census
from tests.parity.type_roundtrip._cells import (
    CANARIES,
    _leaf_texts,
    _leaked,
    _source_types,
    _strategies,
)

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
        for shape in census.SHAPES:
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
