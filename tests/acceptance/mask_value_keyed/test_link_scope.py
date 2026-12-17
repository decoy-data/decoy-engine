"""AT-16: link by kind. Two columns of one provider with no namespace share a fake for a value.

The plan's two-table cells run here on two columns of one table: the namespace rule reads the
column's provider and pool fields, not its table, so the column pair exercises the same resolver.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from tests.acceptance.mask_value_keyed._cases import CASES, Case, Target
from tests.acceptance.mask_value_keyed._delivery import run_case
from tests.acceptance.mask_value_keyed._expect import expect

KEYS = [f"Zq{i:04d}k" for i in range(6)]


def _pair(**rule_b: Any) -> tuple[Case, Any]:
    base = CASES["R"]

    def build(_tmp: Path) -> list[dict[str, Any]]:
        rule = {"strategy": "faker", "provider": "person_first_name"}
        return [{"name": "v", **rule}, {"name": "w", **rule, **rule_b}]

    two = replace(
        base,
        id="R-pair",
        build=build,
        source=lambda keys: {"v": pa.array(list(keys)), "w": pa.array(list(keys))},
        targets=(Target("v"), Target("w")),
    )
    return two, None


def _same(delivered: Any) -> bool:
    return delivered.values(Target("v")) == delivered.values(Target("w"))


def test_at16a_two_columns_of_one_kind_agree(request: pytest.FixtureRequest, tmp_path: Path):
    case, _ = _pair()
    delivered = run_case(case, "whole", tmp_path, keys=KEYS)
    expect(request, "AT-16a", "R")
    assert _same(delivered)


def test_at16c_a_written_namespace_does_not_link(tmp_path: Path):
    case, _ = _pair(namespace="elsewhere")
    delivered = run_case(case, "whole", tmp_path, keys=KEYS)
    assert not _same(delivered)


@pytest.mark.parametrize("change", [{"pool_size": 500}, {"provider_config": {"locale": "en_GB"}}])
def test_at16e_different_pool_settings_do_not_link(change: dict[str, Any], tmp_path: Path):
    case, _ = _pair(**change)
    delivered = run_case(case, "whole", tmp_path, keys=KEYS)
    assert not _same(delivered)
