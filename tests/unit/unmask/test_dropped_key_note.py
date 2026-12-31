"""The vault's dropped-key note is said only of a column that kept a masked value."""

from __future__ import annotations

from pathlib import Path

from tests.unit.unmask._vault_cases import mask, unmask

_DROPPED = "vault dropped 1 ambiguous key"


def _column(name: str, strategy: str) -> dict[str, object]:
    return {"name": name, "strategy": strategy, "namespace": name, "vault": True}


def test_a_column_with_nothing_left_masked_does_not_name_the_dropped_keys(tmp_path: Path) -> None:
    """`b` redacts two sources to one masked value, so the vault drops that key."""
    data = {"a": ["u1", "u2"], "b": ["x1", "x2"]}
    run = mask(tmp_path, {"t": (data, [_column("a", "hash"), _column("b", "redact")])})
    reports = {r.column: r for r in unmask(run, vault_origin="stated").columns}
    assert reports["a"].left_masked == 0
    assert _DROPPED not in reports["a"].detail
    assert reports["b"].left_masked == 2
    assert _DROPPED in reports["b"].detail
