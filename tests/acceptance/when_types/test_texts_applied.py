"""The text of each kind of type mismatch, applied: the edited job compiles and runs."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import PlanCompileError, run_config_only_checks
from decoy_engine.reasons import TypeProblem as Kind
from decoy_engine.reasons import type_problem_text
from tests.acceptance.when_types._job import SECRETS, facts, job, run

DAY = dt.datetime(2024, 1, 31, 10)
TEXTS = pa.table(
    {
        "word": ["True", "Ann", None, "x"],
        "code": ["30", "7", "18", "9"],
        "copy": ["30", "7", "18", "n/a"],
        "z": SECRETS,
    }
)
TYPES = pa.table(
    {
        "word": ["True", "Ann", None, "x"],
        "n": pa.array([30, 7, 18, None]),
        "ok": pa.array([True, False, None, True]),
        "day": pa.array([DAY.date()] * 4, pa.date32()),
        "at": pa.array([DAY] * 4, pa.timestamp("us")),
        "zoned": pa.array([DAY] * 4, pa.timestamp("us", tz="UTC")),
        "time": pa.array([dt.time(1)] * 4, pa.time64("us")),
        "z": SECRETS,
    }
)
INTEGER = {"logical_type": "integer", "parse_format": {"id": "integer/ascii/v1"}}
CODE = {"code": INTEGER}
WORDS = {"sentinel_to_null": {"id": "sentinel/exact/v1", "values": ["n/a"]}}
BOTH = {"code": INTEGER, "copy": {**INTEGER, **WORDS}}
STRING = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}
COPY = {**CODE, "copy": STRING}
STAMP, OFFSET = "2024-01-31 10:00:00", "2024-01-31 10:00:00+00:00"

# The kind, the expression with its declared columns, and both after the edit, with the rows that
# the edited filter keeps.
Side = tuple[str, dict[str, Any]]
EDITS: list[tuple[Kind, Side, Side, list[int]]] = [
    (Kind.TEXT_WITH_NUMBER, ("code == 7", {}), ("code == '7'", {}), [1]),
    (Kind.TEXT_WITH_NUMBER, ("code == 7", {}), ("code == 7", CODE), [1]),
    (Kind.TEXT_WITH_NUMBER, ("code in [3 + 4]", {}), ("code in ['7']", {}), [1]),
    (Kind.TEXT_WITH_BOOLEAN, ("word == True", {}), ("word == 'True'", {}), [0]),
    (Kind.NUMBER_WITH_TEXT, ("n == '7'", {}), ("n == 7", {}), [1]),
    (Kind.NUMBER_WITH_TEXT, ("code != 'n/a'", CODE), ("copy != 'n/a'", COPY), [0, 1, 2]),
    (Kind.NUMBER_WITH_TEXT, ("code == 'n/a'", CODE), ("copy == 'n/a'", COPY), [3]),
    (Kind.NUMBER_WITH_TEXT, ("code == '007'", CODE), ("code == 7", CODE), [1]),
    (Kind.NUMBER_WITH_TEXT, ("n * '2' == 14", {}), ("n * 2 == 14", {}), [1]),
    (Kind.BOOLEAN_WITH_TEXT, ("ok == 'True'", {}), ("ok == True", {}), [0, 3]),
    (Kind.NOT_A_DATE, ("day == 'bad'", {}), ("day == '2024-01-31'", {}), [0, 1, 2, 3]),
    (Kind.NOT_A_TIMESTAMP, ("at == 'bad'", {}), (f"at == '{STAMP}'", {}), [0, 1, 2, 3]),
    (Kind.NOT_A_TIMESTAMP, ("zoned == 'bad'", {}), (f"zoned == '{OFFSET}'", {}), [0, 1, 2, 3]),
    (Kind.OFFSET_NOT_WANTED, (f"at == '{OFFSET}'", {}), (f"at == '{STAMP}'", {}), [0, 1, 2, 3]),
    (Kind.OFFSET_MISSING, (f"zoned == '{STAMP}'", {}), (f"zoned == '{OFFSET}'", {}), [0, 1, 2, 3]),
    (Kind.NO_LITERAL, ("time == '01:00:00'", {}), ("word == 'Ann'", {}), [1]),
    (Kind.TEXT_IN_ARITHMETIC, ("code * 2 == 14", {}), ("code * 2 == 14", CODE), [1]),
    (Kind.TEXT_IN_ARITHMETIC, ("code + 1 == 8", {}), ("code + '1' == '71'", {}), [1]),
    (Kind.LONG_EXPONENT, ("n < 1e10000000000", {}), ("n < 1e1", {}), [1]),
    (Kind.LONG_EXPONENT, ("n < 1e10000000000", {}), ("n < 10", {}), [1]),
    (Kind.NUMBER_IN_TEXT, ("'x' + code == 'x7'", CODE), ("'x' + copy == 'x7'", COPY), [1]),
    (Kind.NUMBER_IN_TEXT, ("'x' + (code * 2) == 'x14'", CODE), ("code * 2 == 14", CODE), [1]),
    (Kind.TWO_COLUMNS, ("code == copy", CODE), ("code == copy", BOTH), [0, 1, 2]),
    (Kind.TWO_COLUMNS, ("code == copy", CODE), ("word != copy", COPY), [0, 1, 2, 3]),
    (Kind.NO_VALUE, ("word in ['Ann', None]", {}), ("word in ['Ann']", {}), [1]),
    (Kind.NO_VALUE, ("word == None", {}), ("word != word", {}), [2]),
    (Kind.NO_VALUE, ("word != None", {}), ("word == word", {}), [0, 1, 3]),
]


def _config(folder: Path, side: Side) -> dict[str, Any]:
    expression, declared = side
    csv = "code" in expression or "copy" in expression
    config = job(
        folder,
        "csv" if csv else "parquet",
        TEXTS if csv else TYPES,
        "",
        transforms=[{"op": "filter", "expression": expression}],
        declared=declared,
    )
    config["tables"][0]["columns"][-1] = {"name": "z", "strategy": "passthrough"}
    return config


def test_each_kind_has_an_edit() -> None:
    assert {edit[0] for edit in EDITS} == set(Kind)


@pytest.mark.parametrize(("kind", "wrong", "edited", "rows"), EDITS)
def test_the_edit_of_the_text_works(
    kind: Kind, wrong: Side, edited: Side, rows: list[int], tmp_path: Path
) -> None:
    config = _config(tmp_path, wrong)
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(config, sources=facts(config))
    assert caught.value.problem == kind

    config = _config(tmp_path, edited)
    run_config_only_checks(config, sources=facts(config))
    assert run(config, "default").outputs["t"]["z"].to_pylist() == [SECRETS[i] for i in rows]


@pytest.mark.parametrize("kind", Kind)
def test_a_text_that_names_a_declaration_writes_it_whole(kind: Kind) -> None:
    """`logical_type` without a `parse_format` is refused, so a text names both, in the words
    that the edits above use."""
    text = str(type_problem_text(kind))
    named = re.findall(r"logical_type: (\w+) and parse_format: \{id: ([\w/]+)\}", text)
    assert len(named) == text.count("logical_type: ")
    for logical, identifier in named:
        assert {"logical_type": logical, "parse_format": {"id": identifier}} in (INTEGER, STRING)
    if "logical_type" in text:
        assert "parse_format" in text
