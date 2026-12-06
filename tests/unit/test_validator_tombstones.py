"""EXPECT-OFF-ROUTE S3: the two reason codes that only a validator-driven route decline used are retired.

`route.validators_present` and `runtime.out_of_core_validators_not_admitted` stay resolvable so
persisted evidence reads, are marked deprecated and name the live sink reason as successor, and nothing under `src/` emits them.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from decoy_engine import reasons

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy_engine"
RETIRED = [("route", "validators_present"), ("runtime", "out_of_core_validators_not_admitted")]


@pytest.mark.parametrize(("namespace", "code"), RETIRED)
def test_a_retired_code_resolves_as_deprecated_and_names_its_successor(
    namespace: str, code: str
) -> None:
    spec = reasons.get(namespace, code)
    assert spec.deprecated_in is not None
    assert spec.replaced_by == ("route", "validators_need_transactional_sink")


@pytest.mark.parametrize(("namespace", "code"), RETIRED)
def test_nothing_under_src_emits_a_retired_code(namespace: str, code: str) -> None:
    symbol = code.upper()
    pattern = re.compile(rf"reasons\.{namespace}\.{symbol}\b|[\"']{code}[\"']")
    declarations = {SRC / "reasons" / namespace / "_retired.py"}
    offenders = [
        str(path.relative_to(SRC))
        for path in SRC.rglob("*.py")
        if path not in declarations and pattern.search(path.read_text())
    ]
    assert offenders == []
