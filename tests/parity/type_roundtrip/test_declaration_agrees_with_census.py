"""The declared output type against every row of the committed census, and one step away from each
census job. No cell is run: the two committed files hold what runs publish."""

from __future__ import annotations

import collections
import copy
import functools
import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine.plan._output_type._mask import (
    MEASURED_SOURCE_TYPES,
    Undeclared,
    mask_output_types,
)
from tests.parity.type_roundtrip import _census as census
from tests.parity.type_roundtrip._cells import _source_types
from tests.parity.type_roundtrip._census_groups import LAYOUT_GROUPS, groups
from tests.parity.type_roundtrip.test_output_type_census import BASELINE, UNIFORM, WITH_COMPANION
from tests.unit.plan.test_mask_output_type import (
    UNVARIED,
    add_table,
    gated_parent,
    generate_table,
    joint_in,
    joint_on_key,
    masked_non_key,
    relationship,
    second_child,
    second_relationship,
    self_reference,
)

GROUPS = groups()
SOURCES = {name: array.type for name, array in _source_types().items()}
SOURCES |= {
    "int64": pa.int64(),
    "string": pa.string(),
    "date32": pa.date32(),
    "text40": pa.string(),
}
SINGLE = ("matrix", "variant", "gated", "provider")
UNMEASURED_TYPES = (
    pa.int16(), pa.uint8(), pa.time32("s"), pa.decimal128(5, 1), pa.timestamp("us", tz="UTC"),
    pa.timestamp("s"), pa.large_binary(), pa.list_(pa.string()),
    pa.dictionary(pa.int8(), pa.string()), pa.float16(),
)  # fmt: skip

# Counted on the token set taken without the native companion.
# (rows, rows answered, with values: agree, refused, disagree)
# fmt: off
WITH_VALUES = {
    "without companion": {
        "matrix": (1302, 462, 914, 10, 0), "variant": (252, 210, 400, 20, 0),
        "gated": (420, 42, 84, 0, 0), "provider": (144, 8, 16, 0, 0),
        "declared": (24, 9, 18, 0, 0), "linked": (168, 72, 124, 20, 0),
        "joint_mask": (12, 0, 0, 0, 0), "transform": (126, 0, 0, 0, 0),
        "several": (90, 45, 90, 0, 0),
        "allnull-chunk": (651, 231, 678, 15, 0), "norows-chunk": (651, 231, 693, 0, 0),
    },
}
# The all-null and zero-row cells of answered rows: (conform, drift, refused).
DEGENERATE = {
    "without companion": {
        "matrix": (685, 229, 10), "variant": (316, 84, 20), "gated": (84, 0, 0),
        "provider": (16, 0, 0), "declared": (12, 6, 0), "linked": (4, 120, 20),
        "joint_mask": (0, 0, 0), "transform": (0, 0, 0),
        "several": (50, 40, 0),
    },
}
# The companion moves only all-null and zero-row types, and no count.
WITH_VALUES["with companion"] = WITH_VALUES["without companion"]
DEGENERATE["with companion"] = DEGENERATE["without companion"]
# fmt: on


# Between the masked types of a token; " m=" everywhere else.
_HEAD_SEPARATOR = {"linked": ">", "several": "/"}


def _inputs(group: str, label: str, source: pa.DataType) -> tuple[Any, ...]:
    """(config, source schemas, the masked columns the census token names, in token order)."""
    text, int64 = pa.string(), pa.int64()
    if group == "linked":
        schemas = {
            "parent": pa.schema({"id": source, "k": text}),
            "child": pa.schema({"cid": text, "parent_id": source}),
        }
        keys = [("parent", "id"), ("child", "parent_id")]
        return census.linked_config(label, Path()), schemas, keys
    table: dict[str, Any] = {"name": "t", "columns": GROUPS[group].columns(label)}
    masked = ["c"]
    if group in SINGLE or group in LAYOUT_GROUPS:
        fields = {"c": source, "k": text, "o": int64, "d": pa.date32()}
    elif group == "declared":
        fields = {"c": source, "o": int64}
    elif group == "joint_mask":
        fields = {"c": text, "zip": source, "city": source, "state": source}
        masked = ["zip", "city", "state", "c"]
    elif group == "several":
        masked = [column["name"] for column in table["columns"][:-1]]
        fields = {name: source for name in masked} | {"o": int64}
    else:
        operation = label.split("+")[0]
        table["transforms"] = [census.TRANSFORMS[operation]]
        fields = {"c": source, "k": text, "o": int64}
        masked = ["c", "m"] if operation == "derive" else ["c"]
    return {"tables": [table]}, {"t": pa.schema(fields)}, [("t", name) for name in masked]


def _token(group: str, label: str, source: pa.DataType) -> str | None:
    """The census token the declaration predicts, or None where any masked column is undeclared."""
    config, schemas, keys = _inputs(group, label, source)
    answers = mask_output_types(config, schemas)
    found = [answers[key] for key in keys]
    if any(isinstance(a, Undeclared) for a in found):
        return None
    return _HEAD_SEPARATOR.get(group, " m=").join(str(a) for a in found)


