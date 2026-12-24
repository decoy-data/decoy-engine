"""Files built from rows, each with the generator's own record of the defects it put in.

The record is what the outcome classes are judged by: nothing here reads a file back
through the code under test.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from ._oracle import Dialect

BLOCKS = (64, 96, 256)
BATCH_SIZES = (1, 2, 3, 65536)
_DELIMITERS = (",", "\t", ";", "|", " ")
_NULLS = ("", "NA", "N/A", "null", "NULL", "nan", "#N/A N/A", "<NA>", "None", "-1.#IND")
_NEAR = (" NA", "NA ", "Na", "nul", "-nanx")
_PLAIN = ("x", "1", "hello", "0.5", "a b", "é中\U0001f600", "  ", "\x0c", "\x0b", "\xa0")
_UNQUOTED_QUOTES = ('5" x', 'a"b', '"x"y', 'z"')
_BOM = "\ufeff"


@dataclass
class Cell:
    text: str  # as written in the file
    value: str  # what a CSV parser reads from it


@dataclass
class Generated:
    data: bytes
    dialect: Dialect
    block_bytes: int
    batch_rows: int
    width: int
    defects: set[str] = field(default_factory=set)
    blank_headerless_column: bool = False


def _quoted(value: str) -> Cell:
    return Cell('"' + value.replace('"', '""') + '"', value)


def _cell(rng: random.Random, delimiter: str, ending: str) -> Cell:
    if rng.random() < 0.02:  # long enough to cross a block
        if rng.random() < 0.5:
            return _quoted(ending.join(["line"] * rng.randrange(3, 41)))
        return _quoted("long " * rng.randrange(10, 30))
    kind = rng.randrange(10)
    if kind == 0:
        return _quoted(f"a{delimiter}b{delimiter}")
    if kind == 1:
        return _quoted('say "hi"')
    if kind == 2:
        return _quoted("one\ntwo\r\nthree")
    if kind == 4:
        text = rng.choice(_UNQUOTED_QUOTES)
        return Cell(text, text) if delimiter not in text else _quoted(text)
    if kind == 5:
        text = rng.choice((f"a{_BOM}b", f"{_BOM}a", f"{_BOM}"))
        return Cell(text, text)
    if kind == 6:
        return _quoted(f"{_BOM}q") if rng.random() < 0.5 else Cell(f'{_BOM}"q"', f'{_BOM}"q"')
    text = rng.choice(_NULLS if kind in (3, 8) else _NEAR if kind == 9 else _PLAIN)
    if delimiter in text or rng.random() < 0.15:
        return _quoted(text)
    return Cell(text, text)


def _ws_only(line: str, delimiter: str) -> bool:
    return bool(line) and not line.strip(" \t".replace(delimiter, ""))


def generate(rng: random.Random) -> Generated:
    delimiter = rng.choice(_DELIMITERS)
    width = rng.choice((1, 1, 2, 3, 5))
    headerless = rng.random() < 0.35
    ending = rng.choice(("\n", "\r\n"))
    defects: set[str] = set()
    rows = [
        [_cell(rng, delimiter, ending) for _ in range(width)]
        for _ in range(rng.choice((0, 1, 2, 5, 12, 30)))
    ]
    if headerless and width == 1 and rng.random() < 0.05:
        rows = [[rng.choice((_quoted(""), Cell("\x0c", "\x0c"), _quoted("  ")))] for _ in rows]

    records = [delimiter.join(cell.text for cell in row) for row in rows]
    if not headerless:
        names = [f"c{i}" for i in range(width)]
        if rng.random() < 0.2:
            names[0] = rng.choice(('"c\n0"', f"{_BOM}c0", '"c,0"', "7", ""))
        if width > 1 and rng.random() < 0.03:  # a made name that is also a written one
            names[:2] = ['"Unnamed: 1"', '""']
            defects.add("colliding_header")
        records.insert(0, delimiter.join(names))

    injected = rng.choices((0, 1, 2), weights=(70, 25, 5))[0]
    first = 0 if headerless else 1
    for _ in range(injected):
        kind = rng.choice(("short", "long", "split", "ws_line", "lone_cr", "nul", "unterminated"))
        at = rng.randrange(first, len(records) + 1)
        if kind == "ws_line":
            records.insert(at, rng.choice((" ", "\t", " \t ")))
        elif at == len(records):
            continue
        elif kind == "short":
            if width == 1:
                continue  # no record has fewer than one field
            records[at] = delimiter.join(["s"] * (width - 1))
        elif kind == "long":
            records[at] += delimiter + "extra"
        elif kind == "split":
            records[at] = delimiter.join(['5" a\nb"'] + ["x"] * (width - 1))
        elif kind in ("lone_cr", "nul"):
            where = rng.randrange(len(records[at]) + 1)
            mark = "\r" if kind == "lone_cr" else "\x00"
            records[at] = records[at][:where] + mark + records[at][where:]
        else:
            records[at] = delimiter.join(['"abc'] + ["x"] * (width - 1))
        defects.add(kind)

    for record in records:
        if width == 1 and any(
            _ws_only(line.rstrip("\r"), delimiter) for line in record.split("\n")
        ):
            defects.add("ws_line")

    body = ending.join(records) + (ending if rng.random() < 0.8 and records else "")
    bom = _BOM * rng.choice((0, 0, 0, 1, 1, 2))
    values = [row[0].value for row in rows] if headerless and width == 1 else []
    # With no BOM written, a U+FEFF that opens the first cell is read as the file's BOM.
    if values and not bom and body.startswith(_BOM):
        values[0] = values[0].removeprefix(_BOM)
    blank_column = bool(values) and not any(value.strip() for value in values)
    # After a second BOM the first quote is mid-field, so what it quoted splits the record.
    if len(bom) == 2 and records and records[0].startswith('"'):
        inside = records[0][1:].split('"', 1)[0]
        if delimiter in inside or "\n" in inside:
            defects.add("split")
    block = rng.choice(BLOCKS)
    written = [bom + record if index == 0 else record for index, record in enumerate(records)]
    if any(len((record + ending).encode()) > block for record in written):
        defects.add("long_record")
    return Generated(
        data=(bom + body).encode(),
        dialect=Dialect(delimiter, tuple(f"c{i}" for i in range(width)) if headerless else None),
        block_bytes=block,
        batch_rows=rng.choice(BATCH_SIZES),
        width=width,
        defects=defects,
        blank_headerless_column=blank_column,
    )
