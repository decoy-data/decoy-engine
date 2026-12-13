"""A fixture helper keeps a neutral undeclared-column policy; the test that needs one says so.

The GA default for `unconfigured_column_policy` is `error`. A helper that quietly forced `warn`
would hide a job that GA refuses, so every shared helper takes the policy as an argument that
defaults to `None` and forwards it unchanged. This sentry checks the defaults, what each helper
forwards at its runner boundary (both legs of a parity run), and the GA behavior through the real
seed-plan runners.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, Literal

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import release
from decoy_engine.execution import ExecutionError, PandasExecutionAdapter
from tests._declared_schema import UNDECLARED_ON_PURPOSE, UNDECLARED_ON_PURPOSE_SETTINGS
from tests.integration import test_composite_mg4_e2e as mg4
from tests.native._chunked_entry_support import make_config
from tests.native._rev9_support import config_for
from tests.parity import _d2b_shapes as d2b
from tests.parity import _dcomp_ooc_shapes as dco
from tests.parity import _dcomp_shapes as dcs
from tests.parity import test_out_of_core_fk_parity as fk_parity
from tests.unit.execution.strategies import _shuffle_exact_support as shuffle_sup
from tests.unit.execution.when import _write_support as ws

KEY = "unconfigured_column_policy"


def test_the_canonical_opt_in_is_warn() -> None:
    assert UNDECLARED_ON_PURPOSE == "warn"
    assert UNDECLARED_ON_PURPOSE_SETTINGS == {KEY: "warn"}


def test_config_builders_state_no_policy_by_default() -> None:
    assert make_config([{"name": "a", "strategy": "redact"}])["global_settings"].get(KEY) is None
    assert config_for(configured=True)["global_settings"].get(KEY) is None
    assert config_for(configured=False)["global_settings"][KEY] == UNDECLARED_ON_PURPOSE


@pytest.mark.parametrize(
    "helper",
    [
        ws.run,
        ws.run_sequential,
        fk_parity._run_oracle,
        fk_parity._run_ooc,
        fk_parity._assert_parity_or_faithful_rejection,
        mg4._run,
    ],
    ids=lambda f: f.__qualname__,
)
def test_runner_helpers_default_the_policy_to_none(helper: Callable[..., Any]) -> None:
    assert inspect.signature(helper).parameters[KEY].default is None


def test_shape_defaults_the_policy_to_none() -> None:
    shape = d2b.Shape(plan=None, graph=ws.NO_GRAPH, sources={})
    assert shape.unconfigured_column_policy is None


class _Recorder:
    """Stands in for a runner entry point and keeps the policy keyword it received."""

    def __init__(self) -> None:
        self.seen: list[Any] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.seen.append(kwargs.get(KEY))
        return SimpleNamespace(output=None, outputs={}, warnings=[], quality_metrics={})


def _spy_adapter(monkeypatch: pytest.MonkeyPatch) -> tuple[_Recorder, _Recorder]:
    full, seq = _Recorder(), _Recorder()
    monkeypatch.setattr(PandasExecutionAdapter, "run", lambda self, *a, **k: full(*a, **k))

    def run_sequential(self: Any, *args: Any, **kwargs: Any) -> Any:
        seq(*args, **kwargs)
        if kwargs.get("sink") is not None:
            kwargs["sink"]("t", pa.table({}))

    monkeypatch.setattr(PandasExecutionAdapter, "run_sequential", run_sequential)
    return full, seq


def _seed_plan() -> Any:
    return ws.plan([("first_name", ws.seed("redact"))])


def _table() -> pa.Table:
    return pa.table({"first_name": ["a", "b"], "extra": [1, 2]})


@pytest.mark.parametrize("policy", [None, UNDECLARED_ON_PURPOSE, "error"])
def test_ws_helpers_forward_exactly_what_they_receive(
    monkeypatch: pytest.MonkeyPatch, policy: Literal["warn", "error"] | None
) -> None:
    full, seq = _spy_adapter(monkeypatch)
    ws.run(_seed_plan(), _table(), unconfigured_column_policy=policy)
    ws.run_sequential(_seed_plan(), _table(), unconfigured_column_policy=policy)
    assert full.seen == [policy]
    assert seq.seen == [policy]


@pytest.mark.parametrize("policy", [None, UNDECLARED_ON_PURPOSE])
def test_mg4_run_forwards_exactly_what_it_receives(
    monkeypatch: pytest.MonkeyPatch, policy: str | None
) -> None:
    full, _ = _spy_adapter(monkeypatch)
    monkeypatch.setattr(mg4, "compile_plan", lambda *a, **k: None)
    monkeypatch.setattr(mg4, "build_namespace_registry", lambda *a, **k: None)
    profile: Any = SimpleNamespace(relationships=())
    mg4._run(profile, {}, pd.DataFrame({"a": [1]}), "t", unconfigured_column_policy=policy)
    assert full.seen == [policy]


@pytest.mark.parametrize("policy", [None, UNDECLARED_ON_PURPOSE])
def test_a_shape_forwards_its_policy_on_every_route(
    monkeypatch: pytest.MonkeyPatch, policy: str | None
) -> None:
    full, seq = _spy_adapter(monkeypatch)
    shape = d2b.Shape(_seed_plan(), ws.NO_GRAPH, {"t": _table()}, policy)
    d2b.run_full(shape)
    d2b.run_seq(shape)
    assert full.seen == [policy]
    assert seq.seen == [policy]


@pytest.mark.parametrize("policy", [None, UNDECLARED_ON_PURPOSE])
def test_the_other_shape_runners_forward_the_policy(
    monkeypatch: pytest.MonkeyPatch, policy: str | None
) -> None:
    full, seq = _spy_adapter(monkeypatch)
    ooc = _Recorder()
    monkeypatch.setattr(dco, "run_fk_out_of_core", ooc)
    shape = d2b.Shape(_seed_plan(), ws.NO_GRAPH, {"t": _table()}, policy)
    dcs.run_seq_quarantined(shape, None)
    assert seq.seen == [policy]
    dco.run_ooc(shape)
    assert ooc.seen == [policy]
    shuffle_sup.run(shape, "full")
    shuffle_sup.run(shape, "seq")
    assert full.seen == [policy]
    assert seq.seen == [policy, policy]


@pytest.mark.parametrize("policy", [None, UNDECLARED_ON_PURPOSE])
def test_both_parity_legs_receive_the_same_policy(
    monkeypatch: pytest.MonkeyPatch, policy: str | None
) -> None:
    full, _ = _spy_adapter(monkeypatch)
    ooc = _Recorder()
    monkeypatch.setattr(fk_parity, "run_fk_out_of_core", ooc)
    monkeypatch.setattr(fk_parity, "_gate_admits", lambda plan, graph: True)
    monkeypatch.setattr(fk_parity, "_assert_value_equal", lambda *a, **k: None)
    tag = fk_parity._assert_parity_or_faithful_rejection(
        None, {}, ws.NO_GRAPH, "sentry", unconfigured_column_policy=policy
    )
    assert tag == "parity"
    assert full.seen == [policy]
    assert ooc.seen == [policy]


@pytest.mark.parametrize("route", ["run", "run_sequential"])
def test_at_ga_an_omitted_policy_refuses_an_undeclared_column(
    monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """The plan seeds `first_name`; the input also carries `extra`. Only the helper's caller may
    opt in, so omitting the argument must reach the GA default."""
    monkeypatch.setattr(release, "RELEASE_PHASE", "ga")
    run = getattr(ws, route)
    with pytest.raises(ExecutionError) as err:
        run(_seed_plan(), _table())
    assert err.value.code == "undeclared_output_columns"
    out = run(_seed_plan(), _table(), unconfigured_column_policy=UNDECLARED_ON_PURPOSE)
    assert out.column("extra").to_pylist() == [1, 2]
