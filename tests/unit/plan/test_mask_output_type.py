"""The declared output type of a masked column: one vector per rule, and no caller yet."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import decoy_engine
from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.execution.native._chunked_schema_rule import group_key_pinned_columns
from decoy_engine.plan._output_type import _mask
from decoy_engine.plan._output_type._mask import (
    MEASURED_SOURCE_TYPES,
    RULED_STRATEGIES,
    Undeclared,
    mask_output_types,
)
from tests.parity.type_roundtrip._census import _DATE as _DATED
from tests.parity.type_roundtrip._census import _INTEGER, _ZERO_PAD, linked_config

STRING, INT, DOUBLE, BOOL = pa.string(), pa.int64(), pa.float64(), pa.bool_()
DATE = pa.date32()

OPTION = "option not measured"
SOURCE = "no measured route publishes this source type"
CONTRACT = "declared contract not measured"
PAIRING = "declared contract with this strategy: one route publishes or none"
CHUNK = "the type of a chunk with no values is not fixed: not measured"


def _entry(strategy: str, options: dict[str, Any] | None = None, **keys: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {"strategy": strategy, **keys}
    if options is not None:
        entry["provider_config"] = options
    return entry


def _faker(provider: str, **keys: Any) -> dict[str, Any]:
    return _entry("faker", provider=provider, **keys)


def _labels(*categories: Any) -> dict[str, Any]:
    options = {"categories": list(categories), "weights": [1] * len(categories)}
    return _entry("categorical", options)


_FPE = {"charset": "digits", "preserve_separators": False}
_GROUP = _entry("group_key", {"group_by": ["k"]})
_EMAIL = _entry("email_mask", {"keep": "domain_class"}, namespace="c")
_IP = _entry("ip_prefix", {"keep_bits_v4": 24, "keep_bits_v6": 48}, namespace="c")

DRAW = "computed draw not published on two routes for this source type"
POOL = "no owner states the value type of a pool provider"
LITERAL = "literal kind not measured"
LABELS = "label kinds not measured"
_STAMP = pa.timestamp("ms", tz="UTC")
_DEC = pa.decimal128(12, 2)
_MASKED = {"token": "[X]", "unmatched_span_policy": "replace_with_token"}

# (entry, source type, declared type or reason)
# fmt: off
VECTORS: list[tuple[dict[str, Any], pa.DataType, pa.DataType | str]] = [
    (_entry("passthrough"), INT, INT),
    (_entry("passthrough"), pa.large_string(), STRING),
    (_entry("passthrough"), pa.binary(), pa.binary()),
    (_entry("passthrough", {"x": 1}), INT, OPTION),
    (_entry("hash"), INT, STRING),
    (_entry("hash"), pa.float32(), SOURCE),
    (_entry("hash"), pa.float64(), SOURCE),
    (_entry("hash"), pa.timestamp("ns"), SOURCE),
    (_entry("hash", {"x": 1}), INT, OPTION),
    (_entry("truncate", {"length": 3, "mask_char": "*", "keep": "tail"}), INT, STRING),
    (_entry("truncate", {"length": 3, "keep": "head"}), STRING, OPTION),
    (_entry("redact"), INT, STRING),
    (_entry("redact", {"redact_with": "X"}), INT, STRING),
    (_entry("redact", {"redact_with": 0}), STRING, INT),
    (_entry("redact", {"redact_with": 1.5}), STRING, DOUBLE),
    (_entry("redact", {"redact_with": True}), STRING, BOOL),
    (_entry("redact", {"redact_with": 2**63}), STRING, LITERAL),
    (_entry("redact", {"redact_with": float("nan")}), STRING, LITERAL),
    (_entry("redact", {"x": 1}), STRING, OPTION),
    (_entry("text_redact"), INT, STRING),
    (_entry("text_redact", {"token": "[X]", "label_token": True}), STRING, STRING),
    (_entry("text_redact", {"token": "[X]"}), STRING, OPTION),
    (_entry("text_redact", {"token": "[X]", "label_token": False}), STRING, OPTION),
    (_entry("text_mask", {"token": "[X]"}), STRING, STRING),
    (_entry("text_mask", _MASKED), pa.large_string(), STRING),
    (_entry("text_mask", {"token": "[X]"}), INT, "one route publishes"),
    (_entry("text_mask"), STRING, OPTION),
    (_GROUP, DOUBLE, STRING),
    (_entry("group_key"), STRING, OPTION),
    (_labels("a", "b"), INT, STRING),
    (_labels(1, 2), STRING, INT),
    (_labels(1.5, 2.5), STRING, DOUBLE),
    (_labels(1, 2.5), STRING, LABELS),
    (_labels(True, False), STRING, LABELS),
    (_entry("categorical", {"categories": ["a"]}), STRING, OPTION),
    (_entry("date_shift"), DATE, CHUNK),
    (_entry("date_shift", {"min_days": -3, "max_days": 3}), DATE, CHUNK),
    (_entry("date_shift", {"date_format": "%Y-%m-%d"}), pa.date64(), CHUNK),
    (_entry("date_shift", {"min_days": -3, "max_days": 3}), _STAMP, _STAMP),
    (_entry("date_shift", {"date_format": "%Y-%m-%d"}), _STAMP, _STAMP),
    (_entry("date_shift"), _STAMP, _STAMP),
    (_entry("date_shift"), STRING, SOURCE),
    (_entry("date_shift", {"date_format": "%d/%m/%Y"}), DATE, OPTION),
    (_entry("top_code", {"cap": 1, "floor": 0}), DOUBLE, CHUNK),
    (_entry("top_code", {"cap": 1}), INT, CHUNK),
    (_entry("bucketize", {"width": 10}), pa.int32(), CHUNK),
    (_entry("bucketize", {"width": 10, "format": "lower"}), _DEC, CHUNK),
    (_entry("fpe", _FPE), pa.uint64(), CHUNK),
    (_entry("fpe", _FPE), INT, CHUNK),
    (_EMAIL, STRING, CHUNK),
    (_EMAIL, pa.large_string(), CHUNK),
    (_EMAIL, pa.dictionary(pa.int32(), STRING), CHUNK),
    (_EMAIL, INT, CHUNK),
    (_IP, STRING, CHUNK),
    (_IP, pa.large_string(), CHUNK),
    (_IP, pa.dictionary(pa.int32(), STRING), CHUNK),
    (_IP, INT, CHUNK),
    (_faker("uuid"), DOUBLE, STRING),
    (_faker("random_choice"), STRING, STRING),
    (_faker("random_choice"), INT, STRING),
    (_faker("random_choice"), DATE, DRAW),
    (_faker("random_int_range"), INT, DRAW),
    (_faker("address_city"), STRING, POOL),
    (_faker("uuid", provider_config={"x": 1}), STRING, OPTION),
    (_entry("bucket_perturb", {"width": 3}), DATE, "a route publishes another type"),
    (_entry("windowed_date"), DATE, "no rule states its type"),
    (_entry("shuffle"), STRING, "one route publishes"),
    (_entry("tokenize"), STRING, "no measured route publishes"),
    # Rules 4 to 7.
    (_entry("passthrough"), pa.int16(), "source type not measured"),
    (_entry("hash", vault=True), STRING, "`vault` is not measured"),
    (_entry("hash", error_policy="null"), STRING, "`error_policy` is not measured"),
    (_entry("hash", when="o > 1"), STRING, "gated"),
    (_entry("passthrough", when="o > 1"), INT, INT),
    (_entry("passthrough", {"x": 1}, when="o > 1"), INT, "gated"),
    (_entry("passthrough", when="o > 1", **_INTEGER), STRING, "gated"),
    (_entry("hash", **_INTEGER), STRING, STRING),
    (_entry("hash", **_DATED), STRING, STRING),
    (_entry("top_code", {"cap": 1}, **_INTEGER), STRING, CHUNK),
    (_entry("passthrough", **_INTEGER, **_ZERO_PAD), STRING, STRING),
    (_entry("hash", **_INTEGER), INT, CONTRACT),
    (_entry("hash", logical_type="decimal"), STRING, CONTRACT),
    (_entry("hash", **_INTEGER, **_ZERO_PAD), STRING, PAIRING),
    (_entry("top_code", {"cap": 1}, **_DATED), STRING, CHUNK),
    (_entry("bucketize", {"width": 10}, **_INTEGER), STRING, CHUNK),
]
# fmt: on


def _ask(columns: list[dict[str, Any]], source: pa.DataType) -> list[Any]:
    """The answer for each named column of a one-table job whose columns are all `source`."""
    config = {"tables": [{"name": "t", "columns": columns}]}
    schema = pa.schema({c["name"]: source for c in columns})
    answers = mask_output_types(config, {"t": schema})
    return [answers[("t", c["name"])] for c in columns]


def _answer(entry: dict[str, Any], source: pa.DataType = STRING) -> pa.DataType | str:
    [found] = _ask([{"name": "c", **entry}], source)
    return found.reason if isinstance(found, Undeclared) else found


def _vector_id(index: int) -> str:
    entry, source, _ = VECTORS[index]
    return f"{index}-{entry['strategy']}-{source}"


@pytest.mark.parametrize("index", range(len(VECTORS)), ids=_vector_id)
def test_each_rule_declares_its_type(index: int) -> None:
    entry, source, expected = VECTORS[index]
    assert _answer(entry, source) == expected


def test_there_is_one_rule_or_one_named_reason_per_registered_strategy() -> None:
    assert set(SCALAR_HANDLERS) == RULED_STRATEGIES
    unknown = {"name": "z", "strategy": "no_such_strategy"}
    for columns, source in (
        ([unknown], STRING),
        ([{**unknown, "when": "o > 1"}], STRING),
        ([unknown], pa.int16()),
    ):
        with pytest.raises(KeyError):
            _ask(columns, source)
    fenced = {"tables": [{"name": "t", "columns": [unknown], "transforms": [{"op": "limit"}]}]}
    with pytest.raises(KeyError):
        mask_output_types(fenced, {"t": pa.schema({"z": STRING})})


# fmt: off
UNVARIED: dict[str, Any] = {
    "cardinality_mode": "unique", "scale": 2.0, "coherent_with": ["k"], "backend_type": "mimesis",
    "backend_version": "1", "pool_size": 10, "vault": True, "allow_collisions": True,
    "dtype": "int64", "sentinel_to_null": ["NA"], "error_policy": "null", "when": "o > 1",
    "logical_type": "decimal",
}
# fmt: on


def test_an_unvaried_key_or_option_declares_nothing() -> None:
    answered = [(e, s) for e, s, expected in VECTORS if not isinstance(expected, str)]
    assert answered
    typed = []
    for entry, source in answered:
        options = {**entry.get("provider_config", {}), "zz_unknown": 1}
        changes = {
            **{k: {k: v} for k, v in UNVARIED.items()},
            "option": {"provider_config": options},
        }
        for key, change in changes.items():
            if key == "when" and entry["strategy"] == "passthrough":
                continue
            found = _answer({**entry, **change}, source)
            if not isinstance(found, str):
                typed.append((entry, str(source), key))
    assert typed == []


# --- job shapes -----------------------------------------------------------------------------

# fmt: off
_PAIRS = [
    ("hash", "passthrough"), ("hash", "hash"), ("hash", "redact[int]"), ("hash", "redact[str]"),
    ("hash", "truncate"), ("passthrough", "passthrough"),
]
# fmt: on
_CHILDREN = {
    "passthrough": _entry("passthrough"),
    "hash": _entry("hash"),
    "redact[int]": _entry("redact", {"redact_with": 0}),
    "redact[str]": _entry("redact", {"redact_with": "X"}),
    "truncate": _entry("truncate", {"length": 3}),
}


def col(name: str, strategy: str = "passthrough", **keys: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **keys}


def relationship(parent: str, key: str, child: str, column: str) -> dict[str, Any]:
    return {
        "parent": {"table": parent, "columns": [key]},
        "children": [{"table": child, "columns": [column]}],
        "orphan_policy": "preserve",
    }


def _link_job(
    parent: dict[str, Any], child: dict[str, Any], key: pa.DataType
) -> tuple[dict[str, Any], dict[str, pa.Schema]]:
    """The census's two-table job with these key entries."""
    config = linked_config("passthrough>passthrough", Path())
    config["tables"][0]["columns"][0] = {"name": "id", **parent}
    config["tables"][1]["columns"][1] = {"name": "parent_id", **child}
    schemas = {
        "parent": pa.schema({"id": key, "k": STRING}),
        "child": pa.schema({"cid": STRING, "parent_id": key}),
    }
    return config, schemas


