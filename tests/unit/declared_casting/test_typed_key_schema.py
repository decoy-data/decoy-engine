"""`typed_key_schema` gives every declared column the type the declared cast builds it with.

The REMAP key-pair check judges a table's keys over these types before the cast runs, so they
must be the types `cast_batch` produces.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa

from tests.acceptance._f06_support import (
    DEC_5_2,
    INT64,
    ISO_DATE,
    USD,
    column,
    config,
    text_table,
    validate,
    write_csv,
)


def test_typed_key_schema_equals_the_cast_batch_types(tmp_path: Path) -> None:
    from decoy_engine.declared_casting import DeclaredCastRun
    from decoy_engine.declared_casting._boundary import typed_key_schema
    from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract

    src = write_csv(
        tmp_path / "t.csv", ["id", "n", "d", "p", "c"], [["1", "1", "2026-01-01", "1", "1"]]
    )
    cols = [
        column("id"),
        column("n", logical_type="integer", parse_format=INT64, error_policy="null"),
        column("d", logical_type="date", parse_format=ISO_DATE, error_policy="null"),
        column("p", logical_type="decimal", parse_format=DEC_5_2, error_policy="null"),
        column("c", logical_type="currency", parse_format=USD, error_policy="null"),
    ]
    block = compile_declared_casting_contract(validate(config(cols, source_path=src, table="t")))
    raw = text_table(id=["1"], n=["5"], d=["2026-01-01"], p=["1.50"], c=["$1.50"])
    cast = DeclaredCastRun(block).cast_batch("t", raw).table
    typed = typed_key_schema(SimpleNamespace(declared_casting=block), "t", raw.schema)
    assert typed.names == cast.schema.names
    assert [f.type for f in typed] == [f.type for f in cast.schema]
    assert typed.field("id").type == pa.string()
    assert (
        typed_key_schema(SimpleNamespace(declared_casting=block), "other", raw.schema) == raw.schema
    )
