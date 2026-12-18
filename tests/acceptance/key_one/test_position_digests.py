"""KEY-ONE AT-E6, E7a, E7b, E11: shapes that keep their bytes when the `faker` default flips.

The digests in `_digests.py` were recorded on main before E3. Every test here must stay green
across E3; a red one means the flip changed output it should not touch.
"""

from __future__ import annotations

from pathlib import Path

from decoy_engine.config import PipelineConfig
from decoy_engine.secret_providers import secret_requirements_for_config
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


def test_one_sided_group_needs_no_secret_and_stays_positional() -> None:
    """AT-E11: members named only by a peer are position-mode, and the raw config needs no secret."""
    columns = d.one_sided_composite_columns()
    raw = {"tables": [{"name": "people", "columns": columns}]}
    assert secret_requirements_for_config(raw) == ()
    config = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {
            "people": {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}
        },
        "tables": [{"name": "people", "columns": columns}],
        "targets": {"people": {"type": "file", "format": "csv", "path": "out.csv"}},
    }
    dump = PipelineConfig.model_validate(config).model_dump()
    members = {c["name"]: c for c in dump["tables"][0]["columns"]}
    for name in ("first_name", "last_name", "email"):
        assert members[name]["deterministic"] is False
