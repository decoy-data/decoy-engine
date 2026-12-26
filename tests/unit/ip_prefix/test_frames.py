"""The `ip_prefix` handler over whole frames: nulls, keying, the catalog row and work counts."""

from __future__ import annotations

import ipaddress
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine.execution._strategies import strategy_catalog
from decoy_engine.execution._strategies._ip_prefix import _handler, _host_order
from tests.unit.ip_prefix import _run as r
from tests.unit.ip_prefix.test_handler import ADDRESSES, MALFORMED, NOT_ADDRESS, SENTINEL


@pytest.mark.parametrize("dtype", ["float64", "object", "datetime64[ns]", "Int64"])
def test_an_all_null_column_of_any_dtype_passes(dtype: str) -> None:
    frame = pd.DataFrame({"a": pd.Series([None, None], dtype=dtype)})
    handler = r.SCALAR_HANDLERS["ip_prefix"]
    out, warnings = handler.run(frame.copy(), "a", r.seed(r.KEEPS), r.context())
    pd.testing.assert_frame_equal(out, frame)
    assert warnings == []


@pytest.mark.parametrize(
    "null", [None, float("nan"), pd.NA, pd.NaT], ids=["none", "nan", "na", "nat"]
)
def test_a_null_of_each_kind_stays_null_and_is_not_counted(null: Any) -> None:
    out, warnings = r.run_column([SENTINEL, null])
    assert out[1] is None
    assert warnings == []


def test_a_str_subclass_is_masked_as_its_characters() -> None:
    cells = [SENTINEL, "not an address", "2001:db8::1"]
    subclass, _ = r.run_column(pd.Series([np.str_(c) for c in cells], dtype=object))
    assert subclass == r.run_column(cells)[0]


def test_dictionary_encoded_text_is_masked_to_plain_text() -> None:
    out, _ = r.run_column(pd.Series([SENTINEL, None, SENTINEL], dtype="category"))
    assert out == [r.oracle(SENTINEL), None, r.oracle(SENTINEL)]


def test_no_log_record_of_a_run_holds_a_cell(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    r.run_single([SENTINEL, "zq-not-an-address"], tmp_path)
    assert SENTINEL not in caplog.text and "zq-not" not in caplog.text


def test_no_cell_is_written_as_its_source_and_the_prefix_is_kept() -> None:
    cells = [*ADDRESSES, *MALFORMED, NOT_ADDRESS, "::", "2001:DB8::1"]
    out, _ = r.run_column(cells)
    for source, written in zip(cells, out, strict=True):
        assert written != source
        if source in MALFORMED:
            continue
        a, b = ipaddress.ip_address(source), ipaddress.ip_address(written)
        a = getattr(a, "ipv4_mapped", None) or a
        network = ipaddress.ip_network(f"{a}/{16 if a.version == 4 else 48}", strict=False)
        assert b in network and b != a


def test_another_namespace_or_key_changes_the_outputs() -> None:
    cells = [f"10.1.{i}.1" for i in range(50)]
    base, _ = r.run_column(cells)
    for other, _warnings in (
        r.run_column(cells, namespace="other"),
        r.run_column(cells, mask_key=bytes(range(32))),
    ):
        assert sum(a == b for a, b in zip(base, other, strict=True)) < 3


@pytest.mark.parametrize("template", ["10.{}.{}.7", "2001:db8:{:x}:{:x}::7"])
def test_ten_thousand_addresses_give_ten_thousand_outputs(template: str) -> None:
    cells = [template.format(i // 100, i % 100) for i in range(10_000)]
    out, _ = r.run_column(cells)
    assert len(set(out)) == 10_000


def test_two_columns_with_equal_rules_agree_cell_by_cell(tmp_path: Path) -> None:
    columns = [r.column("source_ip"), r.column("target_ip")]
    out = r.run_single(ADDRESSES, tmp_path, columns)
    assert out.column("source_ip").to_pylist() == out.column("target_ip").to_pylist()


# --- T9: the catalog row ---


def test_the_catalog_row_is_not_offered_in_the_wizard() -> None:
    row = next(info for info in strategy_catalog() if info.name == "ip_prefix")
    assert not row.offer_in_wizard and not row.join_safe and row.namespace_required
    assert [(o.name, o.wire_type, o.required, o.example) for o in row.options] == [
        ("keep_bits_v4", "int", True, 16),
        ("keep_bits_v6", "int", True, 48),
    ]


def test_no_shipped_config_names_the_strategy_and_the_detector_default_stays() -> None:
    root = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
    shipped = list(root.rglob("*.y*ml"))
    assert shipped
    assert [p.name for p in shipped if "ip_prefix" in p.read_text(encoding="utf-8")] == []


# --- T15: work follows distinct addresses and prefixes ---


def _counts(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    counts = {"table_next": 0, "fpe_encrypt_value": 0, "fpe_decrypt_value": 0}
    for module, name in (
        (_handler, "table_next"),
        (_host_order, "fpe_encrypt_value"),
        (_host_order, "fpe_decrypt_value"),
    ):
        real = getattr(module, name)

        def record(*args: Any, _name: str = name, _real: Any = real, **kwargs: Any) -> Any:
            counts[_name] += 1
            return _real(*args, **kwargs)

        monkeypatch.setattr(module, name, record)
    return counts


@pytest.mark.parametrize("rows", [100, 100_000])
def test_a_frame_costs_by_prefix_and_distinct_address(
    rows: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    counts = _counts(monkeypatch)
    # 60 IPv4 addresses in 3 prefixes, 40 IPv6 addresses.
    distinct = [f"10.{i % 3}.0.{i}" for i in range(60)] + [f"2001:db8::{i:x}" for i in range(40)]
    r.run_column([distinct[i % 100] for i in range(rows)])
    assert counts == {"table_next": 3, "fpe_encrypt_value": 40, "fpe_decrypt_value": 40}
