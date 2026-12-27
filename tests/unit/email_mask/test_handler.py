"""The `email_mask` handler: its own refusals, value-free messages, the secret, keying."""

from __future__ import annotations

import traceback
import unicodedata
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine import KeyedStrategyRequiresSecret, run_pipeline
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._strategies import SCALAR_HANDLERS, strategy_catalog
from decoy_engine.execution._when_gate import run_with_when_gate
from decoy_engine.secret_providers._requirements import column_is_keyed
from tests.unit.email_mask import _run as r

SENTINEL = "zq-sentinel@secret-domain.example"


def _refused(values: Any, provider_config: dict[str, Any], **seed: Any) -> StrategyError:
    frame = pd.DataFrame({"e": values})
    before = frame.copy()
    with pytest.raises(StrategyError) as caught:
        r.handler().run(frame, "e", r.seed(provider_config, **seed), r.context())
    pd.testing.assert_frame_equal(frame, before)
    return caught.value


def _assert_value_free(error: BaseException, *values: str) -> None:
    text = "".join(traceback.format_exception(error)) + repr(error) + str(error.args)
    for value in values:
        assert value not in text
    assert error.__cause__ is None and error.__context__ is None


# --- the faults the handler refuses with the plan checks off ---


@pytest.mark.parametrize(
    ("provider_config", "code"),
    [
        ({}, "email_mask_keep_invalid"),
        ({"keep": "Domain"}, "email_mask_keep_invalid"),
        ({"keep": True}, "email_mask_keep_invalid"),
        ({"keep": "domain", "keep_domain": True}, "email_mask_option_unknown"),
        ({"other": "domain"}, "email_mask_option_unknown"),
    ],
)
def test_a_bad_option_is_refused(provider_config: dict[str, Any], code: str) -> None:
    error = _refused([SENTINEL], provider_config)
    assert error.code == code
    _assert_value_free(error, SENTINEL)


def test_a_missing_namespace_is_refused() -> None:
    error = _refused([SENTINEL], {"keep": "domain"}, namespace=None)
    assert error.code == "email_mask_requires_namespace"
    _assert_value_free(error, SENTINEL)


@pytest.mark.parametrize(
    "value",
    [987654321, 1234.5, True, b"zq-bytes@x.com", datetime(2001, 2, 3, 4, 5, 6), Decimal("9.75")],
    ids=lambda v: type(v).__name__,
)
def test_a_cell_that_is_not_text_is_refused_in_a_mixed_column(value: Any) -> None:
    error = _refused(pd.Series([SENTINEL, value], dtype=object), {"keep": "domain"})
    assert error.code == "email_mask_requires_text"
    _assert_value_free(error, SENTINEL, str(value))


@pytest.mark.parametrize(
    "series",
    [
        pd.Series([987654321, 987654321]),
        pd.Series([True, None], dtype="boolean"),
        pd.Series([datetime(2001, 2, 3), None]),
    ],
    ids=["int", "nullable_bool", "datetime"],
)
def test_a_typed_column_is_refused_by_its_cells(series: pd.Series) -> None:
    assert _refused(series, {"keep": "domain"}).code == "email_mask_requires_text"


@pytest.mark.parametrize("dtype", ["float64", "object", "datetime64[ns]", "boolean", "Int64"])
def test_an_all_null_column_of_any_dtype_stays_null(dtype: str) -> None:
    out, warnings = r.run_column(pd.Series([None, None], dtype=dtype))
    assert all(pd.isna(v) for v in out)
    assert warnings == []


def test_dictionary_encoded_text_is_masked_to_plain_text() -> None:
    out, _ = r.run_column(pd.Series(["a@acme.com", None, "a@acme.com"], dtype="category"))
    assert out == [f"{r.token('a@acme.com')}@acme.com", None, f"{r.token('a@acme.com')}@acme.com"]


@pytest.mark.parametrize(
    "null", [None, float("nan"), pd.NA, pd.NaT], ids=["none", "nan", "na", "nat"]
)
def test_a_null_of_each_kind_stays_null_and_is_not_counted(null: Any) -> None:
    out, warnings = r.run_column(["a@acme.com", null])
    assert out[1] is None
    assert warnings == []


def test_the_malformed_count_is_exact_and_the_warning_holds_no_cell() -> None:
    cells = [f"{SENTINEL}..", "zq-bare", "ok@acme.com", None, "zq-bare"]
    out, warnings = r.run_column(cells)
    assert [w.code for w in warnings] == ["email_mask_malformed_values"]
    assert warnings[0].detail == {"malformed_count": 3}
    assert (warnings[0].provider, warnings[0].column) == ("email_mask", "e")
    assert "zq-" not in repr(warnings[0])
    assert [v.rpartition("@")[2] if v else v for v in out] == [
        "unknown.invalid",
        "unknown.invalid",
        "acme.com",
        None,
        "unknown.invalid",
    ]


def test_well_formed_cells_give_no_warning() -> None:
    assert r.run_column(["a@acme.com", "b@gmail.com", None], "domain_class")[1] == []


# --- the mask secret ---


