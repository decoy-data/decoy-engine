"""Per-chunk type guard for a draw under `when:` on the chunked route (C8-iii-d-2, MASK-VALUE-KEYED S2).

A position-keyed draw under `when:` runs chunked only when its TARGET and every predicate REFERENCE
is a chunk-stable text type (`string` or `large_string`). A value-keyed rule (a categorical, or a
faker outside a composite group) draws the same fake for a value whatever chunk holds it, so its
target may be any type, but its predicate is still evaluated per chunk: the native leg converts each
reference to pandas, so a numeric reference can widen (int64 -> float64 around a null) and select
different rows than the whole frame, which no key can repair. Its references are therefore held to
the same text rule.
The config-time veto cannot see Arrow types; this guard runs where schemas exist.

Input batches are inferred independently, so a stream can start `string` and later supply a
numeric target or reference. The guard therefore checks the FIRST chunk (eagerly, in the shared
`_oracle_preflight`) AND every later chunk, before that chunk is masked. A later `null`-typed
chunk (an all-null batch the reader could not type) carries no widening hazard and is accepted.
Both chunked entry points run through `_oracle_preflight`, so installing it there covers the
native-dispatch route and the direct `run_mask_pipeline_chunked` oracle loop alike.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._arrow_types import is_text_or_null
from decoy_engine.plan._errors import PlanCompileError

CAT_WHEN_CODE = reasons.plan.CHUNKED_CATEGORICAL_NONDETERMINISTIC_WHEN_NOT_SUPPORTED
FAKER_WHEN_CODE = reasons.plan.CHUNKED_FAKER_NONDETERMINISTIC_WHEN_NOT_SUPPORTED


def closed_grammar_when(when: str) -> bool:
    """True when `when` parses in the closed predicate grammar (so its references are namable)."""
    from decoy_engine.errors import ValidationError
    from decoy_engine.expressions._when_parser import parse_when

    try:
        parse_when(when)
    except ValidationError:
        return False
    return True


@dataclass(frozen=True)
class _PositionalWhenColumn:
    column: str
    code: str
    # The target plus every predicate reference; each must stay text/`null` per chunk.
    names: tuple[str, ...]


@dataclass(frozen=True)
class WhenViolation:
    """A guarded column with a target or reference that is not text or `null`."""

    column: str
    refusal_code: str
    name: str
    typ: pa.DataType


@dataclass(frozen=True)
class PositionalWhenGuard:
    """The positional+`when:` columns of one table and the per-chunk text-type check."""

    columns: tuple[_PositionalWhenColumn, ...]

    def violation(self, schema: pa.Schema, *, column: str | None = None) -> WhenViolation | None:
        """The first guarded column whose target or reference is not text or `null` in `schema`,
        or None. `column` limits the look to that one column. `null` is an all-null chunk the
        reader could not type, which is safe.

        The one reference rule: the chunked entry points raise it, and the auto-chunk planner
        drops a column it flags, so planning and running cannot disagree."""
        for col in self.columns:
            if column is not None and col.column != column:
                continue
            for name in col.names:
                if name not in schema.names:
                    continue
                typ = schema.field(name).type
                if not is_text_or_null(typ):
                    return WhenViolation(col.column, col.code, name, typ)
        return None

    def check_schema(self, schema: pa.Schema, *, table: str, chunk_index: int = 0) -> None:
        """Raise the strategy's code when `violation` finds a guarded name that is not text or
        `null` in this chunk."""
        col = self.violation(schema)
        if col is None:
            return
        name, typ = col.name, col.typ
        raise PlanCompileError(
            code=col.refusal_code,
            path=f"tables.{table}.columns",
            message=(
                f"column {col.column!r} runs a position-keyed draw under a 'when:' "
                f"predicate, which the chunked route runs only when its target and every "
                f"referenced column is a string; chunk {chunk_index} has {name!r} typed "
                f"{typ}, whose per-chunk widening could select different rows than the "
                "whole frame."
            ),
        )

    def wrap(self, rest: Iterator[pa.Table], *, table: str) -> Iterator[pa.Table]:
        """`rest`, unchanged, raising the strategy's code at the first later chunk that drifts
        a target or reference off text (`string` or `large_string`) or `null`, before that chunk is yielded."""
        for i, chunk in enumerate(rest, start=1):
            self.check_schema(chunk.schema, table=table, chunk_index=i)
            yield chunk


def plan_positional_when_guard(config: dict[str, Any], table: str) -> PositionalWhenGuard | None:
    """The table's positional+`when:` columns and what each must keep as text (`string` or `large_string`), or None when the
    table has no such column. Classification is config-only (the same stage-A verdicts the route
    reads), so a non-positional or config-incomplete column is never guarded here."""
    from decoy_engine.contracts.value_keyed import composite_member_names, resolve_deterministic
    from decoy_engine.execution.native._categorical_positional import positional_config_of_entry
    from decoy_engine.execution.native._faker_positional_admission import (
        positional_faker_config_of_entry,
    )
    from decoy_engine.expressions._when_parser import parse_when, when_column_refs

    table_cfg = next(
        (t for t in config.get("tables") or () if isinstance(t, dict) and t.get("name") == table),
        None,
    )
    if table_cfg is None:
        return None
    guarded: list[_PositionalWhenColumn] = []
    composite = composite_member_names(table_cfg.get("columns") or ())
    for entry in table_cfg.get("columns") or ():
        if not isinstance(entry, dict):
            continue
        keyed = False
        when = entry.get("when")
        if not isinstance(when, str) or not when.strip() or not closed_grammar_when(when):
            continue
        if positional_config_of_entry(entry) is not None:
            code = CAT_WHEN_CODE
        elif positional_faker_config_of_entry(entry) is not None:
            code = FAKER_WHEN_CODE
        elif entry.get("strategy") in ("categorical", "faker") and (
            resolve_deterministic(entry, composite) or entry.get("allow_collisions")
        ):
            # Value-keyed: only the predicate's references are held to text, not the target.
            keyed = True
            code = CAT_WHEN_CODE if entry.get("strategy") == "categorical" else FAKER_WHEN_CODE
        else:
            continue
        column = str(entry.get("name", "?"))
        refs = when_column_refs(parse_when(when))
        names = (
            tuple(r.column for r in refs)
            if keyed
            else (column, *(r.column for r in refs if r.column != column))
        )
        guarded.append(_PositionalWhenColumn(column, code, names))
    return PositionalWhenGuard(tuple(guarded)) if guarded else None


__all__ = [
    "CAT_WHEN_CODE",
    "FAKER_WHEN_CODE",
    "PositionalWhenGuard",
    "WhenViolation",
    "closed_grammar_when",
    "plan_positional_when_guard",
]
