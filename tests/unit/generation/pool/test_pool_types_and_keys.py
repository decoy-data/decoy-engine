"""GEN-STREAM-ALL S1b-B: group A and B Faker types pool, and key columns of those types do not.

A4 (width bound), A12 (key opt-out on every route), A14 (windowed decline), A3 (batch and route
invariance for the new types). Eligibility data itself is in `test_eligible_agreement.py`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.generation import _bounds, _faker_pool
from decoy_engine.generation._window_admission import (
    GenerationAdmissionError,
    classify_window_table,
)
from decoy_engine.generation.pool import (
    KEY_OPT_OUT_TYPES,
    POOL_ELIGIBLE_LOCALE_PAIRS,
    key_column_set,
)
from decoy_engine.generation.stream import _preflight
from decoy_engine.generation.synthesize import _generate_tables_from_config
from decoy_engine.generation.window import generate_rows
from tests.parity import _f0_fixtures as fx
from tests.parity._fr0_support import plan_of, prepared_config, run_resident, run_streamed
from tests.unit.generation.stream._support import table_digest

NEW_TYPES = frozenset(
    {
        "word",
        "sentence",
        "date_of_birth",
        "text",
        "paragraph",
        "email",
        "safe_email",
        "free_email",
        "company_email",
        "user_name",
        "phone_number",
        "url",
        "domain_name",
        "ipv4",
        "street_address",
        "address",
        "postcode",
        "zipcode",
    }
)
ROWS = 60_000
PARENT = "p"


def _keyed_cfg(faker_type: str, rows: int) -> dict[str, Any]:
    """`p.k` of `faker_type` is the target of a reference column, `p.o` is an ordinary column."""
    parent = fx.table(
        PARENT,
        rows,
        [
            {"name": "k", "type": "faker", "faker_type": faker_type},
            {"name": "o", "type": "faker", "faker_type": faker_type},
        ],
    )
    ref = {
        "name": "r",
        "type": "reference",
        "reference_table": PARENT,
        "reference_column": "k",
        "distribution": "random",
    }
    return fx.config([parent, fx.table("c", 10, [ref])])


def _single_column_cfg(cfg: dict[str, Any], column: str) -> dict[str, Any]:
    """The keyed fixture with only `column` left in the parent (the child still targets `k`)."""
    tables = []
    for t in cfg["tables"]:
        if t["name"] == PARENT:
            t = {**t, "generate_columns": [c for c in t["generate_columns"] if c["name"] == column]}
        tables.append(t)
    return {**cfg, "tables": tables}


def _ordinary_cfg(faker_type: str, rows: int) -> dict[str, Any]:
    col = {"name": "v", "type": "faker", "faker_type": faker_type}
    return fx.config([fx.table("t", rows, [col])])


@pytest.fixture
def low_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_faker_pool, "N_THRESHOLD", 100)


def _spy_pool_builds(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """`route:faker_type` of every pool built: pandas `build_and_sample`, streamed selector."""
    built: list[str] = []
    real_sample = _faker_pool.build_and_sample
    real_open = _faker_pool.open_pooled_selector

    def sample(**kwargs: Any) -> Any:
        built.append(f"pandas:{kwargs['faker_type']}")
        return real_sample(**kwargs)

    def opened(**kwargs: Any) -> Any:
        built.append(f"streamed:{kwargs['faker_type']}")
        return real_open(**kwargs)

    monkeypatch.setattr(_faker_pool, "build_and_sample", sample)
    monkeypatch.setattr(_faker_pool, "open_pooled_selector", opened)
    return built


def _run(route: str, cfg: dict[str, Any]) -> None:
    if route == "pandas":
        _generate_tables_from_config(prepared_config(cfg))
    else:
        run_resident(cfg)


# ---- A12: key opt-out --------------------------------------------------------------------------


@pytest.mark.parametrize("spelling", [{"faker_type": "email"}, {"faker_type": "word"}, {}])
def test_the_predicate_opts_out_a_new_type_key_only(spelling: dict[str, str]) -> None:
    """An omitted `faker_type` is `word` in generation, so it is a key opt-out type too."""
    key = frozenset({("t", "v")})
    col = {"name": "v", "type": "faker", **spelling}
    assert _faker_pool.pool_opted_out(col, table="t", key_columns=key) is True
    assert _faker_pool.pool_opted_out(col, table="t", key_columns=frozenset()) is False
    assert _faker_pool.pool_opted_out(col, table="u", key_columns=key) is False
    for legacy_or_pair in ("company", "bs"):
        other = {"name": "v", "type": "faker", "faker_type": legacy_or_pair}
        assert _faker_pool.pool_opted_out(other, table="t", key_columns=key) is False


@pytest.mark.parametrize("route", ["pandas", "streamed"])
def test_a_reference_target_without_faker_type_draws_per_row(
    route: str, low_threshold: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = _spy_pool_builds(monkeypatch)
    cfg = _keyed_cfg("word", 300)
    for t in cfg["tables"]:
        for c in t["generate_columns"]:
            if c.get("type") == "faker":
                del c["faker_type"]
    _run(route, cfg)
    assert built == [f"{route}:word"]  # the ordinary column only


def test_unique_opts_out_in_the_shared_predicate() -> None:
    col = {"name": "v", "type": "faker", "faker_type": "email", "unique": True}
    assert _faker_pool.pool_opted_out(col, table="t", key_columns=frozenset()) is True


def test_the_key_opt_out_types_are_the_new_types() -> None:
    assert NEW_TYPES == KEY_OPT_OUT_TYPES


@pytest.mark.parametrize("route", ["pandas", "streamed"])
def test_a_reference_target_draws_per_row_and_an_ordinary_column_pools(
    route: str, low_threshold: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = _spy_pool_builds(monkeypatch)
    _run(route, _keyed_cfg("email", 300))
    assert built == [f"{route}:email"]  # the ordinary column only, not the target


@pytest.mark.parametrize("route", ["pandas", "streamed"])
def test_the_key_opt_out_does_not_cover_a_legacy_ten_target(
    route: str, low_threshold: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = _spy_pool_builds(monkeypatch)
    _run(route, _keyed_cfg("company", 300))
    assert built == [f"{route}:company"] * 2


def test_preflight_charges_only_the_ordinary_column() -> None:
    config = prepared_config(_keyed_cfg("email", ROWS))
    table = next(t for t in config["tables"] if t["name"] == PARENT)
    keys = key_column_set(config["tables"]).opt_out
    assert keys == {(PARENT, "k")}
    assert [c["name"] for c in _preflight._pooled_columns(table, None, keys)] == ["o"]
    assert [c["name"] for c in _preflight._pooled_columns(table, None, frozenset())] == ["k", "o"]


def test_preflight_pool_term_skips_the_reference_target() -> None:
    """The run-level figure: one pool less for a table whose email is a reference target."""
    bounds = {(PARENT, "k"): 320, (PARENT, "o"): 320}

    def pool_charge(cfg: dict[str, Any]) -> int:
        tables = prepared_config(cfg)["tables"]
        return _preflight._preflight(tables, bounds, lambda t: 1, None).stage_peak

    keyed = _keyed_cfg("email", ROWS)
    unkeyed = {**keyed, "tables": [t for t in keyed["tables"] if t["name"] == PARENT]}
    assert pool_charge(keyed) < pool_charge(unkeyed)


def test_preflight_still_charges_a_company_target() -> None:
    config = prepared_config(_keyed_cfg("company", ROWS))
    table = next(t for t in config["tables"] if t["name"] == PARENT)
    keys = key_column_set(config["tables"]).opt_out
    assert [c["name"] for c in _preflight._pooled_columns(table, None, keys)] == ["k", "o"]


def _verdict(faker_type: str, column: str) -> Any:
    cfg = prepared_config(_single_column_cfg(_keyed_cfg(faker_type, ROWS), column))
    return classify_window_table(cfg, PARENT, statistical_specs={})


def test_window_admission_serves_the_email_target() -> None:
    assert _verdict("email", "k").is_class_a


def test_window_admission_declines_the_ordinary_email_and_the_company_target() -> None:
    assert _verdict("email", "o").class_b_reasons == (("o", "pooled_faker"),)
    assert _verdict("company", "k").class_b_reasons == (("k", "pooled_faker"),)


# ---- A14: windowed decline ---------------------------------------------------------------------


@pytest.mark.parametrize("faker_type", ["email", "word", "date_of_birth", "ipv4"])
def test_generate_rows_serves_below_the_threshold_and_refuses_above(faker_type: str) -> None:
    below = plan_of(_ordinary_cfg(faker_type, _faker_pool.N_THRESHOLD - 1))
    assert generate_rows(below, table="t", offset=0, count=5, seed=1).rows_emitted == 5
    above = plan_of(_ordinary_cfg(faker_type, ROWS))
    with pytest.raises(GenerationAdmissionError) as err:
        generate_rows(above, table="t", offset=0, count=5, seed=1)
    assert err.value.code == "generation_not_class_a"
    assert "v:pooled_faker" in str(err.value)


def test_generate_rows_serves_a_reference_target_email_at_60000_rows() -> None:
    plan = plan_of(_single_column_cfg(_keyed_cfg("email", ROWS), "k"))
    assert generate_rows(plan, table=PARENT, offset=0, count=5, seed=1).rows_emitted == 5


def test_generate_rows_refuses_a_legacy_ten_column_at_100_rows() -> None:
    """S1b-C: a legacy-ten column pools at any row count, so the window read declines it."""
    plan = plan_of(_ordinary_cfg("first_name", 100))
    with pytest.raises(GenerationAdmissionError) as err:
        generate_rows(plan, table="t", offset=0, count=5, seed=1)
    assert err.value.code == "generation_not_class_a"
    assert "v:pooled_faker" in str(err.value)


def test_generate_rows_refuses_a_zero_row_legacy_ten_table() -> None:
    """The window refusal holds at a declared row count of 0; an empty table is not Class A."""
    plan = plan_of(_ordinary_cfg("city", 0))
    with pytest.raises(GenerationAdmissionError) as err:
        generate_rows(plan, table="t", offset=0, count=1, seed=1)
    assert err.value.code == "generation_not_class_a"
    assert "v:pooled_faker" in str(err.value)


def test_an_empty_full_run_builds_no_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[int] = []
    real = _faker_pool.build_pool_values
    monkeypatch.setattr(
        _faker_pool, "build_pool_values", lambda *a, **k: built.append(1) or real(*a, **k)
    )
    assert run_resident(_ordinary_cfg("city", 0))["t"].num_rows == 0
    assert built == []


# ---- A4: width bound ---------------------------------------------------------------------------


def test_every_eligible_type_has_a_cap() -> None:
    eligible = {t for t, _ in POOL_ELIGIBLE_LOCALE_PAIRS} | _faker_pool.POOL_ELIGIBLE_FAKER_TYPES
    assert sorted(t for t in eligible if t not in _bounds.FAKER_VALUE_CAPS) == []


@pytest.mark.parametrize(("faker_type", "cap"), [("free_email", 320), ("domain_name", 256)])
def test_the_two_new_caps(faker_type: str, cap: int) -> None:
    assert _bounds.FAKER_VALUE_CAPS[faker_type] == cap


# ---- A3: batch and route invariance ------------------------------------------------------------


@pytest.mark.parametrize("faker_type", ["email", "word", "date_of_birth", "zipcode"])
@pytest.mark.parametrize("rows", [1, 10_001, 60_000])
def test_new_types_are_batch_and_route_invariant(
    faker_type: str, rows: int, tmp_path: Path
) -> None:
    cfg = _ordinary_cfg(faker_type, rows)
    reference = table_digest(run_resident(cfg, batch_rows=rows)["t"])
    for batch in (7, 4096):
        assert table_digest(run_resident(cfg, batch_rows=batch)["t"]) == reference
    _, sunk = run_streamed(cfg, tmp_path / "out", batch_rows=4096)
    assert table_digest(sunk["t"]) == reference
