"""One source column typed by its declared casting, for a check that was handed what was read.

The casting boundary's own rules apply: its accepted physical types, its sentinels and its
parsers. Nothing is counted or stored. A column the casting refuses is answered with the class
name of the refusal, which the caller reports as a check that failed."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pyarrow as pa

from decoy_engine._error_base import DecoyError
from decoy_engine.contracts.declared_casting import PARSE_MODELS
from decoy_engine.declared_casting._boundary import DeclaredCastRun


def type_source_column(column: Mapping[str, Any], held: Any) -> tuple[pa.Array | None, str | None]:
    """`held` (an Arrow column or a frame column) cast whole as `column` declares it, or None and
    why the casting refuses it. `column` is the config entry, read with `passthrough` and with no
    output format: only how the source is read matters."""
    # A function-level import: plan reaches this package.
    from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract

    name = column["name"]
    try:
        only = {"name": "typed", "columns": [dict(column)]}
        config = {"tables": [only], "relationships": [], "targets": {}}
        run = DeclaredCastRun(compile_declared_casting_contract(config))
        array = held
        if not isinstance(held, pa.Array | pa.ChunkedArray):
            # The type the declared format reads. A frame column that holds anything else is
            # refused here, as the casting refuses an Arrow column of another type.
            binary = PARSE_MODELS[column["parse_format"]["id"]].binary
            array = pa.array(held, type=pa.binary() if binary else pa.string(), from_pandas=True)
        return run.typed_view("typed", name, pa.table({name: array})), None
    except (DecoyError, pa.ArrowException, TypeError, ValueError, OverflowError) as exc:
        return None, type(exc).__name__
