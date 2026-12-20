"""A written default and an omitted one are the same setting: the scope and the bundle agree.

`composite_name_email` and `composite_person` default `email_format` and `domain_pool`. Two tables
that name no namespace link by kind, so a table that spells a default must land in the scope, and
draw the bundles, of a table that leaves it out.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.contracts.value_keyed import (
    COMPOSITE_DOMAIN_POOL_DEFAULT,
    COMPOSITE_EMAIL_FORMAT_DEFAULT,
)
from decoy_engine.relationships import build_namespace_registry
from tests.acceptance.mask_value_keyed._cases import CASES, MEMBERS, Target
from tests.acceptance.mask_value_keyed._delivery import Peer, run_case

_WRITTEN = [
    {"domain_pool": None},
    {"email_format": COMPOSITE_EMAIL_FORMAT_DEFAULT},
    {"domain_pool": list(COMPOSITE_DOMAIN_POOL_DEFAULT)},
    {
        "email_format": COMPOSITE_EMAIL_FORMAT_DEFAULT,
        "domain_pool": list(COMPOSITE_DOMAIN_POOL_DEFAULT),
    },
]


def _columns(config: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "name": m,
            "strategy": "faker",
            "provider": "composite_name_email",
            "provider_config": dict(config),
            "coherent_with": [x for x in MEMBERS if x != m],
        }
        for m in MEMBERS
    ]


def _source(keys: list[str]) -> pa.Table:
    return pa.table(
        {
            "rid": pa.array([f"r{i:03d}" for i in range(len(keys))]),
            "first_name": pa.array(keys),
            "last_name": pa.array([f"L{k}" for k in keys]),
            "email": pa.array([f"{k}@src.invalid" for k in keys]),
        }
    )


@pytest.mark.parametrize("written", _WRITTEN)
def test_the_scope_ignores_a_written_default(written: dict[str, Any]) -> None:
    raw = {
        "version": 2,
        "global_settings": {},
        "tables": [
            {"name": "orders", "columns": _columns({})},
            {"name": "members", "columns": _columns(written)},
        ],
    }
    registry = build_namespace_registry(raw, SimpleNamespace(relationships=()))
    omitted = registry.for_column("orders", tuple(sorted(MEMBERS)))
    spelled = registry.for_column("members", tuple(sorted(MEMBERS)))
    assert omitted is not None and omitted == spelled


@pytest.mark.parametrize("written", _WRITTEN)
def test_the_bundles_ignore_a_written_default(written: dict[str, Any], tmp_path: Path) -> None:
    keys = [f"Zq{i:04d}k" for i in range(5)]
    case = replace(
        CASES["CP"],
        id="CP-defaults",
        build=lambda _tmp: _columns({}),
    )
    table = _source(keys)
    peer = Peer(
        "members", _columns(written), _source(keys[::-1]), tuple(Target(m) for m in MEMBERS)
    )
    out = run_case(case, "whole", tmp_path, table=table, peer=peer, table_name="orders")

    def bundles(rows: dict[str, dict[str, Any]], source: pa.Table) -> dict[str, tuple[Any, ...]]:
        by_key = {}
        for i, rid in enumerate(source.column("rid").to_pylist()):
            by_key[source.column("first_name")[i].as_py()] = tuple(rows[rid][m] for m in MEMBERS)
        return by_key

    assert bundles(out.rows, table) == bundles(out.peer_rows, peer.table)