@pytest.mark.parametrize("key", [INT, STRING, DATE], ids=str)
@pytest.mark.parametrize("pair", _PAIRS, ids=">".join)
def test_a_measured_link_answers_the_child_from_its_parent(
    pair: tuple[str, str], key: pa.DataType
) -> None:
    config, schemas = _link_job(_CHILDREN[pair[0]], _CHILDREN[pair[1]], key)
    found = mask_output_types(config, schemas)
    expected = STRING if pair[0] == "hash" else key
    assert found[("parent", "id")] == expected
    assert found[("child", "parent_id")] == expected


_JOINT = {"reference": "us_zip5_city_state", "key_by": None}


def _joint(*names: str) -> list[dict[str, Any]]:
    options = {**_JOINT, "columns": list(names)}
    return [col(n, "joint_mask", provider_config=options) for n in names]


def add_table(c: dict, s: dict, name: str, column: str, type_: pa.DataType = STRING) -> None:
    c["tables"].append({"name": name, "columns": [col(column)]})
    s[name] = pa.schema({column: type_})


def widen(s: dict, table: str, *names: str, type_: pa.DataType = STRING) -> None:
    s[table] = pa.schema([*s[table], *[pa.field(n, type_) for n in names]])


def _composite_key(c: dict, s: dict) -> None:
    rel = c["relationships"][0]
    rel["parent"]["columns"].append("k")
    rel["children"][0]["columns"].append("cid")


