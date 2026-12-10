"""KEY-ONE AT-E6, E7a, E7b, E11: shapes that keep their bytes when the `faker` default flips.

The digests in `_digests.py` were recorded on main before E3. Every test here must stay green
across E3; a red one means the flip changed output it should not touch.
"""

from __future__ import annotations

from pathlib import Path

from tests.acceptance.key_one import _digests as d


def test_position_mode_k_is_unchanged(tmp_path: Path) -> None:
    """AT-E6: `deterministic: false` on both rules keeps the position draw, with no secret."""
    assert d.output_digest(d.position_k_columns(), d.PEOPLE, tmp_path) == d.POSITION_K


def test_unique_keeps_its_meaning(tmp_path: Path) -> None:
    """AT-E7a: `unique` with no flag stays a whole-column position draw."""
    assert d.output_digest(d.unique_columns(), d.PEOPLE, tmp_path) == d.UNIQUE


def test_match_source_cardinality_keeps_its_meaning(tmp_path: Path) -> None:
    """AT-E7b: `match_source_cardinality` with no flag stays on the seed."""
    columns = d.cardinality_columns("match_source_cardinality")
    assert d.output_digest(columns, d.PEOPLE, tmp_path) == d.MATCH


def test_scale_source_cardinality_keeps_its_meaning(tmp_path: Path) -> None:
    """AT-E7b: `scale_source_cardinality` with no flag stays on the seed."""
    columns = d.cardinality_columns("scale_source_cardinality", scale=0.5)
    assert d.output_digest(columns, d.PEOPLE, tmp_path) == d.SCALE


def test_composite_group_keeps_the_position_default(tmp_path: Path) -> None:
    """AT-E11: a `coherent_with` group with no flag is not value-keyed."""
    assert d.output_digest(d.composite_columns(), d.COMPOSITE_TABLE, tmp_path) == d.COMPOSITE


def test_nested_faker_child_keeps_the_position_default(tmp_path: Path) -> None:
    """AT-E11: a `nested` rule with a `faker` child and no flag is not value-keyed."""
    assert d.output_digest(d.nested_columns(), d.NESTED_TABLE, tmp_path) == d.NESTED
