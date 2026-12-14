"""AT-9, AT-11, AT-13, AT-14, AT-15: what a keyed or set-level rule refuses, and when."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine.determinism import DeterminismError, resolve_generation_seed, resolve_seed
from tests.acceptance.mask_value_keyed._cases import CASES, Case, case_params
from tests.acceptance.mask_value_keyed._delivery import refusal, run_case
from tests.acceptance.mask_value_keyed._expect import expect


def _code(exc: BaseException | None) -> str | None:
    return getattr(exc, "code", None)


@pytest.mark.no_default_secret
@pytest.mark.parametrize("case", case_params())
def test_at13_no_mask_secret_refuses_before_a_row_is_read(
    case: Case, request: pytest.FixtureRequest, tmp_path: Path
):
    exc = refusal(lambda: run_case(case, "whole", tmp_path, key_provider=None))
    expect(request, "AT-13", case.id)
    assert _code(exc) == "keyed_strategy_requires_secret", repr(exc)[:200]


def _write_false(columns: list[dict[str, Any]]) -> None:
    for col in columns:
        if col["name"] != "rid":
            col["deterministic"] = False


@pytest.mark.parametrize("case", case_params("R", "U", "M", "S-", "S+", "CP"))
def test_at14_deterministic_false_on_a_masking_faker_is_refused(
    case: Case, request: pytest.FixtureRequest, tmp_path: Path
):
    exc = refusal(lambda: run_case(case, "whole", tmp_path, mutate=_write_false))
    expect(request, "AT-14", case.id)
    assert _code(exc) == "faker_requires_value_key", repr(exc)[:200]


def _from_profile(columns: list[dict[str, Any]]) -> None:
    columns[1]["provider_config"]["from_profile"] = True


@pytest.mark.parametrize("case", case_params("CAT"))
def test_at14_from_profile_on_a_masking_categorical_is_refused(
    case: Case, request: pytest.FixtureRequest, tmp_path: Path
):
    exc = refusal(lambda: run_case(case, "whole", tmp_path, mutate=_from_profile))
    expect(request, "AT-14-profile", case.id)
    assert exc is not None, "the rule was delivered, not refused"


def test_at15_the_strict_resolver_never_takes_entropy():
    with pytest.raises(DeterminismError) as info:
        resolve_seed(None)
    assert info.value.code == reasons.runtime.SEED_REQUIRED
    assert resolve_generation_seed(None) == resolve_generation_seed(None) == b"\x00" * 8


def _pool_size(size: int):
    def apply(columns: list[dict[str, Any]]) -> None:
        columns[1]["pool_size"] = size

    return apply


@pytest.mark.parametrize("case", case_params("U", "M"))
def test_at9_a_pool_smaller_than_the_column_refuses_before_output(
    case: Case, request: pytest.FixtureRequest, tmp_path: Path
):
    keys, _ = CASES[case.id].keys("text", 40)
    exc = refusal(lambda: run_case(case, "whole", tmp_path, keys=keys, mutate=_pool_size(3)))
    expect(request, "AT-9", case.id)
    assert _code(exc) == "uniqueness_impossible", repr(exc)[:200]
    assert not any(k in str(exc) for k in keys[:5])  # counts only, never a source value


@pytest.mark.parametrize("case", case_params("S+"))
def test_at11_scale_that_cannot_hold_its_target_refuses(
    case: Case, request: pytest.FixtureRequest, tmp_path: Path
):
    keys, _ = case.keys("text", 20)
    exc = refusal(lambda: run_case(case, "whole", tmp_path, keys=keys, mutate=_pool_size(3)))
    expect(request, "AT-11", case.id)
    assert _code(exc) == "uniqueness_impossible", repr(exc)[:200]