def _chain(c: dict, s: dict) -> None:
    add_table(c, s, "x", "fk")
    c["relationships"].append(relationship("child", "cid", "x", "fk"))


def second_child(c: dict, s: dict) -> None:
    add_table(c, s, "x", "fk", s["parent"].field("id").type)
    c["relationships"][0]["children"].append({"table": "x", "columns": ["fk"]})


def second_relationship(c: dict, s: dict) -> None:
    add_table(c, s, "x", "fk", s["parent"].field("id").type)
    c["relationships"].append(relationship("parent", "id", "x", "fk"))


def self_reference(c: dict, s: dict) -> None:
    """The first table's first column also parents a new column of the same table."""
    table, column = c["tables"][0]["name"], c["tables"][0]["columns"][0]["name"]
    c["tables"][0]["columns"].append(col("sr"))
    widen(s, table, "sr", type_=s[table].field(column).type)
    c.setdefault("relationships", []).append(relationship(table, column, table, "sr"))


def _third_table(c: dict, s: dict) -> None:
    add_table(c, s, "x", "a")


def _other_orphan_policy(c: dict, s: dict) -> None:
    c["relationships"][0]["orphan_policy"] = "remap"


def gated_parent(c: dict, s: dict) -> None:
    c["tables"][0]["columns"][0]["when"] = "k != ''"


