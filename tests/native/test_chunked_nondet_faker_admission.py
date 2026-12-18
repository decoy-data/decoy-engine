"""C5b-ii acceptance: the chunked veto for set-level faker modes, `when:` and closed routes.

Every non-composite masking faker is value-keyed since MASK-VALUE-KEYED S2, and a written
`deterministic: false` is refused at validation, so the position-keyed stage-A cases of this file
had no config left that reaches them and were removed. What stays is the veto for the set-level
modes (`unique`, `match_source_cardinality`, `scale_source_cardinality`), which need the whole
distinct set and so never run chunked.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_mask_chunked, run_mask_pipeline_chunked
from decoy_engine.execution._chunked import (
    _conditional_admission_failures,
    check_chunked_compatibility,
)
from decoy_engine.execution.native import _chunked_entry
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.providers_v2 import get_default_registry
from tests._declared_schema import chunked_entry_kwargs
from tests.native._b8_support import (
    run_one,
)
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    NEEDS_COMPANION,
    TABLE,
    force_whole_oracle,
    key_provider,
    split,
)
from tests.native._chunked_faker_support import (
    make_config,
    passthrough,
    source,
)


@pytest.fixture(autouse=True)
def _whole_oracle(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests pin the whole-table oracle route's admission and parity. The mixed route has
    its own tests in `test_mixed_chunked.py`."""
    force_whole_oracle(monkeypatch)


VETO = "chunked_strategy_conditions_unmet"
_REG = get_default_registry()


def _check(columns: list[dict[str, Any]]) -> None:
    check_chunked_compatibility(make_config(columns), table=TABLE, registry=_REG)


def _code(columns: list[dict[str, Any]]) -> str | None:
    try:
        _check(columns)
    except PlanCompileError as exc:
        return exc.code
    return None


def _set_level(mode: str) -> dict[str, Any]:
    return {
        "name": "f",
        "strategy": "faker",
        "provider": "person_first_name",
        "namespace": "ns_f",
        "pool_size": 400,
        "cardinality_mode": mode,
    }


_SET_LEVEL_MODES = ["unique", "match_source_cardinality", "scale_source_cardinality"]


@pytest.mark.parametrize("mode", _SET_LEVEL_MODES)
def test_the_set_level_modes_keep_their_rejection_text(mode: str) -> None:
    failures = _conditional_admission_failures(
        make_config([_set_level(mode)])["tables"][0]["columns"][0]
    )
    assert any("requires cardinality_mode absent or 'reuse'" in f for f in failures)


