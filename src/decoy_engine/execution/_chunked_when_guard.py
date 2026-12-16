"""Per-chunk type guard for a positional draw under `when:` on the chunked route (C8-iii-d-2).

A seeded categorical or non-deterministic REUSE faker under `when:` runs chunked only when its
TARGET and every predicate REFERENCE is a chunk-stable text type (`string` or `large_string`).
The native leg converts and
evaluates each predicate reference per chunk, so a numeric reference can widen (int64 -> float64
around a null) and select different rows than the whole frame, which no position key can repair.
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
import pyarrow.compute as pc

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


# An integer converts to float64 without loss up to 2**53. A chunk whose predicate reference holds a
# null is converted to float64 and one without stays integer, so a value past this bound compares
# differently by chunk split.
_EXACT_FLOAT_INT = 2**53


@dataclass(frozen=True)
class _KeyedWhenColumn:
    """A value-keyed `when:` column: each integer reference must widen without loss in every chunk."""

    column: str
    code: str
    # Predicate reference -> the integer literals it is compared with.
    int_literals: tuple[tuple[str, tuple[int, ...]], ...]


def _beyond_exact_float(value: int) -> bool:
    return abs(value) > _EXACT_FLOAT_INT


@dataclass(frozen=True)
class PositionalWhenGuard:
    """The `when:` columns of one table that need a chunk-stable predicate, checked per chunk.

    A position-keyed column needs text references. A value-keyed column (`keyed`) reads any
    reference type but an integer one must stay exact when pandas widens it to float64.
    """

    columns: tuple[_PositionalWhenColumn, ...]
    keyed: tuple[_KeyedWhenColumn, ...] = ()

    def check_chunk(self, chunk: pa.Table, *, table: str, chunk_index: int = 0) -> None:
        """`check_schema`, plus the integer-range check of the value-keyed columns."""
        self.check_schema(chunk.schema, table=table, chunk_index=chunk_index)
        for col in self.keyed:
            for name, literals in col.int_literals:
                if name not in chunk.schema.names:
                    continue
                if not pa.types.is_integer(chunk.schema.field(name).type):
                    continue
                if any(_beyond_exact_float(v) for v in literals) or self._column_beyond(
                    chunk, name
                ):
                    raise PlanCompileError(
                        code=col.code,
                        path=f"tables.{table}.columns",
                        message=(
                            f"column {col.column!r} is value-keyed under a 'when:' predicate that "
                            f"reads integer column {name!r}; chunk {chunk_index} has an integer "
                            "past 2**53 there or in the predicate, which a chunk holding a null "
                            "reads as a float and so could select different rows than the whole "
                            "frame."
                        ),
                    )

    @staticmethod
    def _column_beyond(chunk: pa.Table, name: str) -> bool:
        column = chunk.column(name)
        low = pc.min(column).as_py()  # type: ignore[attr-defined, unused-ignore]
        high = pc.max(column).as_py()  # type: ignore[attr-defined, unused-ignore]
        return low is not None and (_beyond_exact_float(low) or _beyond_exact_float(high))

    def check_schema(self, schema: pa.Schema, *, table: str, chunk_index: int = 0) -> None:
        """Raise the strategy's code when a target or reference in this chunk is not
        text or `null`; `null` is an all-null chunk the reader could not type, which is safe."""
        for col in self.columns:
            for name in col.names:
                if name not in schema.names:
                    continue
                typ = schema.field(name).type
                if is_text_or_null(typ):
                    continue
                raise PlanCompileError(
                    code=col.code,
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
            self.check_chunk(chunk, table=table, chunk_index=i)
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
    from decoy_engine.expressions._when_parser import (
        parse_when,
        when_column_refs,
        when_literals_by_ref,
    )

    table_cfg = next(
        (t for t in config.get("tables") or () if isinstance(t, dict) and t.get("name") == table),
        None,
    )
    if table_cfg is None:
        return None
    guarded: list[_PositionalWhenColumn] = []
    keyed: list[_KeyedWhenColumn] = []
    composite = composite_member_names(table_cfg.get("columns") or ())
    for entry in table_cfg.get("columns") or ():
        if not isinstance(entry, dict):
            continue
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
            # Value-keyed: the draw is chunk-stable, so only the predicate's reference types matter.
            ast = parse_when(when)
            ints = {
                ref: tuple(v for v in lits if isinstance(v, int) and not isinstance(v, bool))
                for ref, lits in when_literals_by_ref(ast).items()
            }
            keyed.append(
                _KeyedWhenColumn(
                    str(entry.get("name", "?")),
                    CAT_WHEN_CODE if entry.get("strategy") == "categorical" else FAKER_WHEN_CODE,
                    tuple(sorted(ints.items())),
                )
            )
            continue
        else:
            continue
        column = str(entry.get("name", "?"))
        refs = when_column_refs(parse_when(when))
        names = (column, *(r.column for r in refs if r.column != column))
        guarded.append(_PositionalWhenColumn(column, code, names))
    return PositionalWhenGuard(tuple(guarded), tuple(keyed)) if guarded or keyed else None


__all__ = [
    "CAT_WHEN_CODE",
    "FAKER_WHEN_CODE",
    "PositionalWhenGuard",
    "closed_grammar_when",
    "plan_positional_when_guard",
]