def _gated_child(c: dict, s: dict) -> None:
    c["tables"][1]["columns"][1]["when"] = "cid != ''"


def masked_non_key(c: dict, s: dict) -> None:
    c["tables"][0]["columns"][1] = col("k", "hash")


def joint_in(index: int) -> Any:
    def add(c: dict, s: dict) -> None:
        c["tables"][index]["columns"] += _joint("ja", "jb", "jc")
        widen(s, c["tables"][index]["name"], "ja", "jb", "jc")

    return add


def joint_on_key(index: int, column: int) -> Any:
    """The key column becomes a target of a `joint_mask` group of its own table."""

    def add(c: dict, s: dict) -> None:
        table = c["tables"][index]
        group = _joint(table["columns"][column]["name"], "ja", "jb")
        table["columns"][column] = group[0]
        table["columns"] += group[1:]
        widen(s, table["name"], "ja", "jb")

    return add


def _transform_on(index: int) -> Any:
    def add(c: dict, s: dict) -> None:
        c["tables"][index]["transforms"] = [{"op": "limit", "n": 1}]

    return add


def _second_mask_table(c: dict, s: dict) -> None:
    del c["relationships"], c["tables"][1]
    add_table(c, s, "x", "a")


def generate_table(c: dict, s: dict) -> None:
    c["tables"].append({"name": "g", "row_count": 1, "generate_columns": []})


