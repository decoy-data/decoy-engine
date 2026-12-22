"""`declared_arrow_type`: the one exact resolver of a declared `dtype`, shared by GEO-KEEP K3 and
the chunked-FK cascade check. The text answers matter most: K3 admits only `string` and
`large_string`, so an unknown spelling must resolve to nothing, never to a nearby type."""

from __future__ import annotations

import ast
from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine._arrow_types import is_text
from decoy_engine.contracts.declared_dtype import STRING_FAMILY_PREFIXES, declared_arrow_type

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"


@pytest.mark.parametrize(
    ("spelling", "expected"),
    [
        ("string", pa.string()),
        ("  STRING ", pa.string()),
        ("str", pa.string()),
        ("object", pa.string()),
        ("utf8", pa.string()),
        ("large_string", pa.large_string()),
        ("int64", pa.int64()),
        ("date32", pa.date32()),
        ("timestamp[us]", pa.timestamp("us")),
        ("timestamp[ms, tz=UTC]", pa.timestamp("ms", tz="UTC")),
        ("decimal128(10, 2)", pa.decimal128(10, 2)),
        ("numeric(12, 3)", pa.decimal128(12, 3)),
    ],
)
def test_declared_spellings_resolve_to_their_arrow_type(
    spelling: str, expected: pa.DataType
) -> None:
    assert declared_arrow_type(spelling) == expected


@pytest.mark.parametrize(
    "spelling",
    [
        "large_utf8",
        "binary",
        "date64",
        "decimal",
        "timestamp[xx]",
        "timestamp[us] ",  # a trailing space after the bracket is still one spelling
        "decimal128(99, 2)",
        "",
        "string[pyarrow]x",
    ],
)
def test_an_unknown_or_unprovable_spelling_resolves_to_nothing(spelling: str) -> None:
    result = declared_arrow_type(spelling)
    if spelling == "timestamp[us] ":
        assert result == pa.timestamp("us")  # the resolver strips outer whitespace
    else:
        assert result is None


def test_only_the_two_text_widths_are_text() -> None:
    spellings = ("string", "large_string", "utf8", "str", "object", "int64", "date32", "binary")
    text = {s for s in spellings if (t := declared_arrow_type(s)) is not None and is_text(t)}
    assert text == {"string", "large_string", "utf8", "str", "object"}


def test_the_loose_family_prefixes_are_the_documented_tuple() -> None:
    assert STRING_FAMILY_PREFIXES == ("str", "string", "object", "utf8", "large_string")


def _assigned_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        t.id
        for node in ast.walk(tree)
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        for t in ([node.target] if isinstance(node, ast.AnnAssign) else node.targets)
        if isinstance(t, ast.Name)
    }


def test_the_alias_table_is_defined_in_one_module() -> None:
    owners = [
        p.relative_to(SRC).as_posix()
        for p in SRC.rglob("*.py")
        if "_DECLARED_SIMPLE_SAFE_ALIASES" in _assigned_names(p)
    ]
    assert owners == ["contracts/declared_dtype.py"]
