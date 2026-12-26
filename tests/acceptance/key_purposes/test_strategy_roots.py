"""A strategy derives from its own root; `hash` derives from the mask root."""

from __future__ import annotations

import datetime
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.determinism import (
    STRATEGY_NAMES,
    STRATEGY_ROOT_SALT,
    derive,
    strategy_root,
)
from decoy_engine.determinism._hkdf import hkdf_sha256
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._strategies.nested._handler import run_rule_child
from decoy_engine.execution._when_gate import run_with_when_gate
from decoy_engine.execution.keys import strategy_context, strategy_key
from decoy_engine.execution.native._operator_params import BucketizeParams, FpeParams
from decoy_engine.execution.native._operator_step import run_kernel_step
from decoy_engine.execution.out_of_core._mask import mask_batch, mask_column, mask_table
from decoy_engine.kernel import canonicalize_derive_source
from decoy_engine.keyprovider import KeyedStrategyRequiresSecret
from decoy_engine.transforms import fpe as fpe_module
from tests.acceptance.key_purposes._run import MASK_ROOT, end_state, run
from tests.parity._d1a_hash_data import chain_plan
from tests.parity._d1b1_bucket_data import bucket_seed

NAMESPACE = "shared"
NAMES = ["alice", "bob", "carol", "dave"]
CARDS = ["4111111111", "5500005555", "3400000000", "6011000990"]
DATES = ["2020-01-10", "2021-03-04", "1999-12-31", "2020-02-01"]
FPE = {
    "name": "card",
    "strategy": "fpe",
    "namespace": NAMESPACE,
    "provider_config": {"charset": "digits"},
}
SHIFT = {"min_days": -300, "max_days": 300, "date_format": "%Y-%m-%d"}
SHORT = b"12345678"


def test_a_hash_token_is_derived_from_the_mask_root(tmp_path: Path) -> None:
    column = {"name": "name", "strategy": "hash", "namespace": NAMESPACE}
    out = run(tmp_path, {"t": (pa.table({"name": NAMES}), [column])}).outputs["t"]
    expected = [
        derive(MASK_ROOT, NAMESPACE, canonicalize_derive_source(value)).hex() for value in NAMES
    ]
    assert out.column("name").to_pylist() == expected
    # One token as a literal, so a change to `derive` or to the canonical bytes shows.
    assert expected[0] == "e070232297b4631dff668fb56ce703b4f634bb314520c04bff33a74b414080f1"


def test_the_fpe_key_is_derived_from_the_fpe_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = strategy_root(MASK_ROOT, "fpe")
    assert root != MASK_ROOT
    keys: set[bytes] = set()
    real = fpe_module.fpe_encrypt_value

    def spy(value: str, key: bytes, *args: Any, **kwargs: Any) -> str:
        keys.add(key)
        return real(value, key, *args, **kwargs)

    monkeypatch.setitem(sys.modules, "decoy_engine_native", None)  # the Python reference
    monkeypatch.setattr("decoy_engine.execution._strategies._fpe.fpe_encrypt_value", spy)
    run(tmp_path, {"t": (pa.table({"card": CARDS}), [FPE])})
    assert keys == {derive(root, NAMESPACE, fpe_module.FF1_KEY_LABEL)}


@pytest.mark.xfail(strict=True, reason="date_shift derives on the mask root")
@pytest.mark.parametrize("group_by", [True, False])
def test_a_date_shift_offset_is_derived_from_the_date_shift_root(
    group_by: bool, tmp_path: Path
) -> None:
    root = strategy_root(MASK_ROOT, "date_shift")
    assert root != MASK_ROOT
    config = dict(SHIFT, group_by="anchor") if group_by else SHIFT
    anchors = ["p1", "p2", "p3", "p4"] if group_by else DATES
    table = pa.table({"anchor": anchors, "day": DATES})
    columns = [
        {"name": "anchor", "strategy": "passthrough"},
        {
            "name": "day",
            "strategy": "date_shift",
            "namespace": NAMESPACE,
            "provider_config": config,
        },
    ]
    out = run(tmp_path, {"t": (table, columns)}).outputs["t"]
    expected = []
    for anchor, source in zip(anchors, DATES, strict=True):
        draw = derive(root, NAMESPACE, canonicalize_derive_source(anchor))
        offset = -300 + int.from_bytes(draw[:8], "big") % 601
        moved = datetime.date.fromisoformat(source) + datetime.timedelta(days=offset)
        expected.append(moved.isoformat())
    assert [str(value)[:10] for value in out.column("day").to_pylist()] == expected


