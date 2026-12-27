"""Sentry: every strategy a route can select has a root name, a label and a case."""

from __future__ import annotations

import re
import typing

import pytest

from decoy_engine.contracts.stability import DERIVATION_LABELS
from decoy_engine.determinism import ROOT_STRATEGIES, STRATEGY_NAMES, strategy_label
from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.execution.native._determinism_protocol import (
    DETERMINISTIC_NO_DRAW,
    MASK_STRATEGY_TO_SITE,
)
from decoy_engine.execution.native._operator_params import OperatorParams
from tests.acceptance.key_purposes._cases import CASES


def test_every_registered_strategy_has_a_root_name() -> None:
    assert {*SCALAR_HANDLERS, "<composite>", "<group>"} == STRATEGY_NAMES


def test_every_drawing_strategy_has_a_case() -> None:
    no_draw = {n for n, site in MASK_STRATEGY_TO_SITE.items() if site == DETERMINISTIC_NO_DRAW}
    assert set(CASES) == STRATEGY_NAMES - no_draw


def test_every_root_label_is_a_registered_derivation_label() -> None:
    assert {strategy_label(n) for n in STRATEGY_NAMES} <= set(DERIVATION_LABELS)


def test_every_native_step_names_its_strategy() -> None:
    """Each parameter class declares its strategy once; the resolver and the step read it there."""
    for params in typing.get_args(OperatorParams):
        stem = params.__name__.removesuffix("Params")
        assert params.strategy == re.sub(r"(?<!^)(?=[A-Z])", "_", stem).lower(), params
        assert params.strategy in STRATEGY_NAMES


@pytest.mark.xfail(strict=True, reason="strategies still derive on the mask root")
def test_root_strategies_is_hash_only() -> None:
    assert {"hash"} == ROOT_STRATEGIES
