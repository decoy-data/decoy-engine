"""KEY-ONE AT-E6, E7a, E7b, E11: output digests of the faker shapes the S2 slice moved.

The digests in `_digests.py` were first recorded on main before E3 and re-recorded for S2, when
`unique`, `match_source_cardinality`, scale and nested faker children became value-keyed, and again
for MASK-VALUE-KEYED S3 (2026-12-18), when the composite group became value-keyed on its whole
source tuple.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.secret_providers import secret_requirements_for_config
from tests.acceptance.key_one import _digests as d


def test_position_mode_on_a_faker_is_refused(tmp_path: Path) -> None:
    """AT-E6 (S2): `deterministic: false` on a faker outside a group refuses at validation."""
    with pytest.raises(ValueError, match="faker_requires_value_key"):
        d.output_digest(d.position_k_columns(), d.PEOPLE, tmp_path)


def test_unique_is_keyed_one_to_one(tmp_path: Path) -> None:
    """AT-E7a (S2): `unique` with no flag is value-keyed; the digest is the S2 recording."""
    assert d.output_digest(d.unique_columns(), d.PEOPLE, tmp_path) == d.UNIQUE


def test_match_source_cardinality_is_keyed_one_to_one(tmp_path: Path) -> None:
    """AT-E7b (S2)."""
    columns = d.cardinality_columns("match_source_cardinality")
    assert d.output_digest(columns, d.PEOPLE, tmp_path) == d.MATCH


def test_scale_source_cardinality_is_keyed(tmp_path: Path) -> None:
    """AT-E7b (S2): scale 2 keeps the keyed draws; scale below 1 refuses a realistic pool."""
    columns = d.cardinality_columns("scale_source_cardinality", scale=2)
    assert d.output_digest(columns, d.PEOPLE, tmp_path) == d.SCALE


def test_composite_group_is_keyed_on_the_whole_tuple(tmp_path: Path) -> None:
    """AT-E11 (S3): a `coherent_with` group with no flag is value-keyed; the digest is the S3
    recording, made with the fixed test secret."""
    assert d.output_digest(d.composite_columns(), d.COMPOSITE_TABLE, tmp_path) == d.COMPOSITE


def test_nested_faker_child_is_value_keyed(tmp_path: Path) -> None:
    """AT-E11 (S2): a `nested` rule with a `faker` child is value-keyed."""
    assert d.output_digest(d.nested_columns(), d.NESTED_TABLE, tmp_path) == d.NESTED


def test_one_sided_group_needs_the_secret_and_is_value_keyed() -> None:
    """AT-E11 (S3): members named only by a peer are value-keyed too, so the raw config needs the
    secret and every member is stamped `deterministic: true` without a namespace of its own."""
    columns = d.one_sided_composite_columns()
    raw = {"tables": [{"name": "people", "columns": columns}]}
    assert secret_requirements_for_config(raw) != ()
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
        assert members[name]["deterministic"] is True
