"""Semantic eligibility for the unified generation core.

This module answers one question per column: can its generator produce the re-baselined
deterministic output under persistent per-batch state? The answer is a pure function of the
plan's configuration and the custom-provider registry. It never reads the byte budget, the sink,
or the host, so the VALUES a column produces cannot depend on the execution environment. How the
values are materialized (streamed to a bounded sink or accumulated in memory) is decided
elsewhere, from the same eligible set (`_streamed.py`).

Eligibility is whole-plan: one ineligible column sends the whole plan to the legacy whole-table
path, so every column lands in exactly one path regardless of host.

The eligible families are the prefix-stable ones: a stateful generator that draws `size=batch`
repeatedly reproduces one `size=n` draw (the Mersenne Twister and PCG64 streams advance
identically), which is the property CPython's `random.Random.choices` and NumPy's
`Generator.random`/`integers` document for sequential draws from one generator.

Declared Arrow types are fixed here from the configuration, so a batch is cast to a schema that
exists before any value is drawn. That removes value-dependent inference (an all-null column or a
zero-row table used to infer `null`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.config import (
    categorical_arrow_type,
    generate_columns_of,
    is_self_reference,
    per_parent_bounds,
)
from decoy_engine.generation import stream as gen_stream
from decoy_engine.generation._numeric_typing import numeric_plan
from decoy_engine.generation.kinds import (
    constant_arrow_type,
    output_arrow_type,
    parametric_arrow_type,
)
from decoy_engine.generation.relational import inherit_edges
from decoy_engine.generation.stream._provider import stream_decline

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from faker import Faker

    from decoy_engine.generation.kinds import LookupList
    from decoy_engine.generation.statistical import StatisticalSpec

_RENAMED = {"inherit_from_own_table": "inherit_self", "provider_composite_group": "provider_group"}
_DECLINED_KINDS = frozenset(
    {"derived", "formula", "grouped_series", "derived_aggregate", "group_key"}
)


def decline_code(reason: str) -> str:
    """The registered `route` code for one fixed decline identifier."""
    head, _, tail = reason.partition(":")
    if head == "family_declined":
        name = tail if tail in _DECLINED_KINDS else "unknown_kind"
    elif head == "provider_draw_path_declined":
        name = "provider_batch"
    else:
        name = _RENAMED.get(head, head)
    code = f"gen_legacy_{name}"
    if ("route", code) not in reasons.REASONS:
        raise KeyError(f"unregistered decline {code}")
    return code


def _summary(name: str) -> str:
    return reasons.REASONS[("route", f"gen_legacy_{name}")].summary


# Every generator kind `GenerateColumnConfig.type` allows, with its admission and the reason.
# `tests/unit/generation/test_fr0_admission.py` fails if a kind is added to the config Literal
# without a row here.
ADMISSION_MATRIX: dict[str, tuple[bool, str]] = {
    "sequence": (True, "value is start + step * global row ordinal; prefix-stable"),
    "categorical": (True, "one persistent random.Random stream; homogeneous scalar categories"),
    "faker": (True, "built-in providers only; per-row seeded or one persistent pooled stream"),
    "reference": (True, "without min/max_per_parent repair; parent key set built once"),
    "constant": (True, "no draw; the one configured value; prefix-stable"),
    "distribution": (
        True,
        "one persistent numpy Generator from the dist family; n draws equal batched draws",
    ),
    "lookup": (
        True,
        "one persistent random.Random over the pinned list; same draw as the resident",
    ),
    "provider": (
        True,
        "registry provider; one persistent pooled or keyed draw. The seeded-batch path and a "
        "composite group stay on the whole-table route",
    ),
    "formula": (False, _summary("formula")),
    "statistical": (
        True,
        "column of a pinned snapshot with a cell_format, masked or conditioned on an earlier "
        "admitted column; seeded per absolute row, so a batch equals the same rows of one draw",
    ),
    "derived": (False, _summary("derived")),
    "derived_aggregate": (False, _summary("derived_aggregate")),
    "grouped_series": (False, _summary("grouped_series")),
    "windowed_date": (
        True,
        "CHANGED semantics (FR1): same-table earlier eligible anchor (string ISO / date32 / "
        "naive timestamp); null anchor -> null, invalid anchor -> WindowedDateError",
    ),
    "group_key": (False, _summary("group_key")),
    "inherit": (
        True,
        "copies a column of the parent row its via reference names; the parent rows are kept "
        "as the parent streams, so a batch probes one index",
    ),
}


@dataclass(frozen=True)
class ColumnAdmission:
    table: str
    column: str
    kind: str
    eligible: bool
    reason: str
    arrow_type: pa.DataType | None = None
    # The type of the values the generator draws, before any `output_type` cast. `arrow_type` is
    # what is emitted. They differ only for a column with an `output_type`.
    generated_type: pa.DataType | None = None
    # What one retained cell of a scored (`statistical`) column costs the fidelity sample.
    scored_cell_bytes: int | None = None
    # The registered `route` code of a decline; empty when the column is admitted.
    decline_code: str = ""


@dataclass(frozen=True)
class PlanAdmission:
    columns: tuple[ColumnAdmission, ...]

    @property
    def eligible(self) -> bool:
        return all(c.eligible for c in self.columns)

    @property
    def declines(self) -> tuple[ColumnAdmission, ...]:
        return tuple(c for c in self.columns if not c.eligible)

    @property
    def decline_code(self) -> str | None:
        """The registered `route` code of the first decline, or None when the plan is eligible."""
        first = next(iter(self.declines), None)
        return None if first is None else first.decline_code

    def reason(self) -> str:
        """First decline as `table.column:reason`, or `eligible`."""
        first = next(iter(self.declines), None)
        return "eligible" if first is None else f"{first.table}.{first.column}:{first.reason}"

    def schema(self, table: str) -> pa.Schema:
        return pa.schema(
            [pa.field(c.column, c.arrow_type) for c in self.columns if c.table == table]
        )

    def scored_cell_bytes(self) -> dict[tuple[str, str], int]:
        """The fidelity sample price of each scored column that carries one, by (table, column)."""
        return {
            (c.table, c.column): c.scored_cell_bytes
            for c in self.columns
            if c.scored_cell_bytes is not None
        }

    def generated_types(self, table: str) -> list[pa.DataType | None]:
        """Per column of `table`, the type the generator draws (before any `output_type` cast)."""
        return [c.generated_type for c in self.columns if c.table == table]


def faker_is_built_in(
    faker_type: str,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None,
) -> bool:
    """True when `faker_type` resolves to a reflected built-in (str-coerced) provider.

    A custom provider has no declared schema and no deterministic-output contract, so it stays
    on the legacy path. A probe call would only be diagnostic evidence (a provider can change
    type later, and probing a stateful provider changes its next output), so none is made.
    """
    from decoy_engine.generation.synthesize import _get_default_faker
    from decoy_engine.internal.faker_setup import has_custom_faker_override, resolve_pool_provider

    _, exact_name_available, custom = resolve_pool_provider(
        _get_default_faker(), faker_type, provider_snapshot=provider_snapshot
    )
    if custom or has_custom_faker_override(faker_type, provider_snapshot):
        return False
    if not exact_name_available:
        # Unknown names fall back to `word`; a custom `word` override would then supply the value.
        return not has_custom_faker_override("word", provider_snapshot)
    return True


def faker_column_is_built_in(col: Mapping[str, Any], provider_snapshot: Any) -> bool:
    """The column-level form of `faker_is_built_in`: the `word` default and the type check."""
    faker_type = col.get("faker_type", "word")
    return isinstance(faker_type, str) and faker_is_built_in(faker_type, provider_snapshot)


_WINDOWED_ANCHOR_TYPES = (pa.string(), pa.date32())


def _anchor_type_supported(arrow_type: pa.DataType | None) -> bool:
    if arrow_type is None:
        return False
    return arrow_type in _WINDOWED_ANCHOR_TYPES or (
        pa.types.is_timestamp(arrow_type) and arrow_type.tz is None
    )


def _lookup_value_issue(lookup: LookupList) -> str | None:
    """Why a list's values cannot stream with the resident output, or None when they can.

    The resident draw builds each column from the Python values it drew, so its Arrow type is
    inferred from them. A null or NaN entry changes that type or the key sets a child reads. A
    list that is not one scalar type (an int beyond int64 beside a small one overflows when
    Arrow infers it) has no single declared type. Only lists where the declared type and the
    inferred type are the same for every non-empty draw are admitted.
    """
    kinds: set[str] = set()
    for value in lookup.values:
        if value is None:
            return "lookup_null_entry"
        if isinstance(value, float) and math.isnan(value):
            return "lookup_nan_entry"
        kinds.add(type(value).__name__)
    return (
        None
        if len(kinds) == 1 and kinds <= {"str", "int", "float", "bool"}
        else "lookup_value_type"
    )


def lookup_arrow_type(lookup: LookupList) -> pa.DataType | None:
    """The type the resident draw gives a list's values, or None when it is not one scalar type."""
    try:
        found = pa.array(lookup.values).type
    except (pa.ArrowInvalid, pa.ArrowTypeError, OverflowError):
        return None
    scalar = (
        pa.types.is_string(found)
        or pa.types.is_integer(found)
        or pa.types.is_floating(found)
        or pa.types.is_boolean(found)
    )
    return found if scalar else None