def _self_reference_alone(c: dict, s: dict) -> None:
    del c["relationships"], c["tables"][1]
    self_reference(c, s)


def _pair(parent: dict[str, Any], child: dict[str, Any]) -> Any:
    """The two key columns take a pair the census does not run."""

    def change(c: dict, s: dict) -> None:
        c["tables"][0]["columns"][0] = {"name": "id", **parent}
        c["tables"][1]["columns"][1] = {"name": "parent_id", **child}

    return change


def _no_key_entry(index: int, column: int) -> Any:
    def remove(c: dict, s: dict) -> None:
        del c["tables"][index]["columns"][column]

    return remove


def _no_schema(table: str) -> Any:
    def remove(c: dict, s: dict) -> None:
        del s[table]

    return remove


_PLAIN = _entry("passthrough")

# fmt: off
_OUTSIDE = {
    "composite-key": _composite_key, "chain": _chain, "second-child": second_child,
    "second-relationship": second_relationship, "self-reference": _self_reference_alone,
    "third-table": _third_table, "orphan-policy": _other_orphan_policy,
    "gated-parent": gated_parent, "gated-child": _gated_child, "masked-non-key": masked_non_key,
    "joint-mask-parent-table": joint_in(0), "joint-mask-child-table": joint_in(1),
    "joint-mask-parent-key": joint_on_key(0, 0), "joint-mask-child-key": joint_on_key(1, 1),
    "transform-parent": _transform_on(0), "transform-child": _transform_on(1),
    "second-mask-table": _second_mask_table, "generate-table": generate_table,
    "passthrough>hash": _pair(_PLAIN, _CHILDREN["hash"]),
    "passthrough>redact[int]": _pair(_PLAIN, _CHILDREN["redact[int]"]),
    "passthrough>truncate": _pair(_PLAIN, _CHILDREN["truncate"]),
    "passthrough>redact[str]": _pair(_PLAIN, _CHILDREN["redact[str]"]),
    "passthrough>redact[bool]": _pair(_PLAIN, _entry("redact", {"redact_with": True})),
    "hash>redact[float]": _pair(_CHILDREN["hash"], _entry("redact", {"redact_with": 1.5})),
}
# fmt: on


@pytest.mark.parametrize("change", _OUTSIDE.values(), ids=_OUTSIDE.keys())
def test_only_the_two_measured_job_shapes_are_answered(change: Any) -> None:
    config, schemas = _link_job(_entry("passthrough"), _entry("passthrough"), INT)
    change(config, schemas)
    answers = mask_output_types(config, schemas)
    assert answers
    assert [k for k, a in answers.items() if not isinstance(a, Undeclared)] == []


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_no_schema("parent"), "no source schema for a table of the job"),
        (_no_schema("child"), "no source schema for a table of the job"),
        (_no_key_entry(0, 0), "a key column of the link is not configured: not measured"),
        (_no_key_entry(1, 1), "a key column of the link is not configured: not measured"),
    ],
    ids=["no-parent-schema", "no-child-schema", "no-parent-key", "no-child-key"],
)
def test_a_missing_schema_or_key_entry_is_undeclared(change: Any, reason: str) -> None:
    config, schemas = _link_job(_PLAIN, _PLAIN, INT)
    change(config, schemas)
    answers = mask_output_types(config, schemas)
    assert answers
    assert set(answers.values()) == {Undeclared(reason)}