def _tokens(group: str, reason: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in reason.split("; ")[: len(GROUPS[group].shapes)])


def _valued(group: str) -> tuple[str, ...]:
    """The shapes whose column holds values; in a layout group every shape does."""
    return GROUPS[group].shapes if group in LAYOUT_GROUPS else ("nonull", "null")


def _degenerate(group: str) -> tuple[str, ...]:
    return () if group in LAYOUT_GROUPS else ("allnull", "empty")


@functools.cache
def _rows(token_set: str) -> dict[tuple[str, str, str], dict[str, dict[str, str]]]:
    """{(group, label, source): {route: {shape: token}}} for one of the two token sets."""
    rows = json.loads(UNIFORM.read_text(encoding="utf-8"))
    for key, listed in json.loads(BASELINE.read_text(encoding="utf-8"))["entries"].items():
        first, _, companion = listed["reason"].partition(WITH_COMPANION)
        rows[key] = companion if token_set == "with companion" and companion else first
    jobs: dict[tuple[str, str, str], dict[str, dict[str, str]]] = collections.defaultdict(dict)
    for key, value in rows.items():
        group, label, source, route = key.split("|")
        # A row with one token for every shape has no "; ".
        tokens = (
            _tokens(group, value) if "; " in value else dict.fromkeys(GROUPS[group].shapes, value)
        )
        jobs[group, label, source][route] = tokens
    return dict(jobs)


def _token_sets() -> list[str]:
    listed = BASELINE.read_text(encoding="utf-8")
    return ["without companion", *(["with companion"] if WITH_COMPANION in listed else [])]


def _published(token: str) -> str | None:
    """The masked types a cell published, without the lane's full-frame mark and the other
    columns; None for a refusal."""
    if token.startswith(("refused:", "error:")):
        return None
    return token.removesuffix(census.FULL_FRAME_MARK).partition(" + ")[0]


def _by_column(group: str, token: str, keys: list[tuple[str, str]]) -> dict[tuple[str, str], str]:
    """Every column's published type, from one token and the masked columns it names first."""
    head, _, rest = token.removesuffix(census.FULL_FRAME_MARK).partition(" + ")
    split = {"joint_mask": "/| c="}.get(group, _HEAD_SEPARATOR.get(group, " m="))
    found = dict(zip(keys, re.split(split, head), strict=True))
    for part in rest.split(" & ") if rest else []:
        name, type_ = part.split("=", 1)
        table, _, column = name.rpartition(".")
        found[table or "t", column] = type_
    return found


def _tally(
    token_set: str, shapes: Callable[[str], tuple[str, ...]]
) -> dict[str, collections.Counter[str]]:
    tally = {group: collections.Counter() for group in GROUPS}
    for (group, label, source), routes in _rows(token_set).items():
        declared = _token(group, label, SOURCES[source])
        count = tally[group]
        count["jobs"] += 1
        count["rows"] += len(routes)
        if declared is None:
            continue
        count["answered jobs"] += 1
        count["answered"] += len(routes)
        for tokens in routes.values():
            for shape in shapes(group):
                found = _published(tokens[shape])
                count[
                    "refused" if found is None else "agree" if found == declared else "differ"
                ] += 1
    return tally


def test_no_cell_with_values_differs_from_its_declared_type() -> None:
    for token_set in _token_sets():
        tally = _tally(token_set, _valued)
        counted = {
            group: tuple(c[k] for k in ("rows", "answered", "agree", "refused", "differ"))
            for group, c in tally.items()
        }
        assert counted == WITH_VALUES[token_set]
        total = sum(tally.values(), collections.Counter())
        assert (total["jobs"], total["answered jobs"], total["rows"]) == (2487, 859, 3840)


def test_the_drift_cells_are_the_counted_ones() -> None:
    for token_set in _token_sets():
        counted = {
            group: (c["agree"], c["differ"], c["refused"])
            for group, c in _tally(token_set, _degenerate).items()
            if group not in LAYOUT_GROUPS
        }
        assert counted == DEGENERATE[token_set]


def test_an_answered_input_is_published_by_two_agreeing_routes() -> None:
    short = []
    for token_set in _token_sets():
        for (group, label, source), routes in _rows(token_set).items():
            # A layout group runs one route; its jobs are the matrix group's.
            if group in LAYOUT_GROUPS or _token(group, label, SOURCES[source]) is None:
                continue
            publishing, types = set(), set()
            for route, tokens in routes.items():
                for shape in ("nonull", "null"):
                    if (found := _published(tokens[shape])) is not None:
                        # A lane run that fell to full-frame is a full-frame run.
                        full = tokens[shape].endswith(census.FULL_FRAME_MARK)
                        publishing.add("full" if full else route)
                        types.add(found)
            if len(publishing) < 2 or len(types) != 1:
                short.append((group, label, source, sorted(publishing), sorted(types)))
    assert short == []


