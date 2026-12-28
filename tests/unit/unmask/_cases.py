"""One small job per way the cells of an fpe column can be made, with what unmask must say."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

A, B, C, D = "123456789", "987654321", "555666777", "000000042"
ORPHAN = "777777777"
REVERSED = "reversed_unverified"
MIXED = "not_reversed_mixed"
ONE_WAY = "irreversible"
UNTOUCHED = "untouched"
IN_MEMORY = ("full_frame", "auto", "sequential", "chunked")
EVERY = (*IN_MEMORY, "out_of_core")


def fpe(name: str, *, when: str | None = None, **settings: Any) -> dict[str, Any]:
    entry = {
        "name": name,
        "strategy": "fpe",
        "namespace": "ns",
        "provider_config": {"charset": "digits", **settings},
    }
    return {**entry, "when": when} if when else entry


def other(name: str, strategy: str, **more: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **more}


def edge(
    parent: str, columns: list[str], child: str, keys: list[str], policy: str
) -> dict[str, Any]:
    return {
        "parent": {"table": parent, "columns": columns},
        "children": [{"table": child, "columns": keys}],
        "orphan_policy": policy,
        "namespace": "ns",
    }


@dataclass(frozen=True)
class Case:
    """`expected` maps `table.column` to its status, or to `(not_reversed_mixed, cause)`."""

    tables: dict[str, tuple[pa.Table, list[dict[str, Any]]]]
    expected: dict[str, Any]
    relationships: list[dict[str, Any]] = field(default_factory=list)
    routes: tuple[str, ...] = IN_MEMORY
    # Child keys the mask run declares `from_parent`. It refuses a child rule that differs from its
    # parent's, but `unmask` still reads such a config, written for an engine that ran it.
    masked_as_from_parent: tuple[str, ...] = ()


def one(
    values: list[Any], *, routes: tuple[str, ...] = EVERY, kind: Any = None, **settings: Any
) -> Case:
    table = pa.table({"x": pa.array(values, kind or pa.string())})
    return Case({"t": (table, [fpe("x", **settings)])}, {"t.x": REVERSED}, routes=routes)


def key_pair(
    policy: str,
    child: dict[str, Any],
    status: Any,
    *,
    parent: dict[str, Any] | None = None,
    parent_status: Any = REVERSED,
    keys: list[Any] | None = None,
    differs: bool = False,
) -> Case:
    values = keys or ([A, C, A, None] if policy == "fail" else [A, C, ORPHAN, None])
    tables = {
        "p": (pa.table({"id": [A, B, C]}), [parent or fpe("id")]),
        "c": (
            pa.table({"fk": pa.array(values, pa.string()), "x": [A, B, C, D]}),
            [child, fpe("x")],
        ),
    }
    return Case(
        tables,
        {"p.id": parent_status, "c.fk": status, "c.x": REVERSED},
        [edge("p", ["id"], "c", ["fk"], policy)],
        masked_as_from_parent=("fk",) if differs else (),
    )


FROM_PARENT = other("fk", "from_parent")
ORPHANS = (MIXED, "orphan_policy")
GATED = (MIXED, "when_gate")
KINDS = ["A", "B", "A", "B"]


def _gated(values: list[str]) -> Case:
    table = pa.table({"x": values, "y": [A, B, C, D], "k": KINDS})
    columns = [fpe("x", when="k == 'A'"), fpe("y"), other("k", "passthrough")]
    return Case({"t": (table, columns)}, {"t.x": GATED, "t.y": REVERSED})


def _composite(policy: str, x: list[Any], y: list[Any], status: Any, *, swap: bool = False) -> Case:
    first, second = ("b", "a") if swap else ("a", "b")
    tables = {
        "p": (pa.table({"a": [A, B], "b": [C, D]}), [fpe("a"), fpe("b")]),
        "c": (pa.table({"x": x, "y": y}), [fpe("x"), fpe("y")]),
    }
    expected = {"p.a": REVERSED, "p.b": REVERSED, "c.x": status, "c.y": status}
    return Case(tables, expected, [edge("p", [first, second], "c", ["x", "y"], policy)])


def _chain(first: str, second: str, last: list[str], b: Any, c: Any, **group: Any) -> Case:
    tables = {
        "a": (pa.table({"id": [A, B, C]}), [fpe("id", **group)]),
        "b": (pa.table({"bid": [A, B]}), [fpe("bid", **group)]),
        "c": (pa.table({"cid": last}), [fpe("cid", **group)]),
    }
    edges = [edge("a", ["id"], "b", ["bid"], first), edge("b", ["bid"], "c", ["cid"], second)]
    return Case(tables, {"a.id": REVERSED, "b.bid": b, "c.cid": c}, edges)


def _two_parents(status: Any, second: str = "qid", charset: str = "digits", **group: Any) -> Case:
    tables = {
        "p": (pa.table({"id": [A, B]}), [fpe("id", **group)]),
        "q": (pa.table({second: [C, D]}), [fpe(second, charset=charset, **group)]),
        "c": (pa.table({"fk": [A, C]}), [fpe("fk", **group)]),
    }
    edges = [edge("p", ["id"], "c", ["fk"], "fail"), edge("q", [second], "c", ["fk"], "fail")]
    return Case(
        tables,
        {"p.id": REVERSED, f"q.{second}": REVERSED, "c.fk": status},
        edges,
        masked_as_from_parent=("fk",) if charset == "alphanum" else (),
    )


SELF_REFERENCE = Case(
    {"e": (pa.table({"id": [A, B, C], "boss": [None, A, A]}), [fpe("id"), fpe("boss")])},
    {"e.id": REVERSED, "e.boss": REVERSED},
    [edge("e", ["id"], "e", ["boss"], "fail")],
)
GROUP = {"fpe_join_group": "g"}
CARD = "4532015112830366"

CASES: dict[str, Case] = {
    # One rule made every cell.
    "nulls_and_blanks": one([A, None, "", B]),
    "separators": one(["123-45-6789", " 987654321 ", "A1234567"]),
    "integers": one([123456789, None, 2**60 + 1, 7654321], kind=pa.int64()),
    "keep_bin": one([CARD, "4532-0151-1283-0366"], checksum="luhn", keep_bin=6),
    "npi": one(["1234567893"], checksum="npi"),
    "isbn13": one(["9780306406157", "978-0-306-40615-7"], checksum="isbn13"),
    "ean13": one(["4006381333931"], checksum="ean13"),
    "gtin": one(["00012345600012", "4006381333931"], checksum="gtin"),
    "vin": one(["1M8GDM9AXKP042788"], checksum="vin", charset="0123456789ABCDEFGHJKLMNPRSTUVWXYZ"),
    "luhn_valid": one([CARD], validate_luhn=True),
    "join_group": Case(
        {"t": (pa.table({"x": [A, B], "y": [B, A]}), [fpe("x", **GROUP), fpe("y", **GROUP)])},
        {"t.x": REVERSED, "t.y": REVERSED},
        routes=EVERY,
    ),
    # A gate leaves rows as they were; a short one must not stop the call.
    "when": _gated([A, B, C, D]),
    "when_short": _gated([A, "7", C, "8"]),
    # A child holds its parent's values, whatever it declares.
    "child_fail": key_pair("fail", fpe("fk"), REVERSED),
    "child_remap": key_pair("remap", fpe("fk"), REVERSED),
    "child_preserve": key_pair("preserve", fpe("fk"), ORPHANS),
    "child_warn": key_pair("warn", fpe("fk"), ORPHANS),
    "from_parent_fail": key_pair("fail", FROM_PARENT, REVERSED),
    "from_parent_remap": key_pair("remap", FROM_PARENT, REVERSED),
    "from_parent_preserve": key_pair("preserve", FROM_PARENT, ORPHANS),
    "hash_child": key_pair("fail", other("fk", "hash", namespace="ns"), REVERSED, differs=True),
    "child_own_settings": key_pair("fail", fpe("fk", charset="alphanum"), REVERSED, differs=True),
    "child_own_gate": key_pair("fail", fpe("fk", when="fk == 'x'"), REVERSED, differs=True),
    "gated_parent": key_pair(
        "fail", FROM_PARENT, GATED, parent=fpe("id", when="id != '987654321'"), parent_status=GATED
    ),
    "hash_parent": key_pair(
        "fail",
        fpe("fk"),
        ONE_WAY,
        parent=other("id", "hash", namespace="ns"),
        parent_status=ONE_WAY,
        differs=True,
    ),
    "chain_fail": _chain("fail", "fail", [A, B], REVERSED, REVERSED),
    "chain_remap": _chain("remap", "remap", [A, C], REVERSED, ORPHANS),
    "chain_remap_group": _chain("remap", "remap", [A, C], REVERSED, REVERSED, **GROUP),
    "self_reference": SELF_REFERENCE,
    "composite_fail": _composite("fail", [A, B], [C, D], REVERSED),
    "composite_swapped": _composite("fail", [C, D], [A, B], REVERSED, swap=True),
    "composite_remap": _composite("remap", [A, ORPHAN], [C, ORPHAN], REVERSED),
    "composite_preserve": _composite("preserve", [A, ORPHAN], [C, ORPHAN], ORPHANS),
    "two_parents": _two_parents((MIXED, "several_parent_rules")),
    "two_parents_one_name": _two_parents(REVERSED, "id"),
    "two_parents_one_alphabet": _two_parents(REVERSED, "id", "0123456789"),
    "two_parents_other_charset": _two_parents((MIXED, "several_parent_rules"), "id", "alphanum"),
    "two_parents_one_group": _two_parents(REVERSED, **GROUP),
}