def test_a_strategy_root_is_hkdf_of_the_mask_root_under_its_own_salt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    end_state(monkeypatch)
    assert strategy_root(MASK_ROOT, "fpe") == hkdf_sha256(
        ikm=MASK_ROOT, salt=STRATEGY_ROOT_SALT, info=b"mask-strategy/fpe/v1", length=32
    )
    assert strategy_root(MASK_ROOT, "<composite>") == hkdf_sha256(
        ikm=MASK_ROOT, salt=STRATEGY_ROOT_SALT, info=b"mask-strategy/composite/v1", length=32
    )
    assert strategy_root(MASK_ROOT, "hash") == MASK_ROOT
    # A fixed vector: the salt, the label form and the HKDF are pinned by one literal.
    assert STRATEGY_ROOT_SALT == b"decoy-engine/strategy-root/v1"
    assert strategy_root(bytes(range(32)), "fpe").hex() == (
        "0d2d77b77d3975205141965a0defa807a68c16d776f38fc95ef4aca20309fd53"
    )
    roots = {strategy_root(MASK_ROOT, name) for name in STRATEGY_NAMES}
    assert len(roots) == len(STRATEGY_NAMES)


def test_a_name_that_is_not_a_strategy_has_no_root() -> None:
    with pytest.raises(ValueError, match="registered strategy"):
        strategy_root(MASK_ROOT, "fpe ")
    with pytest.raises(ValueError, match="32 bytes"):
        strategy_root(SHORT, "fpe")


# --- rule 2: when a root is made -----------------------------------------------------------


def _seed(strategy: str) -> Any:
    return SimpleNamespace(
        strategy=strategy,
        namespace=NAMESPACE,
        provider=None,
        deterministic=False,
        provider_config=(),
        when=None,
    )


def _context(mask_key: bytes) -> StrategyContext:
    return StrategyContext(
        registry=None,  # type: ignore[arg-type]
        pool_cache=None,  # type: ignore[arg-type]
        relationship_graph=None,  # type: ignore[arg-type]
        namespace_registry=None,  # type: ignore[arg-type]
        job_seed=SHORT,
        mask_key=mask_key,
    )


class _Handler:
    """Records the key each call was given."""

    name = "recorder"

    def __init__(self) -> None:
        self.keys: list[bytes] = []

    def run(self, df: pd.DataFrame, column: str, plan: Any, ctx: Any) -> tuple[pd.DataFrame, list]:
        self.keys.append(ctx.mask_key)
        return df, []


def _through_the_gate(strategy: str, key: bytes) -> list[bytes]:
    handler = _Handler()
    run_with_when_gate(handler, pd.DataFrame({"v": ["a"]}), "v", _seed(strategy), _context(key))
    return handler.keys


def _through_a_nested_leaf(strategy: str, key: bytes) -> list[bytes]:
    handler = _Handler()
    run_rule_child(handler, _seed(strategy), "v", _context(key), ["a"], [0], None)
    return handler.keys


def _through_mask_column(strategy: str, key: bytes) -> list[bytes]:
    mask_column(pa.array(["1234567890"]), _seed(strategy), key, column="v")
    return []


def _through_the_kernel_step(strategy: str, key: bytes) -> list[bytes]:
    params: Any = (
        FpeParams(NAMESPACE, "digits", True, False, None, None, "v")
        if strategy == "fpe"
        else BucketizeParams(10, "range", False)
    )
    values = ["1234567890"] if strategy == "fpe" else [12]
    run_kernel_step(params, pa.array(values), mask_key=key, native_threads=1)
    return []


SITES = {
    "when gate": _through_the_gate,
    "nested leaf": _through_a_nested_leaf,
    "mask_column": _through_mask_column,
    "kernel step": _through_the_kernel_step,
}
UNKEYED = {
    "when gate": "passthrough",
    "nested leaf": "passthrough",
    "mask_column": "passthrough",
    "kernel step": "bucketize",
}


@pytest.mark.parametrize("site", list(SITES))
def test_a_short_key_makes_no_root(site: str, monkeypatch: pytest.MonkeyPatch) -> None:
    end_state(monkeypatch)
    with pytest.raises(KeyedStrategyRequiresSecret):
        SITES[site]("fpe", SHORT)
    # An unkeyed column runs, with the bytes it was given.
    assert SITES[site](UNKEYED[site], SHORT) in ([SHORT], [])


@pytest.mark.parametrize("site", ["when gate", "nested leaf"])
def test_a_long_root_gives_a_32_byte_key(site: str, monkeypatch: pytest.MonkeyPatch) -> None:
    end_state(monkeypatch)
    root = bytes(range(64))
    [key] = SITES[site]("passthrough", root)
    assert len(key) == 32 and key == strategy_root(root, "passthrough")
    assert strategy_key(root, "hash", keyed=True, namespace=None) == root


def test_a_context_without_a_mask_root_is_an_error() -> None:
    class Bare:
        mask_key = MASK_ROOT

    with pytest.raises(AttributeError):
        strategy_context(Bare(), _seed("fpe"))


def test_an_empty_column_draws_nothing_and_one_row_without_a_key_is_refused() -> None:
    plan = chain_plan((("c", bucket_seed("month")),))
    empty = pa.record_batch([pa.array([], pa.string())], names=["c"])
    assert mask_batch(plan, "t", empty).num_rows == 0
    one = pa.record_batch([pa.array(["2024-02-01"])], names=["c"])
    with pytest.raises(KeyedStrategyRequiresSecret):
        mask_batch(plan, "t", one)
    with pytest.raises(KeyedStrategyRequiresSecret):
        mask_table(plan, "t", pa.Table.from_batches([one]), skip_columns=frozenset())