def test_no_answered_column_differs_from_its_published_type() -> None:
    compared, differ = 0, []
    for token_set in _token_sets():
        for (group, label, source), routes in _rows(token_set).items():
            config, schemas, keys = _inputs(group, label, SOURCES[source])
            answers = mask_output_types(config, schemas)
            for route, tokens in routes.items():
                for shape in _valued(group):
                    if _published(tokens[shape]) is None:
                        continue
                    for key, found in _by_column(group, tokens[shape], keys).items():
                        if isinstance(declared := answers.get(key), pa.DataType):
                            compared += 1
                            if found != str(declared):
                                differ.append((group, label, source, route, shape, key, found))
    assert differ == []
    assert compared == 15910 * len(_token_sets())


# --- one step away from the census -----------------------------------------------------------


def _plain_entry(column: dict[str, Any]) -> str:
    return json.dumps({k: v for k, v in column.items() if k != "name"}, sort_keys=True)


def test_no_answer_outside_the_census() -> None:
    # A single-column entry counts as run for every type any single-column group gives it.
    ran = {
        (_plain_entry(grp.columns(label)[0]), str(SOURCES[source]))
        for name, grp in GROUPS.items()
        if name in SINGLE
        for label in grp.labels
        for source in grp.sources
    }
    asked, answered, outside = 0, 0, []
    for name, grp in GROUPS.items():
        # These jobs put single-column entries side by side; the entries are asked above.
        if name == "several" or name in LAYOUT_GROUPS:
            continue
        for label in grp.labels:
            own = {str(SOURCES[source]) for source in grp.sources}
            entry = _plain_entry(grp.columns(label)[0])
            for source in (*MEASURED_SOURCE_TYPES, *UNMEASURED_TYPES):
                asked += 1
                if _token(name, label, source) is None:
                    continue
                answered += 1
                if str(source) not in own and not (name in SINGLE and (entry, str(source)) in ran):
                    outside.append((name, label, str(source)))
    assert (asked, answered, outside) == (3840, 383, [])

    changes = {key: {key: value} for key, value in UNVARIED.items()}
    changes["unknown option"] = {}
    asked, typed = 0, []
    for name, label, source in _rows("without companion"):
        if name not in ("matrix", "variant", "provider", "linked"):
            continue
        if _token(name, label, SOURCES[source]) is None:
            continue
        config, schemas, keys = _inputs(name, label, SOURCES[source])
        for index, key in enumerate(keys):
            for changed, change in changes.items():
                # On a linked job the unknown option is not asked.
                if name == "linked" and changed == "unknown option":
                    continue
                other = copy.deepcopy(config)
                table = other["tables"][index]
                column = table["columns"][0 if index == 0 else 1]
                column.update(change)
                if changed == "unknown option":
                    column.setdefault("provider_config", {})["zz_unknown"] = 1
                asked += 1
                answers = mask_output_types(other, schemas)
                gated_copy = changed == "when" and column["strategy"] == "passthrough"
                if isinstance(answers[key], pa.DataType) and not (gated_copy and name != "linked"):
                    typed.append((name, label, source, key, changed))
    assert (asked, typed) == (5228, [])


def _additions(config: dict[str, Any], schemas: dict[str, pa.Schema]) -> Iterator[tuple[Any, ...]]:
    """(name, config, schemas) for each one-element addition that fits the job."""
    first = config["tables"][0]
    table, column = first["name"], first["columns"][0]["name"]
    key_type = schemas[table].field(column).type

    def transformed_table(c: dict, s: dict) -> None:
        add_table(c, s, "x", "a")
        c["tables"][-1]["transforms"] = [census.TRANSFORMS["limit"]]

    def third_table(c: dict, s: dict) -> None:
        add_table(c, s, "x", "fk", key_type)
        c["relationships"] = [relationship(table, column, "x", "fk")]
        add_table(c, s, "y", "a")

    additions = {
        "another mask table": lambda c, s: add_table(c, s, "x", "a"),
        "a transform on another table": transformed_table,
        "a generate table": generate_table,
        "a joint_mask group on the first table": joint_in(0),
        "a self-reference": self_reference,
    }
    if config.get("relationships"):
        additions |= {
            "a joint_mask group on the child table": joint_in(1),
            "a second child": second_child,
            "a second relationship": second_relationship,
            "a gate on the parent key": gated_parent,
            "a masked non-key column": masked_non_key,
            "the child key is a joint_mask target": joint_on_key(1, 1),
            "the parent key is a joint_mask target of a sibling": joint_on_key(0, 0),
        }
    else:
        additions["a relationship and a third table"] = third_table
    for name, add in additions.items():
        changed, widened = copy.deepcopy(config), dict(schemas)
        add(changed, widened)
        yield name, changed, widened


def test_one_added_element_leaves_no_column_answered() -> None:
    jobs, columns, answered = 0, 0, []
    for name, label, source in _rows("without companion"):
        if name in LAYOUT_GROUPS:
            continue
        config, schemas, _ = _inputs(name, label, SOURCES[source])
        for added, changed, widened in _additions(config, schemas):
            found = mask_output_types(changed, widened)
            jobs += 1
            columns += len(found)
            if any(isinstance(a, pa.DataType) for a in found.values()):
                answered.append((added, name, label, source))
    assert (len(answered), answered[:5]) == (0, [])
    assert (jobs, columns) == (7362, 38784)
