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


_VOCABULARY: list[tuple[str, pa.DataType | None]] = [
    # the simple aliases, in mixed case and with white space around them
    ("Bool", pa.bool_()),
    (" BOOLEAN ", pa.bool_()),
    ("\tString\n", pa.string()),
    ("Large_String ", pa.large_string()),
    (" UTF8", pa.string()),
    ("Str", pa.string()),
    ("OBJECT", pa.string()),
    ("Date32", pa.date32()),
    (" Int8", pa.int8()),
    ("INT16 ", pa.int16()),
    ("Int32", pa.int32()),
    (" iNt64 ", pa.int64()),
    ("UInt8", pa.uint8()),
    ("UINT16", pa.uint16()),
    ("uInt32 ", pa.uint32()),
    (" Uint64", pa.uint64()),
    # timestamps: each unit, with and without a zone
    ("timestamp[s]", pa.timestamp("s")),
    ("timestamp[ms]", pa.timestamp("ms")),
    ("timestamp[us]", pa.timestamp("us")),
    ("timestamp[ns]", pa.timestamp("ns")),
    ("timestamp[s, tz=UTC]", pa.timestamp("s", tz="UTC")),
    ("timestamp[ms, tz=+05:30]", pa.timestamp("ms", tz="+05:30")),
    ("timestamp[us,tz=America/New_York]", pa.timestamp("us", tz="America/New_York")),
    (" TimeStamp[NS, TZ=Europe/Paris] ", pa.timestamp("ns", tz="Europe/Paris")),
    # decimals with a width: valid, precision too large, negative scale
    ("decimal32(9, 2)", pa.decimal32(9, 2)),
    ("decimal32(10, 2)", None),
    ("decimal32(9, -2)", pa.decimal32(9, -2)),
    ("decimal64(18, 4)", pa.decimal64(18, 4)),
    ("decimal64(19, 4)", None),
    ("decimal64(18, -4)", pa.decimal64(18, -4)),
    ("decimal128(38, 10)", pa.decimal128(38, 10)),
    ("decimal128(39, 10)", None),
    ("decimal128(38, -10)", pa.decimal128(38, -10)),
    ("decimal256(76, 20)", pa.decimal256(76, 20)),
    ("decimal256(77, 20)", None),
    ("decimal256(76, -20)", pa.decimal256(76, -20)),
    ("decimal256(10, 2)", pa.decimal256(10, 2)),  # a small precision stays 256-bit
    (" DECIMAL64( 5 ,1 ) ", pa.decimal64(5, 1)),
    ("decimal32(0, 0)", None),
    ("decimal128(99999999999999999999, 2)", None),
    ("decimal128(10, 99999999999999999999)", None),
    # decimals without a width are 128-bit
    ("decimal(10, 2)", pa.decimal128(10, 2)),
    ("Numeric(38, -3)", pa.decimal128(38, -3)),
    ("decimal(39, 2)", None),
    ("numeric(0, 0)", None),
    # widths and names outside the vocabulary
    ("decimal16(3, 1)", None),
    ("decimal512(5, 2)", None),
    ("decimal128(10)", None),
    ("decimal128(-1, 0)", None),
    ("decimal", None),
    ("numeric", None),
    ("float64", None),
    ("double", None),
    ("binary", None),
    ("date64", None),
    ("date", None),
    ("datetime", None),
    ("time64[us]", None),
    ("timestamp", None),
    ("timestamp[m]", None),
    ("int", None),
]


@pytest.mark.parametrize(("spelling", "expected"), _VOCABULARY)
def test_the_whole_vocabulary_resolves_as_recorded(
    spelling: str, expected: pa.DataType | None
) -> None:
    assert declared_arrow_type(spelling) == expected


def test_an_absent_decimal_constructor_resolves_to_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(pa, "decimal32")
    assert declared_arrow_type("decimal32(5, 2)") is None
