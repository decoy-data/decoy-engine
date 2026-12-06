"""V3a controls for GEN-PER-COLUMN S0b: the whole-table column loop, pinned by output digest.

Each test drives `_generate_tables_from_config` directly, so the moved loop runs whatever route a
plan would take. The digests were recorded on main (7d411754a) before the loop moved and must not
change with it.
"""

from __future__ import annotations

from typing import Any

from decoy_engine.generation import _plan_entry
from decoy_engine.generation.composite import COMPOSITES
from decoy_engine.generation.synthesize import _generate_tables_from_config
from tests.parity._f0_canonical import table_fingerprint
from tests.parity._fr0_support import plan_of
from tests.unit.generation.unique._gu_e2_support import cfg, ref, seq_parent, table


def _digest(tables: list[dict[str, Any]]) -> dict[str, str]:
    prepared = _plan_entry._prepare(plan_of(cfg(tables)), "test")
    out = _generate_tables_from_config(prepared.config, **prepared.run_kwargs())
    return {name: table_fingerprint(t)["table"] for name, t in out.items()}


def test_unique_together_pair_digest() -> None:
    tables = [
        seq_parent("pa", 10),
        seq_parent("pb", 10),
        table("j", 30, [ref("a", "pa"), ref("b", "pb")], unique_together=[["a", "b"]]),
    ]
    assert _digest(tables) == PAIR


def test_provider_group_digest() -> None:
    cols = [
        {"name": f, "type": "provider", "provider": "composite_person", "field": f}
        for f in COMPOSITES["composite_person"].output_columns
    ]
    assert _digest([table("t", 12, cols)]) == GROUP


def test_formula_with_references_digest() -> None:
    cols = [
        {"name": "a", "type": "sequence", "start": 1, "step": 1},
        {"name": "label", "type": "formula", "formula": "a * 2", "references": ["a"]},
        {"name": "z", "type": "sequence", "start": 100, "step": 5},
    ]
    assert _digest([table("t", 8, cols)]) == FORMULA


PAIR = {
    "pa": "20392f5932dfc07b59984b8cd05891141b2a363a2de7911cde8792031081d2a4",
    "pb": "20392f5932dfc07b59984b8cd05891141b2a363a2de7911cde8792031081d2a4",
    "j": "d6f12606f7a7725d3fc245ca3d4eb1460a71dc500c6185ae2ccd6430c9b2d539",
}
GROUP = {"t": "f812f1ee07b4443c87d7b3af4f487d9c42cb180c4ddfb7145f069ba8f35a3f62"}
FORMULA = {"t": "be611d2204540bbf0864d5ca6e3b135fd6c556f13df1a5a98235eadee78d1c00"}
