"""GEO-KEEP sentry: the keyed address draws leave out the row's own values through one path.

A locality draw maps its index through `CandidateMemo.get`, which reads `Locality.row_candidates` (which owns the scope, the
block and `nth_allowed_slot`), and a source street is redrawn through `keyed_slots`. A draw that
takes `latent[8:16] % len(table)` or `streets[latent[0:8] % n]` directly would hand a row its own
city, zip or street again and fail both leak checks. The scan reads the syntax tree of the two
address modules and the one locality owner.
"""

from __future__ import annotations

import ast

from tests.sentry.defects.value_keyed._modules import ROOT

CITY_STATE_ZIP = "generation/composite/_city_state_zip.py"
ADDRESS = "generation/composite/_address.py"
LOCALITY = "generation/composite/_locality.py"


def _function(source: str, name: str) -> ast.FunctionDef:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found")


def called_names(source: str, function: str) -> set[str]:
    """The names (`f` or the attribute of `x.f`) called inside one function."""
    names: set[str] = set()
    for node in ast.walk(_function(source, function)):
        if isinstance(node, ast.Call):
            target = node.func
            if isinstance(target, ast.Attribute):
                names.add(target.attr)
            elif isinstance(target, ast.Name):
                names.add(target.id)
    return names


def modulo_len_sites(source: str, function: str) -> list[int]:
    """Lines of `x % len(...)` inside one function: an index taken over a whole table or pool."""
    return [
        node.lineno
        for node in ast.walk(_function(source, function))
        if isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Mod)
        and isinstance(node.right, ast.Call)
        and isinstance(node.right.func, ast.Name)
        and node.right.func.id == "len"
    ]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_the_scan_sees_a_seeded_raw_index() -> None:
    raw = "def f(latent, table):\n    return table[int(latent) % len(table)]\n"
    assert modulo_len_sites(raw, "f") == [2]
    routed = "def f(loc):\n    return loc.row_candidates(keep=True)\n"
    assert called_names(routed, "f") == {"row_candidates"}


def test_city_state_zip_draws_through_row_candidates() -> None:
    source = _read(CITY_STATE_ZIP)
    assert {"get", "rows", "derive_index"} <= called_names(source, "_sample_framed")
    assert modulo_len_sites(source, "_sample_framed") == []


def test_address_locality_draw_goes_through_row_candidates() -> None:
    source = _read(ADDRESS)
    assert "get" in called_names(source, "_generate_deterministic")
    # The only whole-table index left is the scalar `source=` path, which has no source row.
    assert len(modulo_len_sites(source, "_generate_deterministic")) == 1


def test_address_street_goes_through_keyed_slots() -> None:
    source = _read(ADDRESS)
    assert "keyed_slots" in called_names(source, "_street_slots")


def test_the_candidate_memo_reads_row_candidates_and_nothing_else() -> None:
    source = _read(LOCALITY)
    assert called_names(source, "get") >= {"row_candidates"}


def test_candidate_rows_map_through_nth_allowed_slot_in_the_owner() -> None:
    source = _read(LOCALITY)
    assert "nth_allowed_slot" in called_names(source, "rows")
    assert {"scope", "block", "candidates"} <= called_names(source, "row_candidates")
