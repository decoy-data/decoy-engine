"""Enumerated byte cases and the verdict recorded for each.

A verdict is `equal`, `new_accepts:<why>` (the old reader refuses, the new one reads), or
`refused:<code>` of the new reader with what the old reader does in `old` (`same`: it refuses
with that code too).
"""

from __future__ import annotations

import bz2
import gzip
import io
import lzma
import tarfile
import zipfile
from dataclasses import dataclass, field

import pyarrow as pa

from ._oracle import Dialect

_DEFAULT_BLOCK = 16 * 1024 * 1024
BLOCKS = (64, _DEFAULT_BLOCK)


@dataclass(frozen=True)
class Case:
    name: str
    data: bytes
    verdict: str = "equal"
    old: str = "reads"  # for `refused:`, "reads", "same" or the old reader's code or exception
    dialect: Dialect = field(default_factory=Dialect)
    blocks: tuple[int, ...] = BLOCKS
    codec: str | None = None  # the bytes are already encoded: no codec variants
    # The old reader in one-row chunks, where it differs: it then drops a long row's extra field.
    old_in_single_rows: str | None = None


def zipped(*members: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for index, data in enumerate(members):
            archive.writestr(f"m{index}.csv", data)
    return out.getvalue()


def tarred(*members: bytes, mode: str = "w") -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as archive:
        for index, data in enumerate(members):
            info = tarfile.TarInfo(f"m{index}.csv")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


def zstd(data: bytes) -> bytes:
    out = pa.BufferOutputStream()
    with pa.CompressedOutputStream(out, "zstd") as stream:
        stream.write(data)
    return out.getvalue().to_pybytes()


PACK = {
    None: lambda data: data,
    "gzip": gzip.compress,
    "bz2": bz2.compress,
    "xz": lzma.compress,
    "zip": zipped,
    "tar": tarred,
    "zstd": zstd,
}
SUFFIX = {
    None: "",
    "gzip": ".gz",
    "bz2": ".bz2",
    "xz": ".xz",
    "zip": ".zip",
    "tar": ".tar",
    "zstd": ".zst",
}

_MALFORMED = "refused:csv_malformed:"
_COUNT = "refused:source_file.column_count_mismatch"
_LONE_CR = "refused:source_file.lone_cr"
_NUL = "refused:source_file.nul_byte"
_DECODE = "refused:chunked_passthrough_value_unrepresentable"
_TOO_LONG = "refused:csv_record_exceeds_max_row_bytes"
_SAME = "same"


def _tab(delimiter: str) -> Dialect:
    return Dialect(delimiter)


def _headerless(*names: str, delimiter: str = ",") -> Dialect:
    return Dialect(delimiter, names)


# Written out: the corpus must not move with the constant the reader is given.
_SPELLINGS = (
    "", "#N/A", "#N/A N/A", "#NA", "-1.#IND", "-1.#QNAN", "-NaN", "-nan", "1.#IND", "1.#QNAN",
    "<NA>", "N/A", "NA", "NULL", "NaN", "None", "n/a", "nan", "null",
)  # fmt: skip


def _nulls() -> bytes:
    cells = [*_SPELLINGS, " NA", "NA ", "Na", "nAn", "NUL"]
    lines = [f'{text},"{text}"' for text in cells]
    return ("a,b\n" + "\n".join(lines) + "\n").encode()


_WIDE = ",".join(f"c{i}" for i in range(4096)) + "\n" + ",".join(["1"] * 4096) + "\n"
_WIDER = ",".join(f"c{i}" for i in range(4097)) + "\n" + ",".join(["1"] * 4097) + "\n"
_ROWS = b"a,b\n" + b"".join(b"%d,some text %d\n" % (i, i) for i in range(2000))

CASES: list[Case] = [
    # inputs the two readers treat differently, or could
    Case("short row", b"a,b,c\n1,2,3\n4,5\n", _COUNT),
    Case("trailing delimiter on every data row", b"a,b\n1,2,\n3,4,\n", _COUNT),
    Case("later long row", b"a,b\n1,2\n3,4,5\n", _COUNT, "ParserError", old_in_single_rows="reads"),
    Case("spaces line two columns", b"a,b\n1,2\n  \n3,4\n", _COUNT),
    Case("tab line two columns", b"a,b\n1,2\n\t\n3,4\n", _COUNT),
    *(
        Case(f"whitespace line one column {name}", data, _MALFORMED + "whitespace_line")
        for name, data in (
            ("first", b" \na\n1\n"),
            ("middle", b"a\n1\n \t\n2\n"),
            ("last", b"a\n1\n \n"),
            ("unterminated last", b"a\n1\n "),
            ("after bom", b"\xef\xbb\xbf \na\n1\n"),
            ("crlf", b"a\r\n1\r\n \r\n2\r\n"),
        )
    ),
    Case("unterminated quote", b'a,b\n1,"2\n', _MALFORMED + "unterminated_quote", "ParserError"),
    Case("blank header name", b"a,,c\n1,2,3\n"),
    Case("quoted blank header name", b'"",b\n1,2\n'),
    Case("repeated header", b"a,a,a\n1,2,3\n"),
    Case("made unnamed collision", b"Unnamed: 1,\n1,2\n", _MALFORMED + "header_collision"),
    Case("collision", b"a,a,a.1\n1,2,3\n", _MALFORMED + "header_collision"),
    Case("quote delimiter", b'a"b\n1"2\n', "refused:delimiter", dialect=_tab('"')),
    Case("non ascii delimiter", "a\xe9b\n1\xe92\n".encode(), "refused:delimiter", dialect=_tab("\xe9")),
    Case("long record", b"a,b\n1," + b"x" * 300 + b"\n", _TOO_LONG, blocks=(64,)),
    Case("long record default block", b"a,b\n1," + b"x" * 300 + b"\n", blocks=(_DEFAULT_BLOCK,)),
    Case("long header", b"a" * 200 + b",b\n1,2\n", _TOO_LONG, blocks=(64,)),
    Case("empty", b"", _MALFORMED + "no_record", "EmptyDataError"),
    Case("blank lines only", b"\n\r\n\n", _MALFORMED + "no_record", "EmptyDataError"),
    Case("header only", b"a,b\n"),
    Case("header only no line feed", b"a,b"),
    Case("latin-1 cell", b"a,b\n1,caf\xe9\n", _DECODE, "ExecutionError"),
    Case("latin-1 header", b"caf\xe9,b\n1,2\n", _DECODE, "ExecutionError"),
    Case("latin-1 later block", b"a,b\n" + b"1,2\n" * 100 + b"1,\xe9\n", _DECODE, "ExecutionError"),
    Case("truncated gzip", gzip.compress(_ROWS)[:-20], _DECODE, "ExecutionError", codec="gzip"),
    Case("text named gz", b"a,b\n1,2\n", _DECODE, "ExecutionError", codec="gzip"),
    Case("gzip with junk", gzip.compress(_ROWS) + b"junk", _DECODE, "ExecutionError", codec="gzip"),
    Case("zst", zstd(_ROWS), "new_accepts:zstd", codec="zstd"),
    Case("zip of two", zipped(b"a\n1\n", b"a\n2\n"), _MALFORMED + "archive_members", "ValueError", codec="zip"),
    Case("tar of two", tarred(b"a\n1\n", b"a\n2\n"), _MALFORMED + "archive_members", "ValueError", codec="tar"),
    Case("all null column", b"a,b\n1,\n2,NA\n"),
    Case("headerless short row", b"1,2\n3\n", _COUNT, _SAME, _headerless("a", "b")),
    Case("headerless long row", b"1,2\n3,4,5\n", _COUNT, _SAME, _headerless("a", "b")),
    Case("headerless nul", b"1,\x00\n", _NUL, _SAME, _headerless("a", "b")),
    Case("headerless lone cr", b"1,2\r3,4\n", _LONE_CR, _SAME, _headerless("a", "b")),
    Case("headerless empty", b"", _COUNT, _SAME, _headerless("a", "b")),
    Case("headerless blank lines", b"\n\n", _COUNT, _SAME, _headerless("a")),
    *(
        Case(f"blank cells {name}", data, "new_accepts:blank-cells", dialect=_headerless("a"))
        for name, data in (
            ("vertical tab", b"\x0b\n"),
            ("form feed", b"\x0c\n"),
            ("separators", b"\x1c\x1d\x1e\x1f\n"),
            ("next line", "\x85\n".encode()),
            ("quoted empty", b'""\n'),
            ("quoted blank", b'"  "\n'),
        )
    ),
    Case("4097 columns", _WIDER.encode(), "refused:source_file.column_limit", blocks=(_DEFAULT_BLOCK,)),
    Case("quoted crlf", b'a,b\r\n"x\r\ny",2\r\n'),
    Case("quoted crlf across reads", b"a,b\n" + b'1,"' + b"x" * 30 + b'\r\ny"\r\n' * 1),
    Case("gzip zero padding", gzip.compress(_ROWS) + b"\x00" * 512, codec="gzip"),
    Case("gzip two members", gzip.compress(_ROWS) + gzip.compress(b"9,9\n"), codec="gzip"),
    Case("bzip2 trailing bytes", bz2.compress(_ROWS) + b"trailing", codec="bz2"),
    Case("xz trailing bytes", lzma.compress(_ROWS) + b"trailing", codec="xz"),
    Case("second bom", b"\xef\xbb\xbf\xef\xbb\xbfa,b\n1,2\n"),
    Case("bom inside", "a,b\n\ufeff1,x\ufeffy\n".encode()),
    Case("concatenated exports", '\ufeffa,b\n1,2\n\ufeff"Smith, J\nSuite 4",x\n'.encode()),
    Case("latin-1 before a nul", b"a,b\n\xe9,2\n5,\x00\n", _DECODE, "source_file.nul_byte"),
    Case("latin-1 before a lone cr", b"a,b\n\xe9,2\n5,6\r7,8\n", _DECODE, "source_file.lone_cr"),
    # the same on both
    Case("lone cr", b"a,b\n1,2\r3,4\n", _LONE_CR, _SAME),
    Case("lone cr last byte", b"a,b\n1,2\r", _LONE_CR, _SAME),
    Case("nul", b"a,b\n1,x\x00y\n", _NUL, _SAME),
    Case("crlf", b"a,b\r\n1,2\r\n"),
    Case("bom", b"\xef\xbb\xbfa,b\n1,2\n"),
    Case("bom before quoted header name", b'\xef\xbb\xbf"a",b\n1,2\n'),
    Case("quoted line break", b'a,b\n"1\n2",3\n'),
    Case("doubled quote", b'a,b\n"x""y",3\n'),
    Case("quote inside unquoted", b'a,b\n5" x,a"b\n'),
    Case("text after closing quote", b'a,b\n"x"y,z"\n'),
    Case("backslash before quote", b'a,b\n\\"x,"y\\"\n'),
    Case("blank lines", b"\na,b\n\n1,2\n\n\n3,4\n\n"),
    Case("row of delimiters", b"a,b,c\n,,\n"),
    Case("quoted empty cell", b'a,b\n"",2\n'),
    Case("quoted empty cell one column", b'a\n""\n'),
    Case("null spellings", _nulls()),
    Case("leading and trailing spaces", b"a,b\n  x  , y\n"),
    Case("form feed line", b"a\n1\n\x0c\n"),
    Case("vertical tab line", b"a\n1\n\x0b\n"),
    Case("no break space line", "a\n1\n\xa0\n".encode()),
    Case("tab", b"a\tb\n1\t2\n\t\n", dialect=_tab("\t")),
    Case("pipe", b'a|b\n1|"x|y"\n', dialect=_tab("|")),
    Case("semicolon", b"a;b\n1;2,3\n", dialect=_tab(";")),
    Case("space", b'a b\n1 "x y"\n', dialect=_tab(" ")),
    Case("letter", b'aXb\n1X"2X3"\n', dialect=_tab("X")),
    Case("headerless", b"1,2\n3,4\n", dialect=_headerless("x", "y")),
    Case("number header name", b"1,2.5\n3,4\n"),
    Case("header name with a line break", b'"a\nb",c\n1,2\n'),
    Case("header name ending in .1", b"a.1,a\n1,2\n"),
    Case("4096 columns", _WIDE.encode(), blocks=(_DEFAULT_BLOCK,)),
    Case("one member zip", zipped(b"a,b\n1,2\n"), codec="zip"),
    Case("one member tar", tarred(b"a,b\n1,2\n", mode="w:gz"), codec="tar"),
]  # fmt: skip
