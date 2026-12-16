"""One capacity decision for both profiled compile checks.

A profile counts raw distinct values of the whole column. The sampler counts the distinct keys
(`faker_key_bytes`) of the rows a rule selects. A compile check may refuse only when the profile
count also bounds that key count from below: an ungated rule over a column whose equal keys are equal
values (integer, float, boolean). A `when:`-gated rule and a text column (a composed and a
decomposed accent are two strings and one key) defer to the sampler.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import pytest

from decoy_engine._capacity.profiled import profile_proves_keyed_overflow
from decoy_engine.generation.pool import PoolCapacityError, check_pool_capacity_pre_flight
from decoy_engine.generation.pool._modes._value_keyed_modes import distinct_sources
from decoy_engine.plan._checks import check_basic_uniqueness_pre_flight
from decoy_engine.profile import ColumnProfile, Profile, TableProfile

CHECKS = [
    pytest.param(check_basic_uniqueness_pre_flight, id="basic_uniqueness"),
    pytest.param(check_pool_capacity_pre_flight, id="pool_capacity"),
]
COMPOSED = "é"
DECOMPOSED = "é"


def _profile(dtype: str, distinct: int) -> Profile:
    return Profile(
        schema_version=1,
        tables=(
            TableProfile(
                name="t",
                row_count=distinct * 4,
                columns=(
                    ColumnProfile(
                        name="c",
                        dtype=dtype,
                        row_count=distinct * 4,
                        null_count=0,
                        distinct_count=distinct,
                        sampled=False,
                        is_candidate_key_sampled=False,
                        declared_pk=False,
                        is_fk=False,
                        fk_target=None,
                        pii_class=None,
                    ),
                ),
            ),
        ),
        relationships=(),
        profiled_at=datetime(2026, 5, 27, 0, 0, 0),
        decoy_engine_version="0.1.0",
    )


def _config(pool_size: int, **extra: Any) -> dict[str, Any]:
    column = {
        "name": "c",
        "strategy": "faker",
        "provider": "person_first_name",
        "backend_type": "pool",
        "cardinality_mode": "unique",
        "pool_size": pool_size,
        **extra,
    }
    return {"tables": [{"name": "t", "columns": [column]}]}


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize("dtype", ["int64", "Int64", "float64", "bool"])
def test_an_ungated_value_keyed_column_over_its_pool_still_refuses(check: Any, dtype: str) -> None:
    with pytest.raises(PoolCapacityError) as info:
        check(_config(2), _profile(dtype, 3))
    assert info.value.code == "uniqueness_impossible"


@pytest.mark.parametrize("check", CHECKS)
def test_a_gated_rule_that_selects_a_subset_defers(check: Any) -> None:
    # Three distinct values in the column, one selected by the gate: a pool of two fits.
    check(_config(2, when="k == 'a'"), _profile("int64", 3))


@pytest.mark.parametrize("check", CHECKS)
def test_composed_and_decomposed_forms_are_one_key_and_defer(check: Any) -> None:
    # The profile reads two strings; the sampler keys them as one, so a one-value pool fits.
    assert len(distinct_sources(pd.Series([COMPOSED, DECOMPOSED, COMPOSED])).key_bytes) == 1
    check(_config(1), _profile("object", 2))


@pytest.mark.parametrize("check", CHECKS)
def test_a_text_column_over_its_pool_defers_to_the_sampler(check: Any) -> None:
    check(_config(2), _profile("object", 50))


def test_no_profile_defers() -> None:
    check_pool_capacity_pre_flight(_config(1), _profile("int64", 50), no_profile=True)


def test_the_two_checks_share_one_decision() -> None:
    entry = _config(2)["tables"][0]["columns"][0]
    kwargs: dict[str, Any] = {"distinct_count": 3, "pool_size": 2}
    assert profile_proves_keyed_overflow(entry, dtype="int64", gated=False, **kwargs)
    assert not profile_proves_keyed_overflow(entry, dtype="int64", gated=True, **kwargs)
    assert not profile_proves_keyed_overflow(entry, dtype="object", gated=False, **kwargs)
