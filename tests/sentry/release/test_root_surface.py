"""24zj W0b: every name on the engine root has one recorded reason, and the reason is checkable.

The registry is `tests/sentry/baselines/root-surface.json`, a ratchet baseline: a new root name
needs a row here and a dated owner `approved_growth` decision in `sentry_registry.toml`. A
removal drops the row with no approval.
"""

from __future__ import annotations

import importlib
import inspect
from pathlib import Path

import pytest

import decoy_engine
from tests.sentry.layout import section
from tests.sentry.release import _root_surface as rs

CONTRACT = (Path(__file__).resolve().parents[3] / "docs" / "compatibility-contract.md").read_text(
    encoding="utf-8"
)
KEPT_KINDS = rs.KEPT_KINDS


def test_root_surface_has_a_reason_per_name() -> None:
    """AT-b1: a name added to the root with no row, or a row that outlives its name, fails."""
    rows, public = set(rs.root_surface()), set(decoy_engine.__all__)
    assert rows == public, (
        f"root names with no reason row: {sorted(public - rows)}; "
        f"rows with no root name: {sorted(rows - public)}"
    )


def test_root_attributes_equal_all() -> None:
    """AT-b2: a public binding on the root that is missing from `__all__` is the F9 pattern."""
    bound = {
        n
        for n in dir(decoy_engine)
        if not n.startswith("_") and not inspect.ismodule(getattr(decoy_engine, n))
    }
    public = set(decoy_engine.__all__)
    assert bound == public, (
        f"bound but not in __all__: {sorted(bound - public)}; "
        f"in __all__ but not bound: {sorted(public - bound)}"
    )


@pytest.mark.parametrize(
    "reason",
    [
        "cli:src/decoy/cli/run/_execute.py imported at src/decoy/cli/run/_execute.py:202",
        "platform:api/jobs/v2_runner.py imported at api/jobs/v2_runner.py:396",
        "type-of:decoy_engine.config._post_scan.PostScanConfig field type",
        "type-of:ProviderRegistry field in the type closure",
        "contract:§3.1 run-result write model",
        "pairs-with:profile_columns the one redacting writer",
        "pending:W2 moves to decoy_engine.sdk, which keeps it",
    ],
)
def test_parse_basis_accepts_the_grammar(reason: str) -> None:
    basis = rs.parse_basis(reason)
    assert basis.kind == reason.split(":", 1)[0]
    assert basis.target


@pytest.mark.parametrize(
    "reason",
    [
        "consumer:src/decoy/api.py imported at src/decoy/api.py:1",
        "cli:api/jobs/x.py wrong tree for the kind",
        "platform:src/decoy/api.py wrong tree for the kind",
        "contract:§9.1 no such contract section here",
        "pending:W1 slice outside the W2 to W7 range",
        "pending:W8 slice outside the W2 to W7 range",
        "pairs-with: empty target after the kind",
        "type-of:pathlib.Path a dotted target outside decoy_engine",
        "cli:src/decoy/jobs/.py no filename stem before the suffix",
        "platform:api/jobs/.py no filename stem before the suffix",
        "cli:src/decoy/api.py",
        "no basis token at all in this reason text",
        "",
    ],
)
def test_parse_basis_refuses_what_is_outside_the_grammar(reason: str) -> None:
    with pytest.raises(ValueError):
        rs.parse_basis(reason)


def _resolves(target: str) -> bool:
    if "." not in target:
        return target in decoy_engine.__all__
    module, _, attr = target.rpartition(".")
    try:
        return hasattr(importlib.import_module(module), attr)
    except ImportError:
        return False


def test_every_reason_has_a_valid_basis() -> None:
    """AT-b3: every reason parses, and what it names exists."""
    raw = rs.raw_reasons()
    assert raw, "the registry is empty"
    bases: dict[str, rs.Basis] = {}
    problems: list[str] = []
    for name, reason in raw.items():
        try:
            bases[name] = rs.parse_basis(reason)
        except ValueError as exc:
            problems.append(f"{name}: {exc}")
    for name, basis in bases.items():
        if basis.kind == "type-of" and not _resolves(basis.target):
            problems.append(f"{name}: type-of target {basis.target} does not resolve")
        if basis.kind == "pairs-with":
            partner = bases.get(basis.target)
            if partner is None or partner.kind in {"pending", "pairs-with"}:
                problems.append(f"{name}: pairs-with target {basis.target} is not a kept root name")
    assert not problems, "\n".join(problems)


def _contract_section(number: str) -> str:
    prefix = f"### {number} "
    heading = next(line for line in CONTRACT.splitlines() if line.startswith(prefix))
    return section(CONTRACT, heading)


def test_contract_reasons_are_named_in_their_section() -> None:
    """AT-b4: a `contract:` reason must cite a section that names the object in backticks."""
    missing = [
        f"{name} is not named as `{name}` in contract {basis.target[1:]}"
        for name, basis in rs.root_surface().items()
        if basis.kind == "contract" and f"`{name}`" not in _contract_section(basis.target[1:])
    ]
    assert not missing, "\n".join(missing)


def test_kept_starts_are_the_root_objects_of_kept_names() -> None:
    starts = rs.kept_starts()
    expected = {n for n, b in rs.root_surface().items() if b.kind in KEPT_KINDS}
    assert starts and set(starts) == expected
    assert all(starts[n] is getattr(decoy_engine, n) for n in starts)