def _reads_statistical(
    tables: Mapping[str, dict[str, Any]], table: str, col: dict[str, Any]
) -> bool:
    """True when the column takes a statistical column as input, through any chain.

    Legacy infers the Arrow type of such a column from its values (an empty or fully masked one
    is `null`), where the stream declares the input's type, so S3a-1 admits a statistical column
    for its own values only. The inputs are a reference's target and a windowed_date's anchor.
    """
    todo, seen = [(table, col)], set()
    while todo:
        tbl, c = todo.pop()
        if c.get("type") == "reference":
            key = (str(c.get("reference_table")), str(c.get("reference_column")))
        elif c.get("type") == "windowed_date":
            key = (tbl, str(gen_stream.sibling_input(c)))
        else:
            continue
        if key in seen:
            continue
        seen.add(key)
        cols = (tables.get(key[0]) or {}).get("generate_columns", [])
        nxt = next((x for x in cols if x["name"] == key[1]), None)
        if nxt is not None and nxt.get("type") == "statistical":
            return True
        if nxt is not None:
            todo.append((key[0], nxt))
    return False


def _statistical_arrow_type(spec: StatisticalSpec) -> pa.DataType | None:
    """The type a stream can declare from the spec alone, or None (an empty value table is null)."""
    from decoy_engine.generation.statistical import cell_format_arrow_type

    found = cell_format_arrow_type(spec)
    return found if found in _STATISTICAL_TYPES else None


