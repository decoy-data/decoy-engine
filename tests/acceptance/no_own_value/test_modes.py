"""NO-OWN-VALUE S2-bind-computed: `unique`, `match_source_cardinality` and scale over a real pool.

AT-N8, N9, N11 and the pooled part of N12, through the public sampler.
"""

from __future__ import annotations

import pandas as pd
import pytest

from decoy_engine import reasons
from decoy_engine.generation.pool import CardinalityMode, PoolSampler
from decoy_engine.generation.pool._errors import GenerationError
from tests.acceptance.no_own_value._cases import (
    CANDIDATE_KEYS,
    COLUMN,
    NS,
    TABLE,
    own_cells,
    real_pool,
)

M = CardinalityMode
POOL = ["Ann", "Bob", "Cy", "Di", "Ed", "Flo"]


def _sample(values: list, source: list, mode: M, key: bytes, scale: float = 1.0) -> pd.Series:
    return PoolSampler().sample(
        real_pool(values),
        len(source),
        mode=mode,
        seed=key,
        source=pd.Series(source),
        namespace=NS,
        deterministic=True,
        scale=scale,
        table=TABLE,
        column=COLUMN,
    )


@pytest.mark.parametrize("mode", [M.UNIQUE, M.MATCH_SOURCE_CARDINALITY])
@pytest.mark.parametrize("sources", [["Ann", "Bob", "Cy"], ["Ann", "Bob", "Cy", "Di", "Ed", "Flo"]])
def test_at_n8_one_to_one_modes_never_deliver_the_source(mode: M, sources: list[str]) -> None:
    rows = [*sources, sources[0], None]
    series = pd.Series(rows)
    for key in CANDIDATE_KEYS[:60]:
        got = _sample(POOL, rows, mode, key)
        assert own_cells(series, got) == 0
        assert pd.isna(got.iloc[-1])
        assert got.iloc[0] == got.iloc[len(sources)]
        assert got.dropna().nunique() == len(sources)


def test_at_n8_composed_and_decomposed_spellings_get_one_allowed_name() -> None:
    pool = ["José", "Ana", "Luis"]
    composed, decomposed = "José", "José"
    for key in CANDIDATE_KEYS[:60]:
        for rows in ([composed, decomposed], [decomposed, composed]):
            got = _sample(pool, rows, M.UNIQUE, key)
            assert got.iloc[0] == got.iloc[1]
            assert got.iloc[0] in {"Ana", "Luis"}


@pytest.mark.parametrize("scale", [0.5, 2.0])
def test_at_n9_scale_modes_never_deliver_the_source(scale: float) -> None:
    rows = ["Ann", "Bob", "Cy", "Di"] * 3
    series = pd.Series(rows)
    delivered = 0
    for key in CANDIDATE_KEYS[:60]:
        try:
            got = _sample(POOL, rows, M.SCALE_SOURCE_CARDINALITY, key, scale)
        except GenerationError:
            continue
        delivered += 1
        assert own_cells(series, got) == 0
    assert delivered


def test_at_n11_a_pool_of_one_constant_refuses_before_output() -> None:
    with pytest.raises(GenerationError) as caught:
        _sample(["same"] * 100, ["x", "y"], M.REUSE, CANDIDATE_KEYS[0])
    assert caught.value.code == reasons.runtime.OWN_VALUE_NO_ALTERNATIVE
    assert "same" not in str(caught.value)


def test_at_n12_a_two_value_pool_over_its_own_values_is_a_forced_swap() -> None:
    with pytest.raises(GenerationError) as caught:
        _sample(["Y", "N"], ["Y", "N", "Y"], M.REUSE, CANDIDATE_KEYS[0])
    assert caught.value.code == reasons.runtime.OWN_VALUE_FORCED_SWAP