def test_a_one_table_job_without_its_schema_is_undeclared() -> None:
    config = {"tables": [{"name": "t", "columns": [col("c")]}]}
    assert mask_output_types(config, {}) == {
        ("t", "c"): Undeclared("no source schema for a table of the job")
    }


def test_the_answer_needs_no_data() -> None:
    tree = ast.parse(Path(_mask.__file__).read_text(encoding="utf-8"))
    named = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            named += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            named += [f"{node.module}.{a.name}" for a in node.names]
    banned = ("pandas", "decoy_engine.execution", "decoy_engine.generation")
    assert [n for n in named if any(n == b or n.startswith(f"{b}.") for b in banned)] == []
    assert list(inspect.signature(mask_output_types).parameters) == ["config", "source_schemas"]
    assert len(set(MEASURED_SOURCE_TYPES)) == 20


@pytest.mark.parametrize("source", MEASURED_SOURCE_TYPES, ids=str)
def test_an_answered_group_key_is_pinned_by_the_chunked_schema_rule(source: pa.DataType) -> None:
    variants = {
        "bare": {},
        "gated": {"when": "o > 1"},
        "unvaried": {"vault": True},
        "unknown": {"provider_config": {"group_by": ["k"], "zz_unknown": 1}},
    }
    columns = [{"name": n, **_GROUP, **change} for n, change in variants.items()]
    answers = dict(zip(variants, _ask(columns, source), strict=True))
    answered = {n for n, a in answers.items() if not isinstance(a, Undeclared)}
    pinned = group_key_pinned_columns({c["name"]: c for c in columns})
    assert "bare" in answered
    assert answered <= pinned
    assert "gated" not in answered | pinned


@pytest.mark.parametrize("contract", [_INTEGER, _DATED], ids=["integer", "date"])
def test_a_declared_passthrough_without_an_output_format_is_undeclared(
    contract: dict[str, Any],
) -> None:
    reason = "the directly called chunked entry publishes the uncast type"
    assert _answer(_entry("passthrough", **contract)) == reason
    assert _answer(_entry("passthrough", **_INTEGER, **_ZERO_PAD)) == STRING


# --- no caller ------------------------------------------------------------------------------

_PACKAGE = "decoy_engine.plan._output_type"


def _named(tree: ast.Module, module: str) -> list[tuple[int, str]]:
    """(line, dotted name) for every import and string constant of one module."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, a.name) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parents = module.split(".")[: -node.level]
                base = ".".join([*parents, *([base] if base else [])])
            found += [(node.lineno, f"{base}.{a.name}") for a in node.names]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append((node.lineno, node.value))
    return found


def test_nothing_outside_the_sub_package_names_the_declaration() -> None:
    root = Path(decoy_engine.__file__).parent
    hits = []
    for path in root.rglob("*.py"):
        relative = path.relative_to(root.parent).with_suffix("")
        module = ".".join(relative.parts)
        if module.startswith(f"{_PACKAGE}."):
            continue
        for line, name in _named(ast.parse(path.read_text(encoding="utf-8")), module):
            # A relative or bare string counts in plan/: `import_module` and `__import__` take both.
            relative_name = module.startswith("decoy_engine.plan.") and (
                name.lstrip(".") == "_output_type" or name.lstrip(".").startswith("_output_type.")
            )
            dotted = "plan._output_type" in name or "plan/_output_type" in name
            if dotted or relative_name:
                hits.append(f"{module}:{line}")
    assert hits == []