_STATISTICAL_TYPES = (
    pa.int64(),
    pa.float64(),
    pa.date32(),
    pa.timestamp("us"),
    pa.string(),
    pa.bool_(),
)


def classify_plan(
    config: dict[str, Any],
    *,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None = None,
    lookup_lists: Mapping[tuple[str, str], LookupList] | None = None,
    numeric: Mapping[tuple[str, str], pa.DataType] | None = None,
    statistical_specs: Mapping[tuple[str, str], StatisticalSpec] | None = None,
) -> PlanAdmission:
    """Classify every generate column of the plan's configuration.

    `lookup_lists` are the pinned lists of the run. They give a `lookup` column the type of its
    values; without one, a CSV file or a code set is text and a Parquet file is declined.
    `numeric` is a saved numeric decision (a pinned plan's); an empty mapping is authoritative,
    and `None` computes it from the config.
    `statistical_specs` are the compiled specs; without them a `statistical` column is declined.
    """
    from decoy_engine.generation._reproducibility import reproducibility_exclusions

    tables = {t["name"]: t for t in (config.get("tables") or []) if generate_columns_of(t)}
    # Only a windowed_date column reads a sibling's reproducibility, so skip the closure otherwise.
    has_windowed = any(
        c.get("type") == "windowed_date" for t in tables.values() for c in t["generate_columns"]
    )
    exclusions = (
        reproducibility_exclusions(config, provider_snapshot=provider_snapshot)
        if has_windowed
        else {}
    )
    if numeric is None:
        numeric = numeric_plan(config, provider_snapshot=provider_snapshot)
    pair_members = {
        (name, member)
        for name, t in tables.items()
        for pair in t.get("unique_together") or []
        for member in pair
    }
    memo: dict[tuple[str, str], ColumnAdmission] = {}
    in_progress: set[tuple[str, str]] = set()

    def decline(table: str, col: dict[str, Any], reason: str) -> ColumnAdmission:
        return ColumnAdmission(
            table,
            col["name"],
            str(col.get("type")),
            False,
            reason,
            decline_code=decline_code(reason),
        )

    def admit(
        table: str,
        col: dict[str, Any],
        arrow_type: pa.DataType,
        scored_cell_bytes: int | None = None,
    ) -> ColumnAdmission:
        # A declared `output_type` is the emitted type; the cast itself runs at the batch boundary.
        return ColumnAdmission(
            table,
            col["name"],
            str(col.get("type")),
            True,
            "eligible",
            output_arrow_type(col) or arrow_type,
            arrow_type,
            scored_cell_bytes,
        )

    def classify_reference(table: str, col: dict[str, Any]) -> ColumnAdmission:
        if any(per_parent_bounds(col)):
            return decline(table, col, "reference_cardinality_repair")
        if col.get("distribution") == "fitted":
            return decline(table, col, "reference_fitted_fanout")
        parent_name = col.get("reference_table")
        parent = tables.get(parent_name) if isinstance(parent_name, str) else None
        parent_col = next(
            (
                c
                for c in (parent or {}).get("generate_columns", [])
                if c["name"] == col.get("reference_column")
            ),
            None,
        )
        if parent is None or parent_col is None or not isinstance(parent_name, str):
            return decline(table, col, "reference_parent_unresolved")
        # A tree over the table's own rows reads rows a batch has not finished, so it runs whole.
        if is_self_reference(table, col):
            return decline(table, col, "reference_to_own_table")
        if _reads_statistical(tables, table, col):
            return decline(table, col, "statistical_dependent")
        parent_adm = classify(parent_name, parent_col)
        if not parent_adm.eligible or parent_adm.arrow_type is None:
            return decline(table, col, "reference_parent_ineligible")
        return admit(table, col, parent_adm.arrow_type)

    def classify_windowed_date(table: str, col: dict[str, Any]) -> ColumnAdmission:
        if _reads_statistical(tables, table, col):
            return decline(table, col, "statistical_dependent")
        # The anchor is a parent row's column, reached by a lookup no batch can do.
        if col.get("anchor_via") is not None:
            return decline(table, col, "windowed_date_anchor_via")
        cols = tables[table]["generate_columns"]
        names = [c["name"] for c in cols]
        anchor_name = gen_stream.sibling_input(col)
        if not isinstance(anchor_name, str) or anchor_name not in names:
            return decline(table, col, "windowed_date_anchor_not_in_table")
        if names.index(anchor_name) >= names.index(col["name"]):
            return decline(table, col, "windowed_date_anchor_not_earlier")
        if (table, anchor_name) in exclusions:
            return decline(table, col, "windowed_date_anchor_not_reproducible")
        anchor_adm = classify(table, cols[names.index(anchor_name)])
        if not anchor_adm.eligible:
            return decline(table, col, "windowed_date_anchor_ineligible")
        if not _anchor_type_supported(anchor_adm.arrow_type):
            return decline(table, col, "windowed_date_anchor_type_unsupported")
        return admit(table, col, pa.string())

    def classify_lookup(table: str, col: dict[str, Any]) -> ColumnAdmission:
        # Admitted only when the streamed output provably equals the resident output. The
        # resident type comes from the emitted rows, so a column that can emit no row value
        # (no rows, or every row nulled) keeps the whole-table route.
        if not int(tables[table].get("row_count") or 0):
            return decline(table, col, "lookup_empty_table")
        if float(col.get("null_probability") or 0.0) >= 1.0:
            return decline(table, col, "lookup_all_null_output")
        found = (lookup_lists or {}).get((table, col["name"]))
        if found is None:
            # CSV cells and code-set values are text; only a Parquet file has typed values.
            if str(col.get("file", "")).lower().endswith(".parquet"):
                return decline(table, col, "lookup_value_type_unknown")
            return admit(table, col, pa.string())
        issue = _lookup_value_issue(found)
        arrow_type = lookup_arrow_type(found)
        if issue is not None or arrow_type is None:
            return decline(table, col, issue or "lookup_value_type")
        return admit(table, col, arrow_type)

    def classify_inherit(table: str, col: dict[str, Any]) -> ColumnAdmission:
        cols = tables[table]["generate_columns"]
        via, source = inherit_edges(table, cols, col)
        parent = tables.get(source.source_table) if source is not None else None
        parent_cols = {c["name"]: c for c in (parent or {}).get("generate_columns", [])}
        if (
            via is None
            or source is None
            or parent is None
            or source.source_column not in parent_cols
            or source.source_key not in parent_cols
        ):
            return decline(table, col, "inherit_parent_unresolved")
        if source.source_table == table:
            return decline(table, col, "inherit_from_own_table")
        names = [c["name"] for c in cols]
        if via.source_column not in names or names.index(via.source_column) >= names.index(
            col["name"]
        ):
            return decline(table, col, "inherit_via_not_earlier")
        value = classify(source.source_table, parent_cols[source.source_column])
        key = classify(source.source_table, parent_cols[source.source_key])
        if not (value.eligible and key.eligible) or value.arrow_type is None:
            return decline(table, col, "inherit_parent_ineligible")
        return admit(table, col, value.arrow_type)

    def classify_statistical(table: str, col: dict[str, Any]) -> ColumnAdmission:
        if statistical_specs is None:
            return decline(table, col, "statistical_spec_unknown")
        spec = statistical_specs.get((table, col["name"]))
        if spec is None or not spec.snapshot_digest:
            return decline(table, col, "statistical_spec_unpinned")
        if spec.cell_format is None:
            return decline(table, col, "statistical_type_inferred")
        arrow_type = _statistical_arrow_type(spec)
        if arrow_type is None:
            return decline(table, col, "statistical_untyped")
        if spec.condition_on is not None:
            # The parent is read from the batch's earlier columns, so it must be one of them.
            names = [c["name"] for c in tables[table]["generate_columns"]]
            parent = spec.condition_on
            if (
                gen_stream.sibling_input(col) != parent
                or parent not in names
                or names.index(parent) >= names.index(col["name"])
            ):
                return decline(table, col, "statistical_condition_not_earlier")
            parent_col = tables[table]["generate_columns"][names.index(parent)]
            if not classify(table, parent_col).eligible:
                return decline(table, col, "statistical_condition_ineligible")
        # Lazy: the gate pulls in pandas and the quality package.
        from decoy_engine.generation._fidelity_gate import fidelity_cell_bytes

        return admit(table, col, arrow_type, fidelity_cell_bytes(spec))

    def classify(table: str, col: dict[str, Any]) -> ColumnAdmission:
        key = (table, col["name"])
        if key in memo:
            return memo[key]
        if key in in_progress:
            return decline(table, col, "reference_cycle")
        in_progress.add(key)
        kind = col.get("type")
        if col.get("determinism") == "fresh":
            result = decline(table, col, "determinism_fresh")
        elif col.get("unique") is True and kind != "sequence":
            # A sequence is distinct by construction, so it stays on the streamed core.
            result = decline(table, col, "unique")
        elif (table, col["name"]) in pair_members:
            result = decline(table, col, "unique_pair")
        elif not ADMISSION_MATRIX.get(str(kind), (False, ""))[0]:
            result = decline(table, col, f"family_declined:{kind}")
        elif kind == "sequence":
            result = admit(table, col, numeric.get((table, col["name"])) or pa.string())
        elif kind == "categorical" and col.get("condition_on") is not None:
            # Reads a sibling row by row, and the batch core has no sibling-input seam yet.
            result = decline(table, col, "categorical_condition_on")
        elif kind == "categorical":
            arrow_type, reason = categorical_arrow_type(col)
            result = admit(table, col, arrow_type) if arrow_type else decline(table, col, reason)
        elif kind == "constant":
            result = admit(table, col, constant_arrow_type(col))
        elif kind == "distribution":
            result = admit(table, col, parametric_arrow_type(col))
        elif kind == "windowed_date":
            result = classify_windowed_date(table, col)
        elif kind == "statistical":
            result = classify_statistical(table, col)
        elif kind == "lookup":
            result = classify_lookup(table, col)
        elif kind == "inherit":
            result = classify_inherit(table, col)
        elif kind == "provider":
            why = stream_decline(col)
            result = decline(table, col, why) if why else admit(table, col, pa.string())
        elif kind == "faker":
            if faker_column_is_built_in(col, provider_snapshot):
                result = admit(table, col, numeric.get((table, col["name"])) or pa.string())
            else:
                result = decline(table, col, "faker_custom_or_unresolved_provider")
        else:
            result = classify_reference(table, col)
        in_progress.discard(key)
        memo[key] = result
        return result

    columns: list[ColumnAdmission] = []
    for name, table in tables.items():
        seen: set[str] = set()
        for col in table["generate_columns"]:
            adm = classify(name, col)
            if col["name"] in seen:
                adm = decline(name, col, "duplicate_column_name")
            seen.add(col["name"])
            columns.append(adm)
    return PlanAdmission(tuple(columns))


def admitted_types(
    config: dict[str, Any],
    *,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None = None,
    lookup_lists: Mapping[tuple[str, str], LookupList] | None = None,
    numeric: Mapping[tuple[str, str], pa.DataType] | None = None,
    statistical_specs: Mapping[tuple[str, str], StatisticalSpec] | None = None,
) -> dict[str, dict[str, pa.DataType]]:
    """Each table's admitted columns with their declared Arrow type.

    The whole-table routes read this so a column has the type the stream gives it, whatever
    values were drawn. A declined column is absent, and keeps Arrow's inference.
    """
    plan = classify_plan(
        config,
        provider_snapshot=provider_snapshot,
        lookup_lists=lookup_lists,
        numeric=numeric,
        statistical_specs=statistical_specs,
    )
    types: dict[str, dict[str, pa.DataType]] = {}
    for c in plan.columns:
        if c.eligible and c.arrow_type is not None:
            types.setdefault(c.table, {})[c.column] = c.arrow_type
    return types


__all__ = [
    "ADMISSION_MATRIX",
    "ColumnAdmission",
    "PlanAdmission",
    "admitted_types",
    "classify_plan",
    "faker_column_is_built_in",
    "faker_is_built_in",
]