@pytest.mark.parametrize("entry", ["run_mask_chunked", "run_mask_pipeline_chunked"])
@pytest.mark.parametrize("mode", _SET_LEVEL_MODES)
def test_a_set_level_mode_fails_before_any_chunk_and_never_reaches_the_oracle(
    entry: str, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    oracle_calls: list[int] = []
    real = _chunked_entry._oracle_route

    def counting(*a: Any, **k: Any) -> Any:
        oracle_calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(_chunked_entry, "_oracle_route", counting)
    consumed: list[int] = []

    def stream() -> Iterator[pa.Table]:
        for chunk in split(source(["a", "b", "c", "a"]), 2):
            consumed.append(1)
            yield chunk

    run = run_mask_chunked if entry == "run_mask_chunked" else run_mask_pipeline_chunked
    config = make_config([_set_level(mode), passthrough("p")])
    with pytest.raises(PlanCompileError) as info:
        list(
            run(
                config,
                stream(),
                table=TABLE,
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
                **chunked_entry_kwargs(run, config, TABLE),
            )
        )
    assert info.value.code == VETO
    assert consumed == [] and oracle_calls == []


@pytest.mark.parametrize(
    "entry",
    [
        {
            "name": "f",
            "strategy": "faker",
            "provider": "person_first_name",
            "deterministic": True,
            "namespace": "ns",
            "pool_size": 40,
        },
        {"name": "f", "strategy": "nested", "provider": "person_first_name"},
        {
            "name": "f",
            "strategy": "faker",
            "provider": "composite_person",
            "deterministic": False,
            "pool_size": 40,
        },
        {"name": "f", "strategy": "hash", "namespace": "ns"},
    ],
    ids=["deterministic", "nested", "composite", "other_strategy"],
)
def test_the_predicate_declines_deterministic_nested_composite_and_other_strategies(
    entry: dict[str, Any],
) -> None:
    from decoy_engine.execution.native._faker_positional_admission import (
        positional_faker_config_of_entry,
    )

    assert positional_faker_config_of_entry(entry) is None


# ---------------------------------------------------------------------------
# 5. Fails closed at the veto: names the missing input, never reaches the oracle.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 6. Leg selection does not crash (C1b-ii lesson).
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 6c. Non-allowlisted providers stay whole-frame (Codex round 2).
# ---------------------------------------------------------------------------


class _IntAdapter:
    """A poolable adapter whose pool values are integers, not strings."""

    backend_type = "test_int"
    backend_version = "1"

    def __init__(self, provider: str) -> None:
        self._provider = provider

    def generate(self, provider: str, *, spec: Any, source_value: bytes | None = None) -> Any:
        return 7

    def generate_batch(self, provider: str, *, spec: Any, count: int) -> list[int]:
        return list(range(100, 100 + count))

    def capability_matrix(self, provider: str) -> Any:
        return get_default_registry().get_capabilities(self._provider)


def _override(provider: str) -> Any:
    default = get_default_registry()
    return default.override(provider, _IntAdapter(provider), default.get_capabilities(provider))


# ---------------------------------------------------------------------------
# 6d. An allowlisted name overridden with non-string pool values fails closed on every path.
# ---------------------------------------------------------------------------


_STRINGS = ["a", "b", None, "c", "d", "e"]


@NEEDS_COMPANION
def test_a_deterministic_faker_with_the_override_keeps_its_downgrade() -> None:
    from tests.native._chunked_entry_support import faker_col

    run = run_one(
        make_config([faker_col("f")]),
        split(pa.table({"f": pa.array(_STRINGS, pa.string())}), 2),
        registry=_override("person_first_name"),
    )
    assert run.ev[0].native_admitted is False
    assert run.ev[0].reroute_reason == "faker_provider_output_not_string:f:person_first_name"


# ---------------------------------------------------------------------------
# 7. `when:` is rejected on the chunked route.
# ---------------------------------------------------------------------------


def test_a_deterministic_faker_with_when_is_unaffected() -> None:
    from tests.native._chunked_entry_support import faker_col

    assert _code([{**faker_col("f"), "when": "p > 1"}, passthrough("p")]) is None


def test_the_when_gate_ignores_a_non_faker_column() -> None:
    from decoy_engine.execution.native._faker_positional_admission import (
        reject_nondeterministic_faker_when,
    )

    cfg = {"columns": [{"name": "c", "strategy": "hash", "when": "p > 1", "namespace": "n"}]}
    reject_nondeterministic_faker_when(cfg, table=TABLE)


# ---------------------------------------------------------------------------
# 8. FK, both orientations tested separately.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 11. The unified binding admits it; the out-of-core route stays closed.
# ---------------------------------------------------------------------------


def test_the_out_of_core_veto_is_unchanged() -> None:
    from decoy_engine.execution._runner import build_work_list, order_work
    from decoy_engine.execution.out_of_core._compat import check_out_of_core_compatibility
    from tests.unit.execution import test_faker_positional_nondet as base

    plan, graph = base._fk_plan(base._seed(namespace="ns", deterministic=False))
    work = order_work(build_work_list(plan, _REG), graph)
    compat = check_out_of_core_compatibility(plan, work, graph)
    assert not compat.accepted
    assert {r.code for r in compat.rejections} == {"out_of_core_faker_pool_unsupported"}
