"""AT-12 and the CP cells of AT-3: a composite group keys on its whole source tuple.

Two rows that share one member (here the date of birth) but differ elsewhere draw different bundles,
two rows with the same full tuple draw the same bundle, and a null member stays null while its
populated siblings still deliver and pass Rules A and B.
"""

from __future__ import annotations

import datetime as dt
import struct
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.generation.composite import CompositePerson
from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from tests.acceptance.mask_value_keyed._cases import CASES, MEMBERS, Case, Target
from tests.acceptance.mask_value_keyed._delivery import run_case

PERSON = CASES["CP-person"]
_ORDER = ("dob", "email", "first_name", "last_name")  # the canonical (sorted) member order
_TIMESTAMP = dt.datetime(2001, 2, 3, 4, 5, 6)


def _table(rows: list[dict[str, Any]], types: dict[str, pa.DataType]) -> pa.Table:
    data: dict[str, Any] = {"rid": pa.array([f"r{i:03d}" for i in range(len(rows))])}
    for name, kind in types.items():
        data[name] = pa.array([r.get(name) for r in rows], type=kind)
    return pa.table(data)


def _framed(*values: Any) -> bytes:
    out = b""
    for value in values:
        if value is None:
            out += b"\x00"
        else:
            body = faker_key_bytes(value)
            out += b"\x01" + struct.pack(">I", len(body)) + body
    return out


def _person_rows() -> list[dict[str, Any]]:
    same_dob = dt.date(1980, 5, 6)
    return [
        {
            "dob": same_dob,
            "email": "a1@src.invalid",
            "first_name": "Zq0001k",
            "last_name": "Yq0001k",
        },
        {
            "dob": same_dob,
            "email": "a2@src.invalid",
            "first_name": "Zq0002k",
            "last_name": "Yq0002k",
        },
        # The first tuple again: its bundle repeats.
        {
            "dob": same_dob,
            "email": "a1@src.invalid",
            "first_name": "Zq0001k",
            "last_name": "Yq0001k",
        },
        {
            "dob": dt.date(1991, 7, 8),
            "email": "a3@src.invalid",
            "first_name": "Zq0003k",
            "last_name": "Yq0003k",
        },
    ]


_PERSON_TYPES = {
    "dob": pa.date32(),
    "email": pa.string(),
    "first_name": pa.string(),
    "last_name": pa.string(),
}


def _bundle(
    delivered: Any, row: int, rows: dict[str, dict[str, Any]] | None = None
) -> tuple[Any, ...]:
    cells = (rows or delivered.rows)[f"r{row:03d}"]
    return tuple(cells[m] for m in _ORDER)


def test_at12_same_dob_different_names_differ_and_the_same_tuple_repeats(tmp_path: Path):
    table = _table(_person_rows(), _PERSON_TYPES)
    delivered = run_case(PERSON, "whole", tmp_path, table=table)
    assert _bundle(delivered, 0) != _bundle(delivered, 1)
    assert _bundle(delivered, 0) == _bundle(delivered, 2)
    assert _bundle(delivered, 0) != _bundle(delivered, 3)


def test_at12_a_null_member_stays_null_and_its_siblings_deliver(tmp_path: Path):
    rows = _person_rows()
    rows[1]["email"] = None
    table = _table(rows, _PERSON_TYPES)
    delivered = run_case(PERSON, "whole", tmp_path, table=table, post_validation=True)
    assert delivered.rows["r001"]["email"] is None
    assert all(delivered.rows["r001"][m] is not None for m in ("dob", "first_name", "last_name"))


def test_at12_the_framed_payload_is_each_members_key_bytes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """A fractional float and a naive timestamp are members: each is framed from `faker_key_bytes`,
    so the key does not depend on the column type that carried it."""
    rows = [
        {"dob": _TIMESTAMP, "email": 1.5, "first_name": "Zq0001k", "last_name": None},
        {"dob": None, "email": 2.0, "first_name": "Zq0002k", "last_name": "Yq0002k"},
        {"dob": None, "email": None, "first_name": None, "last_name": None},
    ]
    types = {
        "dob": pa.timestamp("us"),
        "email": pa.float64(),
        "first_name": pa.string(),
        "last_name": pa.string(),
    }
    seen: list[Any] = []
    real = CompositePerson.generate_bundle

    def spy(self: CompositePerson, spec: Any, count: int, **kw: Any) -> Any:
        seen.extend(kw["frames"])
        return real(self, spec, count, **kw)

    monkeypatch.setattr(CompositePerson, "generate_bundle", spy)
    run_case(PERSON, "whole", tmp_path, table=_table(rows, types))
    assert faker_key_bytes(1.5).hex() == "ff013ff8000000000000"
    assert seen == [
        _framed(_TIMESTAMP, 1.5, "Zq0001k", None),
        _framed(None, 2.0, "Zq0002k", "Yq0002k"),
        None,  # an all-null tuple has no key and delivers a null bundle
    ]


@pytest.mark.parametrize("null_member", MEMBERS)
@pytest.mark.parametrize("post_validation", [False, True])
def test_a_null_in_any_role_keeps_its_null_and_the_siblings_pass_rules_a_and_b(
    null_member: str, post_validation: bool, tmp_path: Path
):
    """One null member beside distinct populated sibling canaries, first role and later roles."""
    case = CASES["CP"]
    keys = ["Zq0001k", "Zq0002k", "Zq0003k"]
    source = case.source_table(keys)
    cells = {name: source.column(name).to_pylist() for name in MEMBERS}
    cells[null_member][1] = None
    table = pa.table({"rid": source.column("rid"), **{n: pa.array(v) for n, v in cells.items()}})
    delivered = run_case(case, "whole", tmp_path, table=table, post_validation=post_validation)
    for name in MEMBERS:
        value = delivered.rows["r001"][name]
        assert (value is None) == (name == null_member)


def test_the_all_null_row_delivers_a_null_bundle(tmp_path: Path):
    case = CASES["CP"]
    delivered = run_case(case, "whole", tmp_path, keys=["Zq0001k", None, "Zq0002k"])
    assert all(delivered.rows["r001"][m] is None for m in MEMBERS)
    assert all(delivered.rows["r000"][m] is not None for m in MEMBERS)


def test_cp_neighbor_an_integer_member_beside_a_null_keeps_its_bundle(tmp_path: Path):
    """The row of an Arrow integer member beside a null in another row delivers what it delivers
    alone. This holds at or below 2**53 too, so it is a delivery check; the exact-key wiring above
    2**53 is pinned in `test_value_keyed_typed_source.py`."""
    case = CASES["CP-int"]
    values, arrow = case.keys("integer", 1)
    alone = run_case(case, "whole", tmp_path / "a", keys=[values[0]], key_type=arrow)
    beside = run_case(case, "whole", tmp_path / "b", keys=[values[0], None], key_type=arrow)
    for target in case.targets:
        assert beside.values(target)[0] == alone.values(target)[0]
    assert beside.values(Target("last_name"))[1] is None


def test_the_person_fixture_has_its_own_dob_domain():
    case: Case = PERSON
    dob = Target("dob")
    assert case.allowed(dob, dt.date(1990, 1, 1))
    assert not case.allowed(dob, "Zq0001k")
    assert not case.allowed(dob, dt.datetime(1990, 1, 1, 1, 2, 3))
