"""A sink that asks for its written keys to be checked has `write`, `write_batches`, `commit` and
`abort`. One that lacks any of them is refused before it is called, on every route that writes as
it reads. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from tests.unit.execution.post_scan import test_written_keys as written

METHODS = ("write", "write_batches", "commit", "abort")


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(written.SECRET_VAR, "5a" * 32)


def _sink_without(missing: str, calls: list[str]) -> Any:
    class Sink:
        gate_checks_written_keys = True

    for name in METHODS:
        if name != missing:
            setattr(Sink, name, lambda *_a, _name=name, **_k: calls.append(_name))
    return Sink()


@pytest.mark.parametrize("missing", METHODS)
@pytest.mark.parametrize("shape", ["hash-keys", "fpe-keys"], ids=["out_of_core", "sequential"])
def test_an_asking_sink_that_lacks_a_method_is_refused_before_any_call(
    shape: str, missing: str, tmp_path: Path
) -> None:
    calls: list[str] = []

    with pytest.raises(ExecutionError) as refused:
        written._run(written._config(tmp_path, shape), sink=_sink_without(missing, calls))

    assert refused.value.code == reasons.runtime.POST_SCAN_INTEGRITY_SINK_UNREADABLE
    assert calls == []
