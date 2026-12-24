"""The Arrow type a masked column is published with, stated from the job's config and source
schemas alone. No module outside this package imports it.

The answer is a type or `Undeclared(reason)`. A type is given only for a job shape, column entry
and source type measured on at least two routes that agree for a column with values. Everything
else is undeclared, with the reason: undeclared is no claim, not a guess. A type says nothing
about whether the job is admitted.

Facts that have an owner are read from it: the declared contract and its cast type, the
`deterministic` flag, the computed Faker draws, the date-shift window keys and the columns an entry
writes.

Pattern: declared return type (Apache DataFusion ScalarUDFImpl::return_type, Apache-2.0; Dask
DataFrame meta, BSD-3-Clause). See:
https://datafusion.apache.org/library-user-guide/functions/adding-udfs.html.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeAlias

import pyarrow as pa

from decoy_engine.contracts._declared_formats import DateIso, IntegerAscii, IntegerZeroPad
from decoy_engine.contracts.declared_casting import (
    CONTRACT_FIELDS,
    DeclaredCastContractError,
    build_contract,
)
from decoy_engine.contracts.value_keyed import resolve_deterministic
from decoy_engine.declared_casting import arrow_type
from decoy_engine.plan.column_access import column_access
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.providers_v2._faker_draw_contracts import (
    FAMILY_CHOICE,
    FAMILY_UUID,
    faker_draw_contract,
)
from decoy_engine.transforms.date_shift import WINDOW_BOUND_KEYS


@dataclass(frozen=True)
class Undeclared:
    reason: str


Answer: TypeAlias = pa.DataType | Undeclared
_T = pa.types
_STRING = pa.string()

# Column keys whose default leaves the answer alone; any other value is not measured.
_DEFAULTS: dict[str, tuple[Any, ...]] = {
    "cardinality_mode": (None,),
    "scale": (None,),
    "coherent_with": (None, [], ()),
    "backend_type": (None,),
    "backend_version": (None,),
    "pool_size": (None,),
    "vault": (None, False),
    "allow_collisions": (None, False),
    "dtype": (None,),
    "sentinel_to_null": (None,),
    "error_policy": (None, "fail"),
}
# The measured source types; a rule answers for no other.
MEASURED_SOURCE_TYPES: tuple[pa.DataType, ...] = (
    pa.decimal128(12, 2), pa.decimal256(40, 4), pa.int8(), pa.int32(), pa.int64(), pa.uint64(),
    pa.float32(), pa.float64(), pa.date32(), pa.date64(), pa.timestamp("ms", tz="UTC"),
    pa.timestamp("ns"), pa.string(), pa.large_string(), pa.binary(), pa.bool_(),
    pa.list_(pa.int32()), pa.list_(pa.int64()), pa.struct([("a", pa.int16())]),
    pa.dictionary(pa.int32(), pa.string()),
)  # fmt: skip


def _is_text(t: pa.DataType) -> bool:
    return _T.is_string(t) or _T.is_large_string(t)


def _narrowed(t: pa.DataType) -> pa.DataType:
    return _STRING if _T.is_large_string(t) else t


def _literal(value: Any) -> pa.DataType | None:
    if isinstance(value, bool):
        return pa.bool_()
    if isinstance(value, str):
        return _STRING
    if isinstance(value, int):
        return pa.int64() if -(2**63) <= value < 2**63 else None
    if isinstance(value, float):
        return pa.float64() if value == value and abs(value) != float("inf") else None
    return None


def _only(options: Mapping[str, Any], free: tuple[str, ...], fixed: Mapping[str, Any]) -> bool:
    """Every option is a free one or a fixed one at its measured value."""
    return all(k in free or (k in fixed and fixed[k] == v) for k, v in options.items())


# Exact measured source types, not type families: a family test here would be a shape decision.
_SHIFTED = (pa.date32(), pa.date64(), pa.timestamp("ms", tz="UTC"))
_UNHASHED = (pa.float32(), pa.float64(), pa.timestamp("ns"))
_BUCKETED = (pa.float32(), pa.float64(), pa.decimal128(12, 2), pa.int8(), pa.int32())


def _passthrough(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    return _narrowed(t) if not o else Undeclared("option not measured")


def _hash(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    if o:
        return Undeclared("option not measured")
    if t in _UNHASHED:
        return Undeclared("no measured route publishes this source type")
    return _STRING


def _truncate(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    if not _only(o, ("length", "mask_char"), {"keep": "tail"}):
        return Undeclared("option not measured")
    return _STRING


def _redact(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    if set(o) - {"redact_with"}:
        return Undeclared("option not measured")
    kind = _literal(o["redact_with"]) if "redact_with" in o else _STRING
    return kind if kind is not None else Undeclared("literal kind not measured")


def _text_redact(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    if not o:
        return _STRING
    if (
        set(o) == {"token", "label_token"}
        and isinstance(o["token"], str)
        and o["label_token"] is True
    ):
        return _STRING
    return Undeclared("option not measured")


def _text_mask(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    if not _only(o, ("token",), {"unmatched_span_policy": "replace_with_token"}):
        return Undeclared("option not measured")
    if not isinstance(o.get("token"), str):
        return Undeclared("option not measured")
    return _STRING if _is_text(t) else Undeclared("one route publishes")


def _group_key(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    return _STRING if set(o) == {"group_by"} else Undeclared("option not measured")


def _faker(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    if o or resolve_deterministic(e) is not True:
        return Undeclared("option not measured")
    draw = faker_draw_contract(str(e.get("provider")))
    if draw is None:
        return Undeclared("no owner states the value type of a pool provider")
    if draw.family == FAMILY_UUID:
        return _STRING
    if draw.family == FAMILY_CHOICE and (_T.is_string(t) or t == pa.int64()):
        return _STRING
    return Undeclared("computed draw not published on two routes for this source type")


def _categorical(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    if set(o) != {"categories", "weights"} or resolve_deterministic(e) is not True:
        return Undeclared("option not measured")
    kinds = {_literal(c) for c in o["categories"]}
    if len(kinds) != 1 or kinds & {None, pa.bool_()}:
        return Undeclared("label kinds not measured")
    return kinds.pop()


def _date_shift(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    if not _only(o, WINDOW_BOUND_KEYS, {"date_format": "%Y-%m-%d"}):
        return Undeclared("option not measured")
    return t if t in _SHIFTED else Undeclared("no measured route publishes this source type")


def _top_code(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    if set(o) - {"cap", "over_label", "floor", "under_label"}:
        return Undeclared("option not measured")
    numeric = _T.is_integer(t) or _T.is_floating(t)
    return _STRING if numeric else Undeclared("no measured route publishes this source type")


def _bucketize(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    if set(o) - {"width", "format"} or o.get("format", "range") not in ("range", "lower"):
        return Undeclared("option not measured")
    if t in _BUCKETED:
        return _STRING
    return Undeclared("no measured route publishes this source type")


def _fpe(o: Mapping[str, Any], e: Mapping[str, Any], t: pa.DataType) -> Answer:
    if o != {"charset": "digits", "preserve_separators": False}:
        return Undeclared("option not measured")
    wide = _T.is_integer(t) and t.bit_width >= 32
    return _STRING if wide else Undeclared("no measured route publishes this source type")


_Rule = Callable[[Mapping[str, Any], Mapping[str, Any], pa.DataType], Answer]
_RULES: dict[str, _Rule] = {
    "passthrough": _passthrough,
    "hash": _hash,
    "truncate": _truncate,
    "redact": _redact,
    "text_redact": _text_redact,
    "text_mask": _text_mask,
    "group_key": _group_key,
    "faker": _faker,
    "categorical": _categorical,
    "date_shift": _date_shift,
    "top_code": _top_code,
    "bucketize": _bucketize,
    "fpe": _fpe,
}
_UNDECLARED_STRATEGIES: dict[str, str] = {
    "bucket_perturb": "a route publishes another type",
    "windowed_date": "no rule states its type",
    "code_set": "one route publishes",
    "derived": "one route publishes",
    "derived_aggregate": "one route publishes",
    "formula": "one route publishes",
    "geo_generalize": "one route publishes",
    "grouped_series": "one route publishes",
    "shuffle": "one route publishes",
    "joint_mask": "one route publishes",
    "nested": "no measured route publishes",
    "tokenize": "no measured route publishes",
}
RULED_STRATEGIES = frozenset(_RULES) | frozenset(_UNDECLARED_STRATEGIES)


def _gate(entry: Mapping[str, Any]) -> bool:
    when = entry.get("when")
    return isinstance(when, str) and bool(when.strip())


def _contract(entry: Mapping[str, Any]) -> tuple[pa.DataType, bool] | Undeclared | None:
    """(cast type, has an output format) for a measured contract shape; None for no contract."""
    fields = {k: entry[k] for k in CONTRACT_FIELDS if entry.get(k) is not None}
    if not fields.keys() - {"error_policy", "sentinel_to_null"}:
        return None
    try:
        model = build_contract(fields)
    except DeclaredCastContractError:
        return Undeclared("declared contract not measured")
    parse, out = model.parse_format, model.output_format
    if type(parse) is DateIso and out is None:
        return arrow_type(model), False
    if type(parse) is IntegerAscii and arrow_type(model) == pa.int64():
        if out is None or type(out) is IntegerZeroPad:
            return pa.int64(), out is not None
    return Undeclared("declared contract not measured")


def _plain(entry: Mapping[str, Any], source: pa.DataType) -> Answer:
    """One column by its own entry: no link, no transform."""
    strategy = entry["strategy"]
    if strategy not in RULED_STRATEGIES:
        raise KeyError(strategy)
    if source not in MEASURED_SOURCE_TYPES:
        return Undeclared("source type not measured")
    for key, defaults in _DEFAULTS.items():
        if entry.get(key) not in defaults:
            return Undeclared(f"`{key}` is not measured")
    if strategy in _UNDECLARED_STRATEGIES:
        return Undeclared(_UNDECLARED_STRATEGIES[strategy])
    options = entry.get("provider_config") or {}
    contract = _contract(entry)
    if isinstance(contract, Undeclared):
        return contract
    if _gate(entry):
        if strategy == "passthrough" and not options and contract is None:
            return _narrowed(source)
        return Undeclared("gated")
    if contract is not None:
        return _declared(strategy, options, contract, source)
    return _RULES[strategy](options, entry, source)


def _declared(
    strategy: str,
    options: Mapping[str, Any],
    contract: tuple[pa.DataType, bool],
    source: pa.DataType,
) -> Answer:
    cast, formatted = contract
    if not _T.is_string(source):
        return Undeclared("declared contract not measured")
    if strategy == "passthrough" and not options:
        if formatted:
            return _STRING
        return Undeclared("the directly called chunked entry publishes the uncast type")
    if strategy == "hash" and not options and not formatted:
        return _STRING
    if strategy == "top_code" and not formatted and _T.is_integer(cast):
        return _top_code(options, {}, cast)
    return Undeclared("declared contract with this strategy: one route publishes or none")


_KEY_TYPES = (pa.int64(), pa.string(), pa.date32())
_CHILD = frozenset({"passthrough", "hash", "redact", "truncate"})
_LINKS = frozenset(
    {
        ("hash", "passthrough"), ("hash", "hash"), ("hash", "redact[int]"), ("hash", "redact[str]"),
        ("hash", "truncate"), ("passthrough", "passthrough"), ("passthrough", "hash"),
        ("passthrough", "redact[int]"),
    }
)  # fmt: skip
_Key = tuple[str, str]


def _child_class(entry: Mapping[str, Any]) -> str:
    if entry["strategy"] != "redact":
        return str(entry["strategy"])
    literal = (entry.get("provider_config") or {}).get("redact_with", "")
    if isinstance(literal, int) and not isinstance(literal, bool):
        return "redact[int]"
    return "redact[str]" if isinstance(literal, str) else "redact[other]"


def _bare(entry: Mapping[str, Any]) -> bool:
    """A passthrough with no option, gate or contract."""
    return (
        entry["strategy"] == "passthrough"
        and not entry.get("provider_config")
        and not _gate(entry)
        and _contract(entry) is None
    )


def _job_fence(tables: Mapping[str, Mapping[str, Any]]) -> str | None:
    """Why no column of the job is answered, or None. Checked before any column or key rule."""
    registry = get_default_registry()
    for table in tables.values():
        if table.get("transforms"):
            return "a table of the job has transforms: one route publishes"
        for entry in table.get("columns") or []:
            access = column_access(entry, registry)
            if access.writes_unknown or access.writes - {entry["name"]}:
                return "a column of the job writes other columns: one route publishes"
    return None


def _link(config: Mapping[str, Any], tables: Mapping[str, Any]) -> tuple[_Key, _Key] | str | None:
    """(parent key, child key) of the one measured relationship shape; None for no relationship;
    a reason when the job has relationships of any other shape."""
    relationships = config.get("relationships") or []
    if not relationships:
        return None if len(tables) == 1 else "more than one table: not measured"
    if len(relationships) != 1 or len(relationships[0]["children"]) != 1:
        return "relationship shape not measured"
    rel = relationships[0]
    parent, child = rel["parent"], rel["children"][0]
    if len(parent["columns"]) != 1 or len(child["columns"]) != 1:
        return "relationship shape not measured"
    if parent["table"] == child["table"] or set(tables) != {parent["table"], child["table"]}:
        return "relationship shape not measured"
    if rel.get("orphan_policy") != "preserve":
        return "relationship shape not measured"
    return (parent["table"], parent["columns"][0]), (child["table"], child["columns"][0])


def mask_output_types(
    config: Mapping[str, Any], source_schemas: Mapping[str, pa.Schema]
) -> dict[tuple[str, str], Answer]:
    """`(table, column)` to its declared type, for every configured column of a mask table.

    `config` is the validated pipeline config; `source_schemas` holds each table's physical
    schema. A strategy with no rule raises `KeyError` whatever else the job holds; so does a
    column missing from its schema."""
    tables = {t["name"]: t for t in config["tables"]}
    entries = {(n, c["name"]): c for n, t in tables.items() for c in t.get("columns") or []}
    for entry in entries.values():
        if entry["strategy"] not in RULED_STRATEGIES:
            raise KeyError(entry["strategy"])
    fence = _job_fence(tables)
    link = _link(config, tables) if fence is None else fence
    if isinstance(link, str):
        return {key: Undeclared(link) for key in entries}

    def source(key: _Key) -> pa.DataType:
        return source_schemas[key[0]].field(key[1]).type

    if link is None:
        return {key: _plain(entry, source(key)) for key, entry in entries.items()}
    parent, child = link
    return {key: _linked(key, parent, child, entries, source) for key in entries}


def _linked(
    key: _Key, parent: _Key, child: _Key, entries: Mapping[_Key, Any], source: Any
) -> Answer:
    """One column of the measured two-table job: the key answers, the child takes its answer."""
    if parent not in entries or child not in entries:
        return Undeclared("relationship shape not measured")
    if any(not _bare(e) for k, e in entries.items() if k not in (parent, child)):
        return Undeclared("a non-key column of a linked table is masked: not measured")
    if key not in (parent, child):
        return Undeclared("non-key column of a linked table: not measured")
    up, own = entries[parent], entries[child]
    if source(parent) not in _KEY_TYPES or source(parent) != source(child):
        return Undeclared("key type not measured")
    if _gate(up) or _contract(up) is not None or up.get("provider_config"):
        return Undeclared("key entry not measured")
    if up["strategy"] not in ("hash", "passthrough"):
        return Undeclared("key strategy published by no measured route")
    if _gate(own) or _contract(own) is not None or own["strategy"] not in _CHILD:
        return Undeclared("child entry not measured")
    if not isinstance(_plain(own, source(child)), pa.DataType):
        return Undeclared("child entry not measured")
    if (up["strategy"], _child_class(own)) not in _LINKS:
        return Undeclared("link pair not measured")
    return _plain(up, source(parent))
