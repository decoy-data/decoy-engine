"""F31 AC0a: the public strict entry. The CLI turns the strict checks on in its tests with it."""

from __future__ import annotations

import multiprocessing
import os
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor

import pytest

from decoy_engine import _safe_text
from decoy_engine._safe_text import WITHHELD, SafeText, _mint, register_mint_callers
from decoy_engine.safe_output import strict_checks, strict_checks_enabled


@pytest.fixture
def non_strict() -> Iterator[None]:
    """The autouse fixture turns strict on; these cases start from the production state."""
    previous = _safe_text._set_strict(False)
    yield
    _safe_text._set_strict(previous)


def _bad_build() -> object:
    return SafeText.const(None)  # type: ignore[arg-type]


def test_s1_the_block_turns_strict_on_and_restores_it(non_strict: None) -> None:
    assert strict_checks_enabled() is False
    with strict_checks():
        assert strict_checks_enabled() is True
        with pytest.raises(TypeError):
            _bad_build()
    assert strict_checks_enabled() is False
    assert _bad_build() is WITHHELD


def test_s2_a_nested_block_restores_the_outer_state(non_strict: None) -> None:
    with strict_checks():
        with strict_checks():
            assert strict_checks_enabled() is True
        assert strict_checks_enabled() is True
    assert strict_checks_enabled() is False


def test_s3_an_exception_in_the_block_still_restores(non_strict: None) -> None:
    with pytest.raises(RuntimeError):
        with strict_checks():
            raise RuntimeError("boom")
    assert strict_checks_enabled() is False


def test_s4_both_names_are_public() -> None:
    from decoy_engine import safe_output

    assert {"strict_checks", "strict_checks_enabled"} <= set(safe_output.__all__)
    assert callable(safe_output.strict_checks)
    assert callable(safe_output.strict_checks_enabled)


def _worker_enabled() -> bool:
    return strict_checks_enabled()


@pytest.mark.parametrize("method", ["fork", "spawn"])
def test_s5_a_worker_started_inside_the_block_is_not_strict(method: str, non_strict: None) -> None:
    if method not in multiprocessing.get_all_start_methods():
        pytest.skip(f"{method} is not available here")
    ctx = multiprocessing.get_context(method)
    with strict_checks():
        assert strict_checks_enabled() is True
        with ProcessPoolExecutor(max_workers=1, mp_context=ctx) as pool:
            assert pool.submit(_worker_enabled).result() is False


def test_r1_the_registrar_is_decoy_safe_slots(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _mint._CLI_REGISTRAR == "decoy._safe_slots"
    key = "decoy.cli.fixture:shown"
    with pytest.raises(ValueError, match="registrar"):
        register_mint_callers({key})  # this module is not the registrar
    _mint._reset_mint_registry_for_tests()
    try:
        _mint.register({key}, "decoy._safe_slots")
        assert _mint.registered_keys() == {key}
        _mint._reset_mint_registry_for_tests()
        with pytest.raises(ValueError, match="registrar"):
            _mint.register({key}, "decoy.cli._mint_callers")
    finally:
        _mint._reset_mint_registry_for_tests()


def test_s6_a_child_that_leaves_an_inherited_block_stays_non_strict(non_strict: None) -> None:
    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("fork is not available here")
    with strict_checks():
        with strict_checks():
            pid = os.fork()
        if pid == 0:  # the child unwinds the inner block it inherited
            os._exit(int(strict_checks_enabled()))
        _, status = os.waitpid(pid, 0)
        assert os.waitstatus_to_exitcode(status) == 0
        assert strict_checks_enabled() is True
