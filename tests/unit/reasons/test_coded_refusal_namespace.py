"""One namespace for a checked refusal: the live exception, its pickle copy and the isolated
worker's `result.json` carry the same (namespace, code).

`mask.formula_invalid` is registered under both `config` and `runtime`, so a family lookup alone
cannot tell them apart; an explicitly tagged symbol must keep its namespace on every path.
"""

from __future__ import annotations

import json
import pickle
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import reason_adapter, reasons
from decoy_engine.execution import _isolated_worker
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.plan._errors import PlanCompileError

_WIRE = "mask.formula_invalid"
_TAGGED = [
    (reasons.config.MASK_FORMULA_INVALID, "config"),
    (reasons.runtime.MASK_FORMULA_INVALID, "runtime"),
]


def _identity(exc: BaseException) -> tuple[str, str]:
    record = reason_adapter.reason_from_exception(exc)
    return record.namespace, record.code


@pytest.mark.parametrize(("symbol", "namespace"), _TAGGED)
def test_the_live_exception_and_its_copy_and_the_record_agree(symbol: Any, namespace: str) -> None:
    exc = ExecutionError(code=symbol)
    copy = pickle.loads(pickle.dumps(exc))  # noqa: S301 - the test builds the exception
    expected = (namespace, _WIRE)
    assert (exc.code.namespace, str(exc.code)) == expected
    assert (copy.code.namespace, str(copy.code)) == expected
    assert _identity(exc) == expected
    assert _identity(copy) == expected


@pytest.mark.parametrize(("symbol", "namespace"), _TAGGED)
def test_the_isolated_worker_result_file_carries_the_same_pair(
    symbol: Any, namespace: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise ExecutionError(code=symbol)

    monkeypatch.setattr(_isolated_worker, "run_pipeline", boom)
    payload = tmp_path / "payload.json"
    payload.write_text(
        json.dumps(
            {"config": {}, "sources": {}, "staging_output_dir": str(tmp_path), "kwargs": {}}
        ),
        encoding="utf-8",
    )
    assert _isolated_worker.main(["worker", str(payload)]) == 0
    reason = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))["reason"]
    assert (reason["namespace"], reason["code"]) == (namespace, _WIRE)


def test_a_plain_string_still_resolves_by_the_raising_family() -> None:
    assert _identity(ExecutionError(code=_WIRE)) == ("runtime", _WIRE)
    assert _identity(PlanCompileError(code=_WIRE)) == ("decoy", "unregistered_reason")
