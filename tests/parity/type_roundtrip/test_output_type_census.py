"""The published type of every census cell, pinned. A row whose shapes do not all publish one
type is listed in `tests/sentry/baselines/output-type-census.json` (a list that only shrinks), every
other row in `uniform_rows.json`. It pins what runs publish today, not which type is right. A row the
native companion changes carries a second token set in its reason, after `; with companion: `.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, get_args

import pytest

from decoy_engine.config._global_settings import GlobalSettings
from decoy_engine.config._tables import ColumnConfig, TableConfig
from decoy_engine.config._transforms import TransformOp
from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.execution.pipeline import _resident_fit
from decoy_engine.providers_v2 import get_default_registry
from tests.parity.type_roundtrip._census import (
    FULL_FRAME_MARK,
    TRANSFORMS,
    linked_config,
)
from tests.parity.type_roundtrip._census_groups import (
    GROUPS,
    LAYOUT_GROUPS,
    groups,
    row_keys,
    run_group,
)
from tests.unit.execution._auto_chunk_support import COMPANION_PRESENT

HERE = Path(__file__).resolve().parent
BASELINE = HERE.parents[1] / "sentry/baselines/output-type-census.json"
UNIFORM = HERE / "uniform_rows.json"
RETIRED_BY = "; retired by OUTPUT-SCHEMA"
WITH_COMPANION = "; with companion: "
# Keys no group sets, each measured once by changing it alone and seeing no published type move.
# The two sets after it belong to composite groups and generate tables, which have no census row.
UNMOVED_COLUMN_KEYS = {
    "allow_collisions",
    "backend_type",
    "backend_version",
    "cardinality_mode",
    "dtype",
    "error_policy",
    "pool_size",
    "scale",
    "sentinel_to_null",
    "vault",
}
COMPOSITE_COLUMN_KEYS = {"coherent_with"}
GENERATE_TABLE_KEYS = {"generate_columns", "row_count", "unique_together"}
UNMOVED_GLOBAL_KEYS = {
    "behavior_version",
    "categorical_retention_warn_threshold",
    "dp",
    "fidelity_warn_threshold",
    "freetext_advisory_min_avg_length",
    "freetext_advisory_min_distinctness",
    "mask_secret_ref",
    "on_pool_exhaustion",
    "post_validation",
    "reference_date",
    "unconfigured_column_policy",
}
# Ops no group runs: the config refuses dropping a column that has a strategy.
UNMEASURED_OPS = {"drop_column"}

GroupRows = tuple[str, dict[str, dict[str, str]], list[str]]


@pytest.fixture(scope="module", params=GROUPS)
def group_rows(request: pytest.FixtureRequest) -> GroupRows:
    # No kill ceiling means no resident-fit probe, which would spawn a child process per cell.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_resident_fit, "kill_ceiling", lambda: None)
        return (request.param, *run_group(request.param))


def _listed(group: str) -> dict[str, str]:
    entries = json.loads(BASELINE.read_text(encoding="utf-8"))["entries"]
    return {k: v["reason"] for k, v in entries.items() if k.startswith(f"{group}|")}


def _uniform(group: str) -> dict[str, str]:
    rows = json.loads(UNIFORM.read_text(encoding="utf-8"))
    return {k: v for k, v in rows.items() if k.startswith(f"{group}|")}


def token_set(tokens: dict[str, str]) -> str:
    return "; ".join(f"{shape}={token}" for shape, token in tokens.items())


def shape_dependent(tokens: dict[str, str]) -> bool:
    types = {t.removesuffix(FULL_FRAME_MARK) for t in tokens.values()}
    return len(types) > 1 or any(t.startswith("chunks:") for t in types)


def uniform_value(tokens: dict[str, str]) -> str:
    return next(iter(tokens.values())) if len(set(tokens.values())) == 1 else token_set(tokens)


def test_every_shape_dependent_row_is_listed_with_its_exact_tokens(group_rows: GroupRows) -> None:
    group, rows, _ = group_rows
    listed = _listed(group)
    dependent = {k for k, tokens in rows.items() if shape_dependent(tokens)}
    # A row the companion changes stays listed where this environment sees one type.
    two_sets = {k for k, reason in listed.items() if WITH_COMPANION in reason}
    assert sorted(dependent - set(listed)) == [], "an unlisted shape-dependent row"
    assert sorted(set(listed) - dependent - two_sets) == [], "a listed row now publishes one type"
    changed = {}
    for key, reason in listed.items():
        first, _, companion = reason.partition(WITH_COMPANION)
        observed = token_set(rows[key])
        if COMPANION_PRESENT and companion:
            if companion != observed:
                changed[key] = observed
        elif first != observed + RETIRED_BY:
            changed[key] = observed
    assert changed == {}, "a published type changed"


def test_every_other_row_has_its_pinned_token(group_rows: GroupRows) -> None:
    group, rows, _ = group_rows
    listed = _listed(group)
    observed = {k: uniform_value(tokens) for k, tokens in rows.items() if k not in listed}
    assert observed == _uniform(group)


def test_no_sibling_value_reaches_an_error_of_a_census_cell(group_rows: GroupRows) -> None:
    assert group_rows[2] == []


def test_the_census_covers_what_it_lists() -> None:
    built = groups()
    entries = json.loads(BASELINE.read_text(encoding="utf-8"))["entries"]
    uniform = json.loads(UNIFORM.read_text(encoding="utf-8"))
    every = [key for name, group in built.items() for key in row_keys(name, group)]
    assert set(entries) & set(uniform) == set()
    assert sorted(set(entries) | set(uniform)) == sorted(every)

    reasons = {}
    for name, group in built.items():
        one_set = "; ".join(f"{shape}=[^;]+" for shape in group.shapes)
        reasons[name] = re.compile(f"{one_set}{RETIRED_BY}({WITH_COMPANION}{one_set})?")
    bad = [k for k, v in entries.items() if not reasons[k.split("|")[0]].fullmatch(v["reason"])]
    assert bad == []

    assert set(built["matrix"].labels) >= set(SCALAR_HANDLERS)
    for name in LAYOUT_GROUPS:
        assert set(built[name].labels) == set(built["matrix"].labels)
        assert built[name].sources == built["matrix"].sources
    providers = get_default_registry().known_providers()
    assert set(built["provider"].labels) == {f"faker[{p}]" for p in providers}
    assert all(str(e.get("when", "")).strip() for e in built["gated"].labels.values())
    for label in built["linked"].labels:
        assert len(linked_config(label, Path())["relationships"]) == 1

    ops = {get_args(m.model_fields["op"].annotation)[0] for m in get_args(get_args(TransformOp)[0])}
    assert {op["op"] for op in TRANSFORMS.values()} | UNMEASURED_OPS == ops

    _assert_every_config_key_is_placed(built)


def _assert_every_config_key_is_placed(built: dict[str, Any]) -> None:
    read = {
        key
        for group in built.values()
        for label in group.labels
        for column in group.columns(label)
        for key in column
    }
    unread = UNMOVED_COLUMN_KEYS | COMPOSITE_COLUMN_KEYS
    assert read | unread == set(ColumnConfig.model_fields)
    assert read & unread == set()
    linked = linked_config(next(iter(built["linked"].labels)), Path())
    table_keys = {key for table in linked["tables"] for key in table} | {"transforms"}
    assert table_keys | GENERATE_TABLE_KEYS == set(TableConfig.model_fields)
    assert set(linked["global_settings"]) | UNMOVED_GLOBAL_KEYS == set(GlobalSettings.model_fields)