def test_the_dispatcher_refuses_a_key_shorter_than_the_mask_root() -> None:
    frame = pd.DataFrame({"e": [SENTINEL]})
    with pytest.raises(KeyedStrategyRequiresSecret) as caught:
        run_with_when_gate(
            r.handler(), frame, "e", r.seed({"keep": "domain"}), r.context((7).to_bytes(8, "big"))
        )
    assert caught.value.code == "keyed_strategy_requires_secret"
    assert frame["e"].tolist() == [SENTINEL]


def test_the_strategy_is_keyed() -> None:
    assert column_is_keyed("email_mask", deterministic=False, vault=False, provider_config={})


class _RecordingSources(dict):  # type: ignore[type-arg]
    """A sources mapping that records any read of a table."""

    reads: list[str]

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.reads = []

    def __getitem__(self, key: str) -> Any:
        self.reads.append(key)
        return super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        self.reads.append(key)
        return super().get(key, default)


@pytest.mark.no_default_secret
@pytest.mark.parametrize("pre_ga", [True, False], ids=["pre_ga", "ga"])
def test_a_run_without_a_secret_is_refused_before_any_read(
    tmp_path: Path, pre_ga: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("decoy_engine.release.is_pre_ga", lambda: pre_ga)
    cfg, source = r.single_table(["a@acme.com"], tmp_path)
    sources = _RecordingSources({"t": source})
    entered: list[str] = []
    monkeypatch.setattr(type(r.handler()), "run", lambda *a, **k: entered.append("run"))
    with pytest.raises(KeyedStrategyRequiresSecret):
        run_pipeline(cfg, sources=sources, engine_version=r.ENGINE_VERSION, auto_chunk=False)
    assert sources.reads == [] and entered == []


# --- determinism and keying ---


@pytest.mark.parametrize("keep", ["domain", "domain_class"])
def test_the_pipeline_output_equals_the_oracle(keep: str, tmp_path: Path) -> None:
    values = ["alice@acme.com", "Bob@Gmail.com", "alice@acme.com", None, "no-at-sign"]
    expected = {
        "domain": ["acme.com", "gmail.com", "acme.com", None, "unknown.invalid"],
        "domain_class": [
            "corporate.example",
            "gmail.com",
            "corporate.example",
            None,
            "unknown.invalid",
        ],
    }[keep]
    inputs = ["alice@acme.com", "Bob@gmail.com", "alice@acme.com", None, "no-at-sign"]
    want = [
        None if text is None else f"{r.token(text, keep)}@{domain}"
        for text, domain in zip(inputs, expected, strict=True)
    ]
    assert r.run_single(values, tmp_path, keep) == want
    assert r.run_single(values, tmp_path, keep) == want


def test_another_namespace_key_or_keep_changes_every_local_part() -> None:
    values = [f"user{i}@gmail.com" for i in range(50)]
    base, _ = r.run_column(values)
    for other, _warnings in (
        r.run_column(values, namespace="ns_other"),
        r.run_column(values, mask_key=r.OTHER_KEY),
        r.run_column(values, "domain_class"),
    ):
        assert not {v.split("@")[0] for v in base} & {v.split("@")[0] for v in other}


def test_the_local_part_is_not_a_prefix_of_the_hash_output() -> None:
    values = ["alice@acme.com", "Bob@Gmail.com"]
    out, _ = r.run_column(values)
    hashed, _ = SCALAR_HANDLERS["hash"].run(
        pd.DataFrame({"e": pd.Series(values, dtype=object)}),
        "e",
        replace(r.seed({}), strategy="hash"),
        r.context(),
    )
    for masked, digest in zip(out, hashed["e"].tolist(), strict=True):
        assert not str(digest).startswith(masked.split("@")[0])


def test_the_domain_case_folds_and_the_local_part_does_not() -> None:
    out, _ = r.run_column(["a@Acme.com", "a@acme.com", "Alice@x.com", "alice@x.com"])
    assert out[0] == out[1]
    assert out[2] != out[3]


def test_nfd_and_nfc_spellings_give_one_output() -> None:
    nfc = "\u00fc@acme.com"
    out, _ = r.run_column([unicodedata.normalize("NFD", nfc), nfc])
    assert out[0] == out[1] == f"{r.token(nfc)}@acme.com"


def test_one_local_part_at_two_domains_stays_distinct_in_class_mode() -> None:
    out, _ = r.run_column(["a@acme.com", "a@globex.com"], "domain_class")
    assert out[0] != out[1]


def test_ten_thousand_addresses_give_ten_thousand_outputs() -> None:
    out, _ = r.run_column([f"user{i}@acme.com" for i in range(10_000)])
    assert len(set(out)) == 10_000


# --- the catalog row ---


def test_the_catalog_row_is_not_offered_in_the_wizard() -> None:
    row = next(info for info in strategy_catalog() if info.name == "email_mask")
    assert not row.offer_in_wizard and not row.join_safe and row.namespace_required
    assert [(o.name, o.required, o.choices) for o in row.options] == [
        ("keep", True, ("domain", "domain_class"))
    ]


def test_no_shipped_config_names_the_strategy() -> None:
    root = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
    shipped = [p for p in root.rglob("*.y*ml")]
    assert shipped
    assert [p.name for p in shipped if "email_mask" in p.read_text(encoding="utf-8")] == []
