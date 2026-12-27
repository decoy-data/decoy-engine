"""T5 to T8: the `ip_prefix` handler."""

from __future__ import annotations

import traceback
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine import KeyedStrategyRequiresSecret, run_pipeline
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._strategies._ip_prefix import _handler
from decoy_engine.execution._when_gate import run_with_when_gate
from decoy_engine.secret_providers._requirements import column_is_keyed
from tests.unit.email_mask.test_entries import _Unread
from tests.unit.ip_prefix import _run as r

SENTINEL = "203.0.113.77"
NOT_ADDRESS = "0.0.0.0"  # noqa: S104 - the written value, never bound to

# Addresses on both paths of both families, under and over the switch to the sorted table.
ADDRESSES = [
    *[f"10.1.{i}.{i}" for i in range(6)],
    "192.168.7.9",
    "::ffff:198.51.100.23",
    "2001:db8:12:3400::9",
    "2001:DB8:12::1",
    "::1",
    "255.255.255.255",
]
MALFORMED = ["198.051.100.23", " 10.0.0.1", "fe80::1%eth0", "10.0.0.0/24", "host.example", ""]


def _refused(values: Any, provider_config: dict[str, Any], **seed: Any) -> StrategyError:
    frame = pd.DataFrame({"a": values})
    before = frame.copy()
    with pytest.raises(StrategyError) as caught:
        r.SCALAR_HANDLERS["ip_prefix"].run(frame, "a", r.seed(provider_config, **seed), r.context())
    pd.testing.assert_frame_equal(frame, before)
    return caught.value


def _assert_value_free(error: BaseException, *values: str) -> None:
    text = "".join(traceback.format_exception(error)) + repr(error) + str(error.args)
    for value in (*values, repr(r.MASK_KEY), r.MASK_KEY.hex(), repr(r.ROOT), r.ROOT.hex()):
        assert value not in text
    assert error.__cause__ is None and error.__context__ is None


# --- T5 and T6: the faults the handler refuses with the plan checks off ---


@pytest.mark.parametrize(
    ("provider_config", "code"),
    [
        ({}, "ip_prefix_keep_invalid"),
        ({**r.KEEPS, "keep_bits_v4": 25}, "ip_prefix_keep_invalid"),
        ({**r.KEEPS, "keep_bits_v6": True}, "ip_prefix_keep_invalid"),
        ({**r.KEEPS, "keep": 16}, "ip_prefix_option_unknown"),
    ],
)
def test_a_bad_option_is_refused(provider_config: dict[str, Any], code: str) -> None:
    error = _refused([SENTINEL], provider_config)
    assert error.code == code
    _assert_value_free(error, SENTINEL)


def test_a_missing_namespace_is_refused() -> None:
    error = _refused([SENTINEL], r.KEEPS, namespace=None)
    assert error.code == "ip_prefix_requires_namespace"
    _assert_value_free(error, SENTINEL)


def test_the_dispatcher_refuses_a_key_shorter_than_the_mask_root() -> None:
    frame = pd.DataFrame({"a": [SENTINEL]})
    handler = r.SCALAR_HANDLERS["ip_prefix"]
    with pytest.raises(KeyedStrategyRequiresSecret):
        run_with_when_gate(handler, frame, "a", r.seed(r.KEEPS), r.context(b"short"))
    assert frame["a"].tolist() == [SENTINEL]


@pytest.mark.parametrize(
    "value",
    [3325256727, 1234.5, True, b"\xcb\x00qM", datetime(2001, 2, 3, 4, 5, 6), Decimal("9.75")],
    ids=lambda v: type(v).__name__,
)
def test_a_cell_that_is_not_text_is_refused_in_a_mixed_column(value: Any) -> None:
    error = _refused(pd.Series([SENTINEL, value], dtype=object), r.KEEPS)
    assert error.code == "ip_prefix_requires_text"
    _assert_value_free(error, SENTINEL, str(value))


def test_an_integer_column_is_refused_and_not_read_as_addresses() -> None:
    assert _refused(pd.Series([3325256727]), r.KEEPS).code == "ip_prefix_requires_text"


def test_the_malformed_count_is_exact_and_the_warning_holds_no_cell() -> None:
    out, warnings = r.run_column([*MALFORMED, SENTINEL, None, MALFORMED[0]])
    assert out[: len(MALFORMED)] == [NOT_ADDRESS] * len(MALFORMED)
    assert [w.code for w in warnings] == ["ip_prefix_malformed_values"]
    assert warnings[0].detail == {"malformed_count": len(MALFORMED) + 1}
    assert (warnings[0].provider, warnings[0].column) == ("ip_prefix", "a")
    assert "example" not in repr(warnings[0])


# --- T7: the secret ---


@pytest.mark.no_default_secret
@pytest.mark.parametrize("pre_ga", [True, False], ids=["pre_ga", "ga"])
def test_a_run_without_a_secret_is_refused_before_any_read(
    tmp_path: Path, pre_ga: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("decoy_engine.release.is_pre_ga", lambda: pre_ga)
    config, _ = r.single_table([SENTINEL], tmp_path)
    entered: list[str] = []
    handler = type(r.SCALAR_HANDLERS["ip_prefix"])
    monkeypatch.setattr(handler, "run", lambda *a, **k: entered.append("run"))
    with pytest.raises(KeyedStrategyRequiresSecret):
        run_pipeline(config, _Unread(), engine_version="t", auto_chunk=False)
    assert entered == []


def test_the_strategy_is_keyed() -> None:
    assert column_is_keyed("ip_prefix", deterministic=False, vault=False, provider_config={})


# --- T8: determinism and keying ---


def test_the_pipeline_output_equals_the_oracle(tmp_path: Path) -> None:
    values = [*ADDRESSES, None, *MALFORMED, ADDRESSES[0]]
    want = [None if v is None else NOT_ADDRESS if v in MALFORMED else r.oracle(v) for v in values]
    assert r.run_single(values, tmp_path).column("ip").to_pylist() == want
    assert r.run_single(values, tmp_path).column("ip").to_pylist() == want


def test_neither_label_is_utf8_text() -> None:
    for label in (_handler.KEY_LABEL, _handler.TABLE_LABEL):
        with pytest.raises(UnicodeDecodeError):
            label.decode("utf-8")
