"""AT-L1 and AT-T4: the state normalizer, and one locality table behind the composites.

AT-L2 to AT-L5, AT-L7 and AT-L9 (G1) cover the locality index and the keep reader. They fail
before G1 because `Locality` has no scope, block, candidates or `is_table_row`, and there is no
`kept_roles`.

Fail-before: the composite package had no state normalizer, and `load_locality_table` read a
second table, a 50-row CSV, apart from the `us_zip5_city_state` reference table.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.generation.composite import (
    build_locality,
    city_key,
    kept_roles,
    load_locality_table,
    locality,
    state_aliases,
    state_code,
)
from decoy_engine.internal.own_value import own_value_rows
from decoy_engine.reference_tables import load_table


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("TX", "TX"),
        ("tx", "TX"),
        (" TX ", "TX"),
        ("Texas", "TX"),
        ("TEXAS", "TX"),
        ("New  York", "NY"),
        ("District of Columbia", "DC"),
    ],
)
def test_a_known_state_spelling_gives_its_code(value: str, code: str) -> None:
    assert state_code(value) == code


@pytest.mark.parametrize("value", ["Tex", "T.X.", "N/A", "AE", "48", "", "   ", None, 48, 48.0])
def test_an_unknown_state_spelling_gives_no_code(value: object) -> None:
    assert state_code(value) is None


def test_the_fold_ignores_case_and_whitespace_runs() -> None:
    assert city_key("  San   Antonio ") == city_key("san antonio") == "san antonio"


def test_a_spelling_with_two_codes_is_refused_at_build_time() -> None:
    with pytest.raises(ValueError, match="two codes"):
        state_aliases([("TX", "Texas"), ("TY", "texas")])


def test_the_locality_triples_are_the_reference_table_rows() -> None:
    table = load_table("us_zip5_city_state")
    expected = set(
        zip(table.column("city"), table.column("state"), table.column("zip"), strict=True)
    )
    triples = load_locality_table()
    assert len(triples) == table.row_count == len(expected)
    assert set(triples) == expected


_TRIPLES = locality().triples
_CODES = sorted({t[1] for t in _TRIPLES})
_WHOLE = locality().scope()


def _rows_of(code: str) -> list[int]:
    return [i for i, t in enumerate(_TRIPLES) if t[1] == code]


def _expect_allowed(scope, block) -> list[int]:
    gone = set(block.tolist())
    return [scope.start + o for o in range(scope.stop - scope.start) if o not in gone]


def test_at_l2_the_scope_of_each_state_is_exactly_its_table_rows_in_one_run() -> None:
    assert len(_CODES) == 51
    for code in _CODES:
        scope = locality().scope(code)
        assert list(range(scope.start, scope.stop)) == _rows_of(code)
    assert locality().scope("Texas") == locality().scope(" tx ") == locality().scope("TX")


@pytest.mark.parametrize("kept", ["TX", "RI", "DC", None, "Nowhere"])
def test_at_l3_the_index_map_gives_the_allowed_rows_in_order(kept: object) -> None:
    index = locality()
    scope = index.scope(kept)
    span = scope.stop - scope.start
    real = _TRIPLES[scope.start + span // 2]
    blocks = [
        np.empty(0, dtype=np.int64),
        index.block(scope, city=real[0], zip_code=real[2], keep=True),
        index.block(scope, state=real[1], city=real[0], keep=False),
        np.array([0, 1, span // 2, span - 1], dtype=np.int64),  # noncontiguous, both ends
        np.array([0, 1, 2], dtype=np.int64),
        np.array([span - 3, span - 2, span - 1], dtype=np.int64),
    ]
    for block in blocks:
        got = index.candidates(scope, block)
        assert got.size == span - block.size
        picked = got.rows(np.arange(got.size)).tolist()
        assert picked == _expect_allowed(scope, block)


def test_at_l3_a_state_scope_starts_after_row_zero() -> None:
    assert locality().scope("TX").start > 0


def test_at_l4_a_full_mask_excludes_the_source_state_even_with_a_null_city() -> None:
    index = locality()
    block = index.block(_WHOLE, state="Texas", keep=False)
    assert block.tolist() == [i for i in _rows_of("TX")]
    rows = index.candidates(_WHOLE, block).rows(np.arange(_WHOLE.stop - len(block)))
    assert all(_TRIPLES[r][1] != "TX" for r in rows.tolist())


def test_at_l4_a_full_mask_also_excludes_a_city_of_the_same_name_in_another_state() -> None:
    index = locality()
    block = index.block(_WHOLE, state="TX", city="Springfield", zip_code=None, keep=False)
    gone = {i for i, t in enumerate(_TRIPLES) if t[1] == "TX" or city_key(t[0]) == "springfield"}
    assert block.tolist() == sorted(gone)


def test_at_l4_a_kept_state_excludes_the_city_and_the_zip_inside_that_state() -> None:
    index = locality()
    scope = index.scope("TX")
    zip_code = next(t[2] for t in _TRIPLES if t[1] == "TX" and city_key(t[0]) != "austin")
    block = index.block(scope, city="AUSTIN ", zip_code=zip_code, keep=True)
    want = [
        i - scope.start
        for i in _rows_of("TX")
        if city_key(_TRIPLES[i][0]) == "austin" or _TRIPLES[i][2] == zip_code
    ]
    assert block.tolist() == want
    assert len(want) > 1


@pytest.mark.parametrize("kept", [None, "N/A", "Tex"])
def test_at_l4_a_null_or_unknown_kept_state_uses_the_whole_table(kept: object) -> None:
    index = locality()
    scope = index.scope(kept)
    assert scope == _WHOLE
    zip_code = next(t[2] for t in _TRIPLES if t[1] == "RI")
    block = index.block(scope, city="Austin", zip_code=zip_code, keep=True)
    want = [i for i, t in enumerate(_TRIPLES) if city_key(t[0]) == "austin" or t[2] == zip_code]
    assert block.tolist() == want
    assert {_TRIPLES[i][1] for i in want} >= {"TX", "RI"}


def test_at_l4_a_zip_that_reads_as_the_same_number_is_blocked() -> None:
    index = locality()
    row = next(t for t in _TRIPLES if t[2].startswith("0"))
    block = index.block(_WHOLE, zip_code=int(row[2]), keep=True)
    assert _TRIPLES.index(row) in block.tolist()


def test_at_l4_a_null_or_unknown_part_adds_nothing() -> None:
    index = locality()
    assert index.block(_WHOLE, city="No Such City", zip_code="00000", keep=True).size == 0
    assert index.block(_WHOLE, state="N/A", keep=False).size == 0
    assert index.block(_WHOLE, city=None, zip_code=None, keep=True).size == 0


def test_at_l5_is_table_row_covers_each_branch() -> None:
    index = locality()
    city, state, zip_code = next(t for t in _TRIPLES if t[1] == "TX")
    nc = next(t for t in _TRIPLES if t[1] == "NC")
    # No keep: the triple must be verbatim.
    assert index.is_table_row(city, state, zip_code)
    assert not index.is_table_row(city, "Texas", zip_code)
    assert not index.is_table_row(city, None, zip_code)
    # Keep with a state that normalizes to a code.
    assert index.is_table_row(city, "Texas", zip_code, keep=True)
    assert index.is_table_row(city, " tx ", zip_code, keep=True)
    assert not index.is_table_row(nc[0], "TX", nc[2], keep=True)
    # Keep with a null or unknown state: the (city, zip) pair of some row.
    for unknown in (None, "N/A", "Tex"):
        assert index.is_table_row(nc[0], unknown, nc[2], keep=True)
        assert not index.is_table_row(nc[0], unknown, zip_code, keep=True)


_SPELLINGS = [
    lambda code, name: code,
    lambda code, name: code.lower(),
    lambda code, name: f" {code} ",
    lambda code, name: name,
    lambda code, name: name.upper(),
]


@settings(max_examples=60, deadline=None)
@given(
    row=st.integers(0, len(_TRIPLES) - 1),
    spelling=st.integers(0, len(_SPELLINGS) - 1),
    index=st.integers(0, 10**6),
)
def test_at_l7_a_candidate_row_is_a_table_row_of_the_kept_state(
    row: int, spelling: int, index: int
) -> None:
    loc = locality()
    city, code, zip_code = _TRIPLES[row]
    name = loc.state_aliases and next(
        k for k, v in loc.state_aliases.items() if v == code and len(k) > 2
    )
    kept = _SPELLINGS[spelling](code, name)
    scope = loc.scope(kept)
    got = loc.candidates(scope, loc.block(scope, city=city, zip_code=zip_code, keep=True))
    if got.size == 0:
        return
    out = _TRIPLES[int(got.rows(np.array([index % got.size]))[0])]
    assert out[1] == code
    assert city_key(out[0]) != city_key(city)
    assert loc.is_table_row(out[0], kept, out[2], keep=True)


def test_a_state_split_into_two_runs_is_refused() -> None:
    triples = [("A", "XX", "11111"), ("B", "YY", "22222"), ("C", "XX", "33333")]
    with pytest.raises(ValueError, match="one run"):
        build_locality(triples, {})


def test_at_l9_kept_roles_reads_the_keep_key() -> None:
    assert kept_roles(()) == ()
    assert kept_roles((("other", 1),)) == ()
    assert kept_roles((("keep", []),)) == ()
    assert kept_roles((("keep", ["state"]),)) == ("state",)
    assert kept_roles({"keep": ("state", "state", 3)}) == ("state",)
    assert kept_roles({"keep": "state"}) == ()


def test_is_table_row_requires_text_cells() -> None:
    index = locality()
    city, state, zip_code = _TRIPLES[0]
    assert index.is_table_row(city, state, zip_code)
    for keep in (False, True):
        assert not index.is_table_row(city, state, int(zip_code), keep=keep)
        assert not index.is_table_row(city, 5, zip_code, keep=keep)
        assert not index.is_table_row(1, state, zip_code, keep=keep)


def test_the_cached_index_arrays_are_read_only() -> None:
    index = locality()
    arrays = [index.zips, *index.city_rows.values(), *index.zip_rows.values()]
    assert all(not a.flags.writeable for a in arrays)


def test_a_float16_source_blocks_the_zip_it_rounds_to() -> None:
    index = build_locality([("A", "NY", "10001")], {"ny": "NY"})
    source = np.float16(10000)
    own = own_value_rows(pd.Series([source], dtype=object), pd.Series(["10001"], dtype=object))
    assert bool(own[0]) is True
    assert index.block(index.scope(), zip_code=source).tolist() == [0]


_RI = locality().scope("RI")
_RI_ZIPS = [t[2] for t in _TRIPLES[_RI.start : _RI.stop]]


@settings(max_examples=60, deadline=None)
@given(
    base=st.sampled_from(_RI_ZIPS) | st.integers(0, 99999).map(lambda n: f"{n:05d}"),
    kind=st.sampled_from(["int", "float16", "float", "padded", "text", "bytes"]),
)
def test_the_zip_block_equals_a_full_own_value_scan(base: str, kind: str) -> None:
    source = {
        "int": int(base),
        "float16": np.float16(int(base)),
        "float": float(base),
        "padded": f"  {base} ",
        "text": base,
        "bytes": base.encode(),
    }[kind]
    drawn = pd.Series(_RI_ZIPS, dtype=object)
    full = own_value_rows(pd.Series([source] * len(drawn), dtype=object), drawn)
    got = locality().block(_RI, zip_code=source, keep=True)
    assert got.tolist() == np.flatnonzero(full).tolist()
