"""A linked job's capacity refusal can only come from `fk_capacity_refusal`.

`ExecutionError` refuses the factory-only codes unless the call carries a seal that only the
factory passes. So no alias, local, import rename or subclass can build one, and this test needs
no scan of how a code is spelled. It checks the seal, who holds it, and the code set.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from decoy_engine import reasons
from decoy_engine._execution_error import _FACTORY_ONLY_CODES, ExecutionError
from decoy_engine.execution._errors import (
    PricedCapacity,
    QuarantineError,
    RowThresholdCapacity,
    StrategyError,
    UnpricedCapacity,
    fk_capacity_refusal,
)
from decoy_engine.execution.capacity import _ROUTING_REJECT_CODES as _ROUTING_CODES
from decoy_engine.execution.physical import _reasons as physical

SRC = Path(__file__).parents[2] / "src" / "decoy_engine"
_OOM = reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED
_ESTIMATED = reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED
_ALIASES = {_OOM: physical.EXC_FK_FULL_FRAME_OOM_RISK_REJECTED}
_ALIASES[_ESTIMATED] = physical.EXC_FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED


def _builders() -> list[object]:
    return [
        lambda code: ExecutionError(code=code),
        lambda code: StrategyError(code=code, strategy="s"),
        lambda code: QuarantineError(code=code),
    ]


@pytest.mark.parametrize("code", sorted(_FACTORY_ONLY_CODES))
@pytest.mark.parametrize("build", _builders())
def test_a_factory_only_code_is_refused_in_every_spelling(code: str, build) -> None:
    for spelling in (code, str(code), _ALIASES.get(code, code)):
        with pytest.raises(TypeError) as err:
            build(spelling)
        assert str(code) not in str(err.value)


def test_a_code_outside_the_set_still_constructs() -> None:
    assert ExecutionError(code=reasons.runtime.CYCLIC_WORK_ORDERING).code
    # An unregistered token still constructs; the code becomes the registered fallback.
    assert ExecutionError(code="customer_code_123").code == reasons.decoy.UNREGISTERED_REASON


@pytest.mark.parametrize(
    "case",
    [
        UnpricedCapacity(_OOM, "lazy_transform"),
        UnpricedCapacity(_OOM, "byte_estimate"),
        RowThresholdCapacity(5, 4, "exact"),
        RowThresholdCapacity(5, 4, "estimated"),
        PricedCapacity(1, 2, 3, 4, "full_frame"),
        PricedCapacity(1, 1, 3, 4, "sequential"),
    ],
)
def test_the_factory_builds_each_case(case: object) -> None:
    err = fk_capacity_refusal(case, sequential_reason="generate_plus_mask", ooc_code=None)  # type: ignore[arg-type]
    assert isinstance(err, ExecutionError)
    assert err.code in _FACTORY_ONLY_CODES


def test_only_the_error_module_and_the_factory_hold_the_seal() -> None:
    holders = {
        path.relative_to(SRC).as_posix()
        for path in SRC.rglob("*.py")
        if re.search(r"\b_CAPACITY_SEAL\b", path.read_text(encoding="utf-8"))
    }
    assert holders == {"_execution_error.py", "execution/_errors.py"}
    source = (SRC / "execution" / "_errors.py").read_text(encoding="utf-8")
    factory = next(
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.FunctionDef) and n.name == "fk_capacity_refusal"
    )
    span = range(factory.lineno, (factory.end_lineno or factory.lineno) + 1)
    for number, line in enumerate(source.splitlines(), start=1):
        if re.search(r"\b_CAPACITY_SEAL\b", line):
            assert number in span or line.startswith("from decoy_engine._execution_error import")


def test_the_routing_reject_codes_are_all_factory_only() -> None:
    assert _ROUTING_CODES <= _FACTORY_ONLY_CODES
